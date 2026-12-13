"""Bake a community submission into a curated-grade catalog layer.

A fresh community submission lands as the contributor's raw upload at
community/<id>/<filename> and shows on the home grid as a lightweight card
whose "View on map" opens the drag-drop /preview viewer (generic blue
fills, no Filter & export, no per-category chrome). That viewer looks
nothing like the curated /view/ viewer, so a community layer reads as a
second-class citizen.

This script *graduates* a submission to parity. The bake rules, by format:

  parquet   ALWAYS. The viewer's Filter & export panel range-reads parquet
            via DuckDB-WASM; without it there is no filter affordance. Baked
            through ingest_ramseraph.rebake_flatten_bbox, so it also gets
            flat xmin/ymin/xmax/ymax columns + a Hilbert sort + density-aware
            row groups -> /api/v1/nearby + MCP query parity. That bbox/Hilbert
            work self-gates by size: under 10k features it emits a single row
            group and the sort is a harmless no-op (see row_group_size_for).

  geojson   ALWAYS. map.ts renders pmtiles when present, else geojson, so a
            baked layer needs geojson to draw on /view/. Also a download.

  pmtiles   ONLY when the layer is large enough that shipping raw geojson to
            the browser is the bottleneck (>= PMTILES_MIN_FEATURES features
            or >= PMTILES_MIN_BYTES of geojson). Below that MapLibre renders
            the raw geojson instantly and tiling is pure overhead -- a build
            step plus per-pan range requests for data that fits in one fetch.
            See should_bake_pmtiles().

  kml       ALWAYS (one cheap ogr2ogr pass) so the card's download strip
            matches curated layers (Google Earth / Maps ready).

Then it writes a c_<id> provenance:'community' entry into catalog.json. The
curated viewer is entirely catalog-driven by id -- functions/view/[id].ts
and map.ts openLayer both resolve layers via catalog.layers.find(id) -- so
that single entry makes /view/c_<id> render the community layer with the
IDENTICAL chrome, basemap, Filter & export, and download surface as any
curated layer. prerender then routes the community card's "View on map" to
/view/c_<id> (see web/scripts/community-card.mjs).

Metadata comes from D1 (the submissions table) via wrangler -- the exact
source prerender uses. The raw file comes from R2.

Runbook (airtight: safe to run repeatedly, safe to drive from Claude Code):

  1. Preview first; writes nothing, anywhere:
       python3 scripts/bake_community.py --dry-run <id>
  2. Bake for real; uploads to R2 + patches root catalog.json:
       python3 scripts/bake_community.py <id>           # one submission
       python3 scripts/bake_community.py --all          # every accepted one
  3. Ship the catalog change:
       cd web && npm run build      # prerender copies root catalog.json -> public
       # then commit catalog.json on a branch, open a PR, merge -> CI deploys.

Why it can't break anything:
  - Versioned keys. Every file goes to community/<id>/<id>.<md5[:8]>.<ext>,
    so a re-bake that changes a file publishes it under a new key and never
    overwrites the one already served (spec-data-lifecycle.md rule 2).
  - Idempotent. Re-running (or --all) on unchanged data gives the same md5
    keys, uploads skip on an md5 match, and the c_<id> catalog entry is
    replaced in place (never duplicated). catalog.json is written LAST, so a
    mid-run failure never leaves a dangling reference; just re-run.
  - Never deletes. Earlier versions, and a format an earlier, larger bake
    made (a pmtiles), stay on R2: a published URL never breaks
    (supporting-docs/spec-data-lifecycle.md rule 1; old tiles are pruned only
    by scripts/r2_prune.py, which keeps the current and previous versions).
  - Patch-only. catalog.json is patched in place, never rebuilt (the full
    build_catalog.py rebuild is retired), so nothing regenerates or drops a
    community entry.
  - Hand-off rule: never hand-edit a c_<id> entry; re-run the bake instead.

Usage flags:
  --dry-run    bake locally, print the plan + would-be R2 keys, no writes
  --all        bake every status='accepted' submission
  --scope local|remote   which D1 to read metadata from (default: remote)

Requires CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY in
env (boto3 -> R2), wrangler authed for D1 (via `wrangler login` or a token
with D1 access), and ogr2ogr + tippecanoe on PATH. If an R2-only
CLOUDFLARE_API_TOKEN is present in the env it shadows oauth for D1; the
script auto-retries the D1 query without it, so a `wrangler login` session
still works without any manual unset.
"""
from __future__ import annotations

import json
import os
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

# Reuse the canonical bbox/Hilbert rebake + R2 helpers (scripts/pipeline.py,
# side-effect free on import).
from bake_formats import geojson_popup_fields, pmtiles_args  # noqa: E402
import d1  # noqa: E402
from pipeline import (  # noqa: E402
    TOOL_TIMEOUT_S,
    BUCKET,
    R2_PUBLIC,
    file_md5,
    make_con,
    r2_client,
    r2_upload,
    row_group_size_for,
    run,
    patch_json,
)
from pipeline import geojson_to_parquet as pipeline_geojson_to_parquet  # noqa: E402
from pipeline import work_dir  # noqa: E402

CATALOG = ROOT / 'catalog.json'
COMMUNITY_PREFIX = 'community'

# pmtiles earns its keep only when the raw geojson is too heavy for the
# browser to render directly. Below these, geojson draws instantly and tiles
# are net overhead. ~50k features / ~8 MB is comfortably below where MapLibre
# starts to choke on a single GeoJSON source.
PMTILES_MIN_FEATURES = 50_000
PMTILES_MIN_BYTES = 8 * 1024 * 1024


# ===========================================================================
# Pure decision + shaping helpers (unit-tested in test_bake_community.py)
# ===========================================================================

def should_bake_pmtiles(feature_count: int | None, geojson_bytes: int | None) -> bool:
    return (feature_count or 0) >= PMTILES_MIN_FEATURES or (geojson_bytes or 0) >= PMTILES_MIN_BYTES


@dataclass
class BakePlan:
    parquet: bool
    geojson: bool
    kml: bool
    pmtiles: bool
    row_group_size: int | None


def plan_bakes(feature_count: int | None, geojson_bytes: int | None) -> BakePlan:
    """parquet/geojson/kml are unconditional; pmtiles is size-gated; the
    parquet's row-group size is the same density-aware tier curated layers
    use, so /nearby pruning behaves identically once baked."""
    return BakePlan(
        parquet=True,
        geojson=True,
        kml=True,
        pmtiles=should_bake_pmtiles(feature_count, geojson_bytes),
        row_group_size=row_group_size_for(feature_count or 0),
    )


def catalog_layer_id(submission_id: str) -> str:
    return f'c_{submission_id}'


def baked_key(submission_id: str, fmt: str, md5: str) -> str:
    """community/<id>/<id>.<md5[:8]>.<ext>: a changed file gets a new key."""
    ext = 'shp.zip' if fmt == 'shapefile' else fmt
    return f'{COMMUNITY_PREFIX}/{submission_id}/{submission_id}.{md5[:8]}.{ext}'


# Every format the bake can emit; pmtiles only above the size gate.
ALL_BAKED_FORMATS = ('parquet', 'geojson', 'kml', 'pmtiles')


def build_community_catalog_entry(meta: dict, artifacts: dict) -> dict:
    """Build the c_<id> catalog layer from D1 metadata + baked-artifact blocks.

    `artifacts` shape: {fmt: {'url': str, 'bytes': int}} for each format that
    was actually baked. Pure (no I/O) so the entry shape is asserted in tests.
    """
    sub_id = meta['id']
    entry: dict = {
        'id': catalog_layer_id(sub_id),
        'level': None,  # community layers sit outside the admin-level ladder
        'name': meta.get('name') or sub_id,
        'description': meta.get('description') or '',
        'source': 'Community',
        'rows': meta.get('feature_count'),
        'parquet': artifacts.get('parquet'),
        'pmtiles': artifacts.get('pmtiles'),
        'geojson': artifacts.get('geojson'),
        'kml': artifacts.get('kml'),
        'licence': meta.get('license') or '',
        'attribution': {
            'primary': {
                'name': meta.get('attribution') or 'Community contributor',
                'url': meta.get('source_url') or '',
            },
            'publisher': None,
        },
        'category': meta.get('category') or 'other',
        'provenance': 'community',
        'submission_id': sub_id,
        'is_original': bool(meta.get('is_original')),
        'fetched_at': meta.get('created_at'),
    }
    # Drop format blocks that weren't baked so the catalog carries no null keys.
    for fmt in ALL_BAKED_FORMATS:
        if not entry.get(fmt):
            entry.pop(fmt, None)
    return entry


def merge_community_entry(catalog: dict, entry: dict) -> dict:
    """Replace an existing layer with the same id in place (preserving order),
    else append. Mutates and returns `catalog`."""
    layers = catalog.setdefault('layers', [])
    for i, layer in enumerate(layers):
        if layer.get('id') == entry['id']:
            layers[i] = entry
            return catalog
    layers.append(entry)
    return catalog


# ===========================================================================
# D1 + format conversions (I/O)
# ===========================================================================

# submissions columns this bake needs; mirrors prerender's community query.
_SUBMISSION_COLS = (
    'id, name, description, category, license, attribution, source_url, '
    'is_original, format, bytes, feature_count, r2_key, created_at, status'
)


def fetch_submission(sub_id: str, scope: str) -> dict:
    rows = d1.query(f"SELECT {_SUBMISSION_COLS} FROM submissions WHERE id='{d1.esc(sub_id)}'", scope)
    if not rows:
        raise KeyError(f'submission {sub_id!r} not found in D1 ({scope})')
    return rows[0]


def fetch_accepted_submissions(scope: str) -> list[dict]:
    return d1.query(
        f"SELECT {_SUBMISSION_COLS} FROM submissions WHERE status='accepted' "
        "ORDER BY created_at DESC",
        scope,
    )


def _run(cmd: list[str]) -> None:
    run(cmd, timeout=TOOL_TIMEOUT_S)


class RawFileRefused(ValueError):
    """The contributor's raw file is not what its format says it is."""


# GDAL picks a reader from a file's content, not its name: a GDAL VRT saved as
# .kml reads any local file (or URL) into the bake, and so into a public layer
# (audit 13 Dec 2026). So the raw file must look like its format, and ogr2ogr
# is always told which reader to use (-if).
_OGR_READER = {'kml': 'KML', 'gpx': 'GPX', 'geojson': 'GeoJSON', 'json': 'GeoJSON'}
_XML_ROOT = {'kml': 'kml', 'gpx': 'gpx'}
_SNIFF_BYTES = 64 * 1024
_MAX_KML_IN_KMZ = 256 * 1024 * 1024  # a 25 MB upload that unpacks past this is a zip bomb
_FORBIDDEN = (b'ogrvrtdatasource', b'<!doctype', b'<!entity', b'/vsi')


def _xml_root(text: str) -> str | None:
    """The root element's local name, after a BOM, the XML declaration,
    comments and processing instructions; None for anything else."""
    rest = text.lstrip('\ufeff')
    while True:
        rest = rest.lstrip()
        for start, end in (('<?', '?>'), ('<!--', '-->')):
            if rest.startswith(start):
                cut = rest.find(end)
                if cut < 0:
                    return None
                rest = rest[cut + len(end):]
                break
        else:
            break
    m = re.match(r'<(?:[A-Za-z_][\w.-]*:)?([A-Za-z_][\w.-]*)[\s/>]', rest)
    return m.group(1).lower() if m else None


def _decode_head(head: bytes) -> str:
    if head.startswith((b'\xff\xfe', b'\xfe\xff')):
        return head.decode('utf-16', errors='replace')
    return head.decode('utf-8', errors='replace')


def _check_text(head: bytes, fmt: str) -> None:
    low = _decode_head(head).lower().encode('utf-8', errors='replace')
    bad = next((t for t in _FORBIDDEN if t in low), None)
    if bad:
        raise RawFileRefused(f'{fmt} file contains {bad.decode()!r}')
    if fmt in _XML_ROOT:
        root = _xml_root(_decode_head(head))
        if root != _XML_ROOT[fmt]:
            raise RawFileRefused(f'{fmt} file has root element {root!r}, not {_XML_ROOT[fmt]!r}')
    elif fmt in ('geojson', 'json'):
        if not _decode_head(head).lstrip('\ufeff').lstrip().startswith(('{', '[')):
            raise RawFileRefused(f'{fmt} file does not start with JSON')


def _kmz_kml(raw: Path) -> tuple[str, bytes]:
    """The .kml inside a KMZ (doc.kml first, else the first .kml)."""
    try:
        with zipfile.ZipFile(raw) as z:
            names = [n for n in z.namelist() if n.lower().endswith('.kml')]
            if not names:
                raise RawFileRefused('kmz has no .kml inside')
            name = 'doc.kml' if 'doc.kml' in names else names[0]
            if z.getinfo(name).file_size > _MAX_KML_IN_KMZ:
                raise RawFileRefused(f'kmz {name} unpacks to more than {_MAX_KML_IN_KMZ >> 20} MB')
            return name, z.read(name)
    except zipfile.BadZipFile as e:
        raise RawFileRefused(f'kmz is not a zip: {e}') from None


def check_raw(raw: Path, fmt: str) -> None:
    """Refuse a raw file that does not look like `fmt` (RawFileRefused)."""
    if fmt == 'parquet':
        size = raw.stat().st_size
        with raw.open('rb') as f:
            start = f.read(4)
            f.seek(max(size - 4, 0))
            end = f.read(4)
        if start != b'PAR1' or end != b'PAR1':
            raise RawFileRefused('parquet file lacks the PAR1 markers')
        return
    if fmt == 'kmz':
        _, body = _kmz_kml(raw)
        _check_text(body[:_SNIFF_BYTES], 'kml')
        return
    if fmt not in _OGR_READER:
        raise RawFileRefused(f'no bake reader for format {fmt!r}')
    with raw.open('rb') as f:
        _check_text(f.read(_SNIFF_BYTES), fmt)


def normalize_to_geojson(raw: Path, fmt: str, out_geojson: Path) -> None:
    """Raw upload -> EPSG:4326 GeoJSON, after check_raw. ogr2ogr reads
    geojson/json/kml/gpx with the reader named by the format; a KMZ is baked
    from its checked .kml; parquet goes through DuckDB."""
    check_raw(raw, fmt)
    out_geojson.unlink(missing_ok=True)
    if fmt == 'parquet':
        con = make_con()
        cols = con.execute(f"DESCRIBE SELECT * FROM read_parquet('{raw}')").fetchall()
        geom = next((c[0] for c in cols if c[0] in ('geometry', 'geom', 'wkb_geometry')), 'geometry')
        gtype = next((c[1] for c in cols if c[0] == geom), 'BLOB')
        gexpr = geom if 'GEOMETRY' in gtype else f'ST_GeomFromWKB({geom})'
        con.execute(
            f"COPY (SELECT * EXCLUDE ({geom}), {gexpr} AS geom "
            f"FROM read_parquet('{raw}')) TO '{out_geojson}' "
            f"WITH (FORMAT GDAL, DRIVER 'GeoJSON', SRS 'EPSG:4326')"
        )
        return
    src, reader = raw, _OGR_READER.get(fmt)
    if fmt == 'kmz':
        _, body = _kmz_kml(raw)
        src, reader = raw.with_name(f'{raw.stem}.kmz.kml'), 'KML'
        src.write_bytes(body)
    _run(['ogr2ogr', '-if', reader, '-f', 'GeoJSON', '-t_srs', 'EPSG:4326', '-skipfailures',
          str(out_geojson), str(src)])


def geojson_to_parquet(gj: Path, out_parquet: Path) -> int:
    """GeoJSON -> nearby-optimised parquet (flat bbox, Hilbert order), with
    ST_Read's `geom` column renamed `geometry`."""
    return pipeline_geojson_to_parquet(gj, out_parquet, geometry_name='geometry')


def geojson_to_kml(gj: Path, out_kml: Path) -> None:
    out_kml.unlink(missing_ok=True)
    _run(['ogr2ogr', '-f', 'KML', str(out_kml), str(gj)])


def geojson_to_pmtiles(gj: Path, out_pmtiles: Path, layer_name: str) -> None:
    """Tiles with the popup fields only (the rebake_tiles rule): every extra
    attribute makes tippecanoe drop more features at low zoom; the parquet,
    geojson and kml keep every column."""
    out_pmtiles.unlink(missing_ok=True)
    _run(pmtiles_args(gj, out_pmtiles, layer_name, geojson_popup_fields(gj)))


# ===========================================================================
# Orchestration
# ===========================================================================

def bake(sub_id: str, scope: str, s3, work: Path, *, dry_run: bool) -> dict:
    meta = fetch_submission(sub_id, scope)
    r2_key = meta.get('r2_key')
    src_fmt = (meta.get('format') or '').lower()
    if meta.get('status') != 'accepted':
        raise RuntimeError(f"{sub_id}: submission is not accepted (status {meta.get('status')!r}); "
                           'accept it with moderate_submission.py first')
    if not r2_key:
        raise RuntimeError(f'{sub_id}: submission has no r2_key')

    work.mkdir(parents=True, exist_ok=True)
    raw = work / f'_raw_{sub_id}.{src_fmt or "bin"}'
    gj = work / f'{sub_id}.geojson'
    pq = work / f'{sub_id}.parquet'
    kml = work / f'{sub_id}.kml'
    pmt = work / f'{sub_id}.pmtiles'

    print(f'→ {sub_id}  ({meta.get("name")})')
    print(f'  fetching s3://{BUCKET}/{r2_key}')
    s3.download_file(BUCKET, r2_key, str(raw))

    normalize_to_geojson(raw, src_fmt, gj)
    geojson_bytes = gj.stat().st_size
    features = geojson_to_parquet(gj, pq)
    plan = plan_bakes(features, geojson_bytes)
    geojson_to_kml(gj, kml)
    if plan.pmtiles:
        geojson_to_pmtiles(gj, pmt, catalog_layer_id(sub_id))

    print(f'  features: {features:,} · geojson {geojson_bytes:,}B · '
          f'parquet {pq.stat().st_size:,}B · pmtiles={plan.pmtiles} '
          f'(rgs={plan.row_group_size})')

    files = {'parquet': pq, 'geojson': gj, 'kml': kml}
    if plan.pmtiles:
        files['pmtiles'] = pmt
    keys = {fmt: baked_key(sub_id, fmt, file_md5(path)) for fmt, path in files.items()}
    artifacts = {fmt: {'url': f'{R2_PUBLIC}/{keys[fmt]}', 'bytes': path.stat().st_size}
                 for fmt, path in files.items()}

    meta['feature_count'] = features  # authoritative count from the actual bake
    entry = build_community_catalog_entry(meta, artifacts)

    if dry_run:
        print('  [dry-run] would upload:')
        for key in keys.values():
            print(f'    s3://{BUCKET}/{key}')
        print('  [dry-run] catalog entry:')
        print('    ' + json.dumps(entry, ensure_ascii=False))
        return entry

    for fmt, path in files.items():
        r2_upload(s3, path, keys[fmt])

    # The house writer (indent=2, ASCII escapes), atomic and locked
    # (pipeline.patch_json): a clean single-entry diff, and a concurrent
    # script's change to catalog.json is never lost.
    patch_json(CATALOG, lambda catalog: merge_community_entry(catalog, entry))
    print(f'✓ {sub_id}: baked → /view/{entry["id"]} · catalog patched')
    return entry


def main(argv: list[str]) -> int:
    args = argv[1:]
    dry_run = '--dry-run' in args
    scope = 'remote'
    if '--scope' in args:
        i = args.index('--scope')
        scope = args[i + 1]
        del args[i:i + 2]
    do_all = '--all' in args
    ids = [a for a in args if not a.startswith('--')]

    for key in ('CLOUDFLARE_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY'):
        if key not in os.environ:
            print(f'ERROR: {key} not set in env')
            return 2
    if not do_all and not ids:
        print(__doc__)
        return 2

    s3 = r2_client()
    work = work_dir('bake_community', 'COMMUNITY_WORK')
    targets = [s['id'] for s in fetch_accepted_submissions(scope)] if do_all else ids
    if not targets:
        print('no submissions to bake')
        return 0

    for sub_id in targets:
        try:
            bake(sub_id, scope, s3, work / sub_id, dry_run=dry_run)
        except Exception as e:  # noqa: BLE001 — surface which id failed, continue the batch
            print(f'ERROR bake {sub_id}: {e}')
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
