"""Refresh overture_places_india from an Overture Maps release (places theme).

Replaces the Dec 2023 ramSeraph mirror with a bake straight from Overture's
public S3 release, clipped to India (points inside an LGD district polygon). The data is presented as
Overture publishes it (every column, nested types kept in Parquet/GeoJSON);
the only transforms are generic: clip, flat bbox + Hilbert sort for
/api/v1/nearby, the parquet laid out for point reads (rebake_point_reads.PLAN),
popup-only fields in the tiles, and a flattened field subset
for the shapefile (DBF cannot hold nested values; columns.txt maps names).

R2 keys are versioned by release because R2 objects are served
`immutable, max-age=604800`: overwriting a key would let caches mix old and
new bytes in range reads. The old release's keys stay on R2 (a published URL
never breaks); scripts/r2_prune.py prunes old tiles, nothing else.

Usage:
    python3 scripts/bake_overture_places.py fetch  --release 2026-09-23.1 --src DIR [--max-minutes 300]
    python3 scripts/bake_overture_places.py bake   --release 2026-09-23.1 --src DIR --out DIR
    python3 scripts/bake_overture_places.py upload --release 2026-09-23.1 --out DIR
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_formats  # noqa: E402
from pipeline import (  # noqa: E402
    USER_AGENT, Deadline, OutOfTime, atomic_output, log, make_con, patch_json, with_retries, write_json,
)
CATALOG = ROOT / 'catalog.json'
MANIFEST = ROOT / 'scripts' / 'external-ingested.json'

LAYER_ID = 'overture_places_india'
R2_DIR = 'pois/overture-places'
INDIA_BBOX = (68.0, 6.0, 98.0, 38.0)  # xmin, ymin, xmax, ymax
S3_BUCKET_URL = 'https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com'

# Popup fields only: every extra tile attribute makes tippecanoe drop more
# points at low zoom (see corestack_lulc_blocks, PR #187). Then the columns
# the Filter panel filters on that the popup lacks (build_filter_stats.
# tile_filter_columns), so the map draws every filter: `version` (16 values).
# Checked 2026-11 by decoding: the same points at every probe tile as without it.
TILE_FIELDS = ('id', 'name', 'basic_category', 'confidence', 'operating_status', 'version')

# Shapefile: short DBF name -> SQL expression over the published parquet.
SHP_FIELDS = {
    'id': 'id',
    'name': 'name',
    'category': 'basic_category',
    'confidence': 'confidence',
    'status': 'operating_status',
    'address': 'addresses[1].freeform',
    'locality': 'addresses[1].locality',
    'postcode': 'addresses[1].postcode',
    'region': 'addresses[1].region',
    'country': 'addresses[1].country',
    'website': 'websites[1]',
    'brand': 'brand.names."primary"',
    'source': 'sources[1].dataset',
}

# Contact details of (often sole-trader) businesses: personal data, stripped
# from every format (owner decision 2026-10-07).
PERSONAL_COLUMNS = ('emails', 'phones', 'socials')

# Overture places mix sources: Meta/Microsoft/DAC/PinMeTo are CDLA-Permissive-2.0,
# Foursquare is Apache-2.0, AllThePlaces CC0 (each record's `sources` says which).
LICENCE = 'CDLA-Permissive-2.0 / Apache-2.0'

# Bump when re-baking a release that was already uploaded: R2 keys are
# immutable-cached, so a new bake of the same release gets new keys (an upload
# that would put other bytes under an existing key raises pipeline.KeyTaken).
BAKE_REVISION = 3

FORMATS = {'parquet': 'parquet', 'pmtiles': 'pmtiles', 'geojson': 'geojson', 'shapefile': 'shp.zip'}


def upstream_url(release: str) -> str:
    return f'{S3_BUCKET_URL}/release/{release}/theme=places/type=place/'


def r2_keys(release: str) -> dict[str, str]:
    return {fmt: f'{R2_DIR}/{release}-r{BAKE_REVISION}/{LAYER_ID}.{ext}' for fmt, ext in FORMATS.items()}


def overlapping_files(row_groups: list[dict], bbox=INDIA_BBOX) -> list[str]:
    """Files with at least one row group whose bbox stats overlap `bbox`.
    Overture files are spatially sorted, so only a couple of the ~30 files
    per release touch India; reading the rest is the slow path."""
    xmin, ymin, xmax, ymax = bbox
    hits = {
        g['file'] for g in row_groups
        if None not in (g['xmin'], g['ymin'], g['xmax'], g['ymax'])
        and g['xmin'] <= xmax and g['xmax'] >= xmin and g['ymin'] <= ymax and g['ymax'] >= ymin
    }
    return sorted(hits)


def _prefilter(alias: str = 'p') -> str:
    xmin, ymin, xmax, ymax = INDIA_BBOX
    return (f"{alias}.bbox.xmin <= {xmax} AND {alias}.bbox.xmax >= {xmin} "
            f"AND {alias}.bbox.ymin <= {ymax} AND {alias}.bbox.ymax >= {ymin}")


def check_no_personal_columns(cols: list[str]) -> None:
    found = [c for c in cols if c in PERSONAL_COLUMNS]
    if found:
        raise ValueError(f'personal data must not be published: {found}')


def place_states_sql(src_files: list[str], districts_parquet: str) -> str:
    """id -> LGD state for every place inside an LGD district. The one spatial
    join of the bake (the clip and the per-state shapefiles both reuse it):
    785 indexed district polygons, only id + geometry through the join; a
    point on a shared district border matches twice, so group by id."""
    files = ', '.join(f"'{f}'" for f in src_files)
    return f"""
        WITH d AS (SELECT stname, ST_SetCRS(geometry, 'OGC:CRS84') AS geom FROM read_parquet('{districts_parquet}')),
             p AS (SELECT id, geometry, bbox FROM read_parquet([{files}]) p WHERE {_prefilter()})
        SELECT p.id, any_value(d.stname) AS stname
        FROM p JOIN d ON ST_Intersects(d.geom, p.geometry)
        GROUP BY p.id"""


def clip_sql(src_files: list[str], place_states: str) -> str:
    """Every Overture column, for the places inside India, plus a flat `name`
    (copy of names.primary) so the filter panel and API can search names
    without decoding the nested struct."""
    files = ', '.join(f"'{f}'" for f in src_files)
    return f"""
        SELECT p.id, p.names."primary" AS name, p.* EXCLUDE (id, {', '.join(PERSONAL_COLUMNS)})
        FROM read_parquet([{files}]) p
        SEMI JOIN read_parquet('{place_states}') s ON p.id = s.id
        WHERE {_prefilter()}"""


TILE_PROPS_SQL = 'struct_pack(' + ', '.join(f'{f} := {f}' for f in TILE_FIELDS) + ')'


DBF_MAX_BYTES = 2 * 1024**3  # most GIS tools refuse a .dbf over 2 GB

SHP_INTRO = ['One shapefile per state: a single India-wide .dbf would exceed 2 GB.',
             'Shapefile field names are limited to 10 characters and cannot hold nested values.',
             'Each field below is taken from the Parquet / GeoJSON column shown',
             '(first element where the source holds a list).', '']


def shapefile_key() -> list[str]:
    return bake_formats.shapefile_key({expr: short for short, expr in SHP_FIELDS.items()}, SHP_INTRO)


def row_group_bboxes_sql(release: str) -> str:
    """Per file + row group bbox from Parquet footers only (no data read)."""
    return f"""
        SELECT file_name AS file, row_group_id,
          min(CASE WHEN path_in_schema = 'bbox, xmin' THEN TRY_CAST(stats_min AS DOUBLE) END) AS xmin,
          max(CASE WHEN path_in_schema = 'bbox, xmax' THEN TRY_CAST(stats_max AS DOUBLE) END) AS xmax,
          min(CASE WHEN path_in_schema = 'bbox, ymin' THEN TRY_CAST(stats_min AS DOUBLE) END) AS ymin,
          max(CASE WHEN path_in_schema = 'bbox, ymax' THEN TRY_CAST(stats_max AS DOUBLE) END) AS ymax
        FROM parquet_metadata('s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*')
        GROUP BY 1, 2"""


def patched_layer(layer: dict, release: str, sizes: dict[str, int], rows: int,
                  fetched_at: str, r2_public: str) -> dict:
    """The catalog entry for the new release; identity fields untouched."""
    new = copy.deepcopy(layer)
    keys = r2_keys(release)
    for fmt, size in sizes.items():
        new[fmt] = {'url': f'{r2_public}/{keys[fmt]}', 'upstream_url': upstream_url(release), 'bytes': size}
    new['kml'] = None
    new['licence'] = LICENCE
    new['rows'] = rows
    new['fetched_at'] = fetched_at
    new['notes'] = notes_for(release)
    return new


def fetched_at_for(layer: dict, release: str, now: str) -> str:
    """Keep the layer's date when it already serves this release (a re-run);
    a new release is new data, so it gets `now`."""
    on_release = (layer.get('parquet') or {}).get('url', '').endswith(r2_keys(release)['parquet'])
    return layer.get('fetched_at') if on_release and layer.get('fetched_at') else now


def notes_for(release: str) -> str:
    return (f'Overture Maps Foundation places, release {release}, clipped to India (inside an LGD district '
            'polygon). Overture columns are kept as published except contact details (below), and `name` is a copy of '
            'names.primary '
            'added for search and simple queries. Contact emails, phone numbers and social media '
            'links are removed (personal data of sole traders). Names, addresses, '
            'sources and taxonomy stay nested in the Parquet and GeoJSON. The shapefile carries a '
            'flat subset (see columns.txt in the zip). For KML, use Filter & export on a category '
            'or area. Licences follow the source of each record (listed in `sources`): Meta, '
            'Microsoft and other contributors CDLA-Permissive-2.0, Foursquare Apache-2.0, '
            'AllThePlaces CC0-1.0.')


def display_name(release: str) -> str:
    month = datetime.strptime(release[:10], '%Y-%m-%d').strftime('%b %Y')
    return f'Places (Overture Maps, {month})'


def description_for(release: str) -> str:
    return (f'Pan-India points of interest from the Overture Maps Foundation release {release}. '
            'Names, categories (basic_category, taxonomy), addresses, websites, brands and confidence '
            'scores for shops, restaurants, ATMs, schools, hospitals, transit, monuments and more.')


def patched_manifest_entry(entry: dict, release: str, sizes: dict[str, int], rows: int) -> dict:
    """external-ingested.json entry: r2_prefix + file names of the published keys."""
    keys = r2_keys(release)
    new = copy.deepcopy(entry)
    new.update({
        'name': display_name(release),
        'description': description_for(release),
        'features': rows,
        'r2_prefix': keys['parquet'].rsplit('/', 1)[0],
        'parquet_file': keys['parquet'].rsplit('/', 1)[1],
        'parquet_bytes': sizes['parquet'],
        'pmtiles_file': keys['pmtiles'].rsplit('/', 1)[1],
        'pmtiles_bytes': sizes['pmtiles'],
        'source_url': 'https://docs.overturemaps.org/release-calendar/',
        'license': LICENCE,
        'notes': notes_for(release),
    })
    return new


def patched_level_meta(meta: dict, release: str) -> dict:
    return {**meta, 'label': display_name(release), 'description': description_for(release)}


# ── side-effecting steps ─────────────────────────────────────────────────

def fetch(release: str, src: Path, parts: int = 8, deadline: Deadline | None = None) -> list[Path]:
    """Download only the release files whose row groups overlap India.
    Overture files are spatially sorted, so a release's ~30 files reduce to a
    few; S3 throttles one connection to us-west-2 (~0.7 MB/s from India), so
    each file comes down as `parts` parallel byte ranges (download_ranged)."""
    con = make_con()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region = 'us-west-2';")
    cols = ('file', 'row_group_id', 'xmin', 'xmax', 'ymin', 'ymax')
    groups = [dict(zip(cols, r)) for r in con.execute(row_group_bboxes_sql(release)).fetchall()]
    done = []
    for s3_path in overlapping_files(groups):
        url = f"{S3_BUCKET_URL}/{s3_path.removeprefix('s3://overturemaps-us-west-2/')}"
        dest = src / s3_path.rsplit('/', 1)[1]
        download_ranged(url, dest, parts, deadline=deadline)
        done.append(dest)
    return done


CHUNK_BYTES = 64 * 1024 * 1024


def download_ranged(url: str, dest: Path, parts: int = 8, chunk: int = CHUNK_BYTES,
                    deadline: Deadline | None = None) -> Path:
    """GET `url` as fixed-size byte ranges, `parts` at a time, each streamed to
    its own file under <dest>.chunks/ and kept once complete (size-checked).
    A stopped run (its time limit, a kill, a dropped connection) keeps every
    finished range and the next run fetches only the rest; `dest` appears,
    by streaming the ranges together, only when every byte is there."""
    if dest.exists():
        return dest
    head = urllib.request.Request(url, method='HEAD', headers={'User-Agent': USER_AGENT})
    size = with_retries(lambda: int(urllib.request.urlopen(head, timeout=60).headers['Content-Length']), 4)
    chunks = dest.with_name(dest.name + '.chunks')
    chunks.mkdir(parents=True, exist_ok=True)
    ranges = [(a, min(a + chunk, size) - 1) for a in range(0, size, chunk)]

    def path(rng: tuple[int, int]) -> Path:
        return chunks / f'{rng[0]:015d}.bin'

    def get(rng: tuple[int, int]) -> None:
        if deadline:
            deadline.check(f'{dest.name} bytes {rng[0]:,}')
        req = urllib.request.Request(url, headers={'Range': f'bytes={rng[0]}-{rng[1]}', 'User-Agent': USER_AGENT})

        def once() -> None:
            with atomic_output(path(rng)) as part, urllib.request.urlopen(req, timeout=600) as r, \
                    part.open('wb') as f:
                shutil.copyfileobj(r, f, 1 << 20)
                f.flush()
                if f.tell() != rng[1] - rng[0] + 1:  # a short range is a cut-off answer: retry it
                    raise OSError(f'range {rng}: got {f.tell():,} bytes')
        with_retries(once, 4)

    todo = [r for r in ranges if not (path(r).exists() and path(r).stat().st_size == r[1] - r[0] + 1)]
    log(f'  {dest.name}: {size / 1e6:,.0f} MB, {len(ranges) - len(todo)} of {len(ranges)} ranges on disk')
    with ThreadPoolExecutor(parts) as pool:
        futures = [pool.submit(get, r) for r in todo]
        try:
            for n, fut in enumerate(as_completed(futures), 1):
                fut.result()
                if n % 8 == 0 or n == len(futures):
                    log(f'    {dest.name}: {len(ranges) - len(todo) + n} of {len(ranges)} ranges')
        except BaseException:
            for f in futures:
                f.cancel()
            raise
    with atomic_output(dest) as part:
        with part.open('wb') as out:
            for r in ranges:
                with path(r).open('rb') as f:
                    shutil.copyfileobj(f, out, 1 << 20)
        if part.stat().st_size != size:
            raise OSError(f'{dest.name}: got {part.stat().st_size:,} of {size:,} bytes')
    shutil.rmtree(chunks)
    return dest


def bake(release: str, src: Path, out: Path) -> dict:
    """Each stage writes atomically and skips an output that already exists:
    delete one file and re-run to rebuild just that format."""
    from pipeline import rebake_flatten_bbox
    from rebake_point_reads import laid_out

    (out / 'tmp').mkdir(parents=True, exist_ok=True)
    con = make_con(out / 'tmp', ordered=False)   # ~4.8M rows with nested columns: stream and spill
    path = {fmt: out / f'{LAYER_ID}.{ext}' for fmt, ext in FORMATS.items()}
    files = sorted(str(p) for p in src.glob('*.parquet'))
    districts = bake_formats.fetch_layer_file(CATALOG, 'lgd_districts', 'parquet', out / 'lgd_districts.parquet')

    place_states = out / 'place_states.parquet'
    if not place_states.exists():
        with atomic_output(place_states) as part:
            con.execute(f"COPY ({place_states_sql(files, str(districts))}) TO '{part}' (FORMAT PARQUET)")

    if not path['parquet'].exists():
        clipped, flat = out / 'clipped.parquet', out / 'flat.parquet'
        try:
            con.execute(f"COPY ({clip_sql(files, str(place_states))}) TO '{clipped}' (FORMAT PARQUET, COMPRESSION ZSTD)")
            rebake_flatten_bbox(clipped, flat, con=con)
            # The layout /nearby needs (rebake_point_reads.PLAN): DuckDB's row groups ran a cold answer out of memory.
            laid_out(LAYER_ID, flat).replace(path['parquet'])
        finally:
            for f in (clipped, flat):
                f.unlink(missing_ok=True)
    parquet = path['parquet']
    check_no_personal_columns([c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{parquet}')").fetchall()])
    rows = con.execute(f"SELECT count(*) FROM read_parquet('{parquet}')").fetchone()[0]

    if not path['pmtiles'].exists():
        # Line-delimited GeoJSON streams; tippecanoe -P reads it in parallel.
        seq = out / 'tiles.geojsons'
        try:
            con.execute(f"COPY ({bake_formats.features_sql(str(parquet), TILE_PROPS_SQL)}) TO '{seq}' (FORMAT JSON)")
            with atomic_output(path['pmtiles']) as part:
                bake_formats.write_pmtiles(seq, part, LAYER_ID, TILE_FIELDS, parallel=True)
        finally:
            seq.unlink(missing_ok=True)

    if not path['geojson'].exists():
        # Streamed: DuckDB writes a JSON array of features; wrap it as a
        # FeatureCollection (one extra sequential copy of ~6 GB, ~1 min).
        cols = [c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{parquet}')").fetchall()
                if c[0] != 'geometry']
        props = 'struct_pack(' + ', '.join(f'"{c}" := "{c}"' for c in cols) + ')'
        feats = out / 'features.json'
        try:
            con.execute(f"COPY ({bake_formats.features_sql(str(parquet), props)}) TO '{feats}' (FORMAT JSON, ARRAY true)")
            with atomic_output(path['geojson']) as part, part.open('wb') as dst, feats.open('rb') as fsrc:
                dst.write(b'{"type":"FeatureCollection","features":')
                while chunk := fsrc.read(64 << 20):
                    dst.write(chunk)
                dst.write(b'}\n')
        finally:
            feats.unlink(missing_ok=True)

    if not path['shapefile'].exists():
        with atomic_output(path['shapefile']) as part:
            write_shapefile_zip(con, parquet, place_states, part, out / 'tmp')

    summary = {'release': release, 'rows': rows, 'sizes': {fmt: p.stat().st_size for fmt, p in path.items()}}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2))
    return summary


def state_slug(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')


def check_dbf_sizes(sizes: dict[str, int]) -> None:
    over = {k: v for k, v in sizes.items() if v > DBF_MAX_BYTES}
    if over:
        raise ValueError(f'.dbf over 2 GB (split further): {over}')


def shapefile_rows_sql(parquet: str, place_states: str) -> str:
    """Flat shapefile fields plus the LGD state each place falls in."""
    select = ', '.join(f'p.{expr} AS "{short}"' for short, expr in SHP_FIELDS.items())
    return f"""
        SELECT s.stname, {select}, p.geometry
        FROM read_parquet('{parquet}') p JOIN read_parquet('{place_states}') s ON p.id = s.id"""


def write_shapefile_zip(con, parquet: Path, place_states: Path, out: Path, tmp: Path) -> dict[str, int]:
    """One shapefile per state, zipped with columns.txt; each .dbf < 2 GB."""
    con.execute(f"CREATE OR REPLACE TEMP TABLE shp AS {shapefile_rows_sql(str(parquet), str(place_states))}")
    states = [r[0] for r in con.execute("SELECT DISTINCT stname FROM shp ORDER BY 1").fetchall()]
    fields = ', '.join(f'"{short}"' for short in SHP_FIELDS)
    dbf_sizes: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix='shp_', dir=tmp) as work:
        work_dir = Path(work)
        for st in states:
            stem = f'{LAYER_ID}_{state_slug(st)}'
            con.execute(
                f"COPY (SELECT {fields}, geometry FROM shp WHERE stname = ?) TO '{work_dir / (stem + '.shp')}' "
                f"WITH (FORMAT GDAL, DRIVER 'ESRI Shapefile', LAYER_CREATION_OPTIONS ('ENCODING=UTF-8', 'RESIZE=YES'))",
                [st])
            dbf_sizes[state_slug(st)] = (work_dir / f'{stem}.dbf').stat().st_size
        check_dbf_sizes(dbf_sizes)
        bake_formats.zip_with_key(work_dir, out, shapefile_key())
    con.execute("DROP TABLE shp")
    return dbf_sizes


def upload(release: str, out: Path) -> None:
    from pipeline import R2_PUBLIC, r2_client, r2_upload_retrying

    summary = json.loads((out / 'summary.json').read_text())
    s3 = r2_client()
    for fmt, key in r2_keys(release).items():
        # never overwrite a live key; multi-GB files resume from the parts R2 holds and retry a dropped link
        r2_upload_retrying(s3, out / f'{LAYER_ID}.{FORMATS[fmt]}', key, new_only=True)

    now = datetime.now(timezone.utc).isoformat()

    def patch(catalog: dict) -> dict:
        catalog['layers'] = [
            patched_layer(lyr, release, summary['sizes'], summary['rows'], fetched_at_for(lyr, release, now), R2_PUBLIC)
            if lyr['id'] == LAYER_ID else lyr for lyr in catalog['layers']]
        catalog['level_meta'][LAYER_ID] = patched_level_meta(catalog['level_meta'][LAYER_ID], release)
        return catalog

    patch_json(CATALOG, patch)

    manifest = json.loads(MANIFEST.read_text())
    manifest = [patched_manifest_entry(e, release, summary['sizes'], summary['rows'])
                if e['id'] == LAYER_ID else e for e in manifest]
    write_json(MANIFEST, manifest)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['fetch', 'bake', 'upload'])
    ap.add_argument('--release')
    ap.add_argument('--src', type=Path)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--max-minutes', type=float, default=300, help='fetch stops cleanly after this long')
    a = ap.parse_args()
    if a.step == 'fetch':
        a.src.mkdir(parents=True, exist_ok=True)
        try:
            print('\n'.join(str(p) for p in fetch(a.release, a.src, deadline=Deadline(a.max_minutes))))
        except OutOfTime as e:
            log(f'STOPPED: {e}; finished ranges are kept, re-run to continue')
            sys.exit(3)
    elif a.step == 'bake':
        print(json.dumps(bake(a.release, a.src, a.out), indent=2))
    else:
        upload(a.release, a.out)


if __name__ == '__main__':
    main()
