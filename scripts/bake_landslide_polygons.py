#!/usr/bin/env python3
"""
Bake two landslide polygon layers from ramSeraph's landslides release
(github.com/ramSeraph/india_natural_disasters, tag landslides):

  ndem_landslides         NDEM_Landslides.parquet: landslides NRSC (ISRO) mapped from
                          satellite images, published on NDEM. NRSC terms: non-commercial,
                          credit "Source: NRSC, ISRO/DOS" (licence-terms.json bhuvan_nrsc).
                          Requested through Take part (req_1R7UfQDoq7).
  gsi_landslide_polygons  NGDR_Landslide_Polygons.parquet: GSI's landslide polygons from the
                          National Geoscience Data Repository. The compiler's CC0 under the
                          sources policy (B), GSI credited, as gsi_lineaments_250k.

Bhuvan_Landslides (a near duplicate of NDEM's) is left out.

Per layer: the release asset, checked against the sha256 GitHub states for it; the parquet
with every column as published, the bbox struct flattened to xmin/ymin/xmax/ymax and rows in
Hilbert order (/api/v1/nearby); GeoJSON, KML and shapefile downloads (a format over its size
limit is not published); the Filter panel's stats file, read from the local parquet before it
is on R2; map tiles with the popup fields only (rebake_tiles.POPUP_FIELDS), checked by
decoding them against the parquet.

Usage (the steps run in order; each takes --layer to do one):
    python3 -P -u scripts/bake_landslide_polygons.py pull
    python3 -P -u scripts/bake_landslide_polygons.py bake [--max-minutes 120]
    python3 -P -u scripts/bake_landslide_polygons.py register    # patch catalog + manifest (names are md5s)
    python3 -P -u scripts/bake_landslide_polygons.py upload      # md5-skip uploads to R2 (R2 creds in env)

Idempotent: the pull keeps what it fetched (and its pulled_at) while the release asset is
unchanged, each output is rebuilt only when older than what it is made from, uploads skip on
an md5 match and register patches by layer id.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_filter_stats  # noqa: E402
import pipeline  # noqa: E402
import rebake_tiles  # noqa: E402
from ingest_ramseraph import reviewed_terms  # noqa: E402
from pipeline import R2_PUBLIC, log, make_con  # noqa: E402

REPO = 'ramSeraph/india_natural_disasters'
TAG = 'landslides'
BASE = f'https://github.com/{REPO}/releases/download/{TAG}'
RELEASE_API = f'https://api.github.com/repos/{REPO}/releases/tags/{TAG}'
RAW = pipeline.work_dir('landslide_polygons', 'LANDSLIDE_POLYGONS_WORK')
EXT = pipeline.ALL_FORMATS
CATEGORY = 'environment'   # with ndem_landslide_hazard and gsi_landslide_inventory
COMPILER = 'compiled by ramSeraph/indianopenmaps (DataMeet community)'
NRSC = {'name': 'NRSC, ISRO/DOS', 'url': 'https://www.nrsc.gov.in/'}
DBF_TEXT_MAX = 254   # characters a .dbf text field holds: the shapefile cuts longer text
GSI = {'name': 'Geological Survey of India (NGDR / Bhukosh)', 'url': 'https://bhukosh.gsi.gov.in/'}

# The other landslide layers, as the site names them (level_meta labels; a test keeps them in step).
HAZARD = 'Landslide hazard zones (NDEM)'
INVENTORY = 'Landslide inventory (GSI)'
DISTRICTS = 'Districts ranked by landslide exposure'

LAYERS: dict[str, dict] = {
    'ndem_landslides': {
        'file': 'NDEM_Landslides', 'label': 'Landslide polygons (NDEM)', 'unit': 'landslides', 'source': 'NDEM',
        'r2_prefix': 'environment/ndem-landslides', 'attribution': NRSC,
        'source_org': 'NDEM (NRSC / ISRO)', 'source_url': 'https://ndem.nrsc.gov.in/',
        'description': ('Landslides NRSC (ISRO) mapped from satellite images, mostly as polygons, with the mapping '
                        'year or batch date, satellite, activity, trigger, landform, rock type and land use where '
                        'the batch records them.'),
        'date_columns': ('year', 'event_date', 'occurrence', 'date_failu'),
        'requested_by': {'name': 'Dhruv Pandey'},
    },
    'gsi_landslide_polygons': {
        'file': 'NGDR_Landslide_Polygons', 'label': 'Landslide polygons (GSI)', 'unit': 'landslides',
        'source': 'NGDR', 'r2_prefix': 'environment/gsi-landslide-polygons', 'attribution': GSI,
        'source_org': GSI['name'], 'source_url': GSI['url'],
        'description': ('Landslides mapped as polygons by the Geological Survey of India, with landslide type, '
                        'material, landform, land use, state, district and toposheet.'),
        'date_columns': (), 'count_columns': ('data_type',),
        'requested_by': {'name': 'Dhruv Pandey'},
    },
}

SPECS: dict[str, pipeline.LayerSpec] = {
    lid: pipeline.LayerSpec(lid, c['label'], c['unit'], c['description'], CATEGORY, c['source'],
                            reviewed_terms(lid)[0], c['attribution'], c['file'], c['r2_prefix'],
                            source_url=c['source_url'], source_org=c['source_org'], as_built=True)
    for lid, c in LAYERS.items()}


# ── pull ─────────────────────────────────────────────────────────────────────

def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def pull(lids: list[str], raw: Path, get_json: Callable[[str], dict], download: Callable[[str, Path], None],
         now: str | None = None) -> dict[str, dict]:
    """Each layer's release asset, fetched once and checked against the sha256
    GitHub states for it (a file that differs is deleted and refused). The
    record keeps its pulled_at while the asset is unchanged."""
    assets = {a['name']: a for a in get_json(RELEASE_API).get('assets', [])}
    out = {}
    for lid in lids:
        name = f"{LAYERS[lid]['file']}.parquet"
        a = assets.get(name)
        if a is None:
            raise ValueError(f'release {TAG} has no asset {name}')
        want = (a.get('digest') or '').removeprefix('sha256:')
        path = raw / lid / name
        if not path.exists():
            download(f'{BASE}/{name}', path)
        got_sha = sha256_of(path)
        if got_sha != want:
            path.unlink()
            raise ValueError(f'{name}: sha256 {got_sha} is not the release\'s {want or "(none stated)"}; deleted')
        got = {'url': f'{BASE}/{name}', 'size': a['size'], 'updated_at': a['updated_at'], 'sha256': want,
               'path': str(path)}
        out[lid] = pipeline.save_pull_record(raw / lid / 'pull.json', got, now)
        log(f'{lid}: {name} {a["size"]:,} bytes, updated {a["updated_at"]}')
    return out


# ── bake ─────────────────────────────────────────────────────────────────────

def flat_parquet(src: Path, out: Path) -> tuple[int, list[str]]:
    """Every row and column as published, the bbox struct as flat xmin/ymin/xmax/ymax, Hilbert order."""
    return pipeline.rebake_flatten_bbox(src, out)


def _value_counts(con, parquet: Path, col: str) -> dict:
    rows = con.execute(f'SELECT "{col}", count(*) FROM read_parquet(\'{parquet}\') '
                       f'WHERE "{col}" IS NOT NULL GROUP BY 1').fetchall()
    return {str(v): n for v, n in rows}


def layer_counts(con, parquet: Path, lid: str, date_columns: tuple[str, ...] | None = None) -> dict:
    """What the notes and the report say of the data: rows, geometry types,
    each date column's values, rows with none, and the published state column
    (and any other columns the layer counts)."""
    cfg = LAYERS[lid]
    dates = cfg['date_columns'] if date_columns is None else date_columns
    src = f"read_parquet('{parquet}')"
    cols = {r[0] for r in con.execute(f'DESCRIBE SELECT * FROM {src}').fetchall()}
    out = {'rows': con.execute(f'SELECT count(*) FROM {src}').fetchone()[0],
           'geometry': dict(con.execute(f'SELECT ST_GeometryType(geometry)::VARCHAR, count(*) FROM {src} '
                                        f'GROUP BY 1').fetchall()),
           'dates': {c: _value_counts(con, parquet, c) for c in dates}}
    none = ' AND '.join(f'"{c}" IS NULL' for c in dates) or 'true'
    out['undated'] = con.execute(f'SELECT count(*) FROM {src} WHERE {none}').fetchone()[0]
    out['state'] = dict(con.execute(f'SELECT state, count(*) FROM {src} GROUP BY 1').fetchall())
    for c in cfg.get('count_columns', ()):
        out[c] = _value_counts(con, parquet, c)
    text = [r[0] for r in con.execute(f'DESCRIBE SELECT * FROM {src}').fetchall() if r[1] == 'VARCHAR']
    longest = con.execute(f'SELECT {", ".join(f"max(length({q(c)}))" for c in text)} FROM {src}').fetchone() \
        if text else ()
    out['long_text'] = [c for c, n in zip(text, longest) if (n or 0) > DBF_TEXT_MAX]
    if {'year', 'slideno'} <= cols:   # NDEM's slide numbers end in a year: say whether it is the year column's
        out['year_in_slideno'] = dict(zip(('slideno', 'same_year'), con.execute(
            f"SELECT count(slideno), count(*) FILTER (WHERE split_part(slideno, '/', 4) = year) FROM {src}"
        ).fetchone()))
    return out


def q(col: str) -> str:
    return '"' + col.replace('"', '""') + '"'


def tile_work(lid: str, parquet_md5: str) -> None:
    """rebake_tiles keeps each step's output under its work folder: start it
    over when the parquet it was made from changed."""
    work = rebake_tiles.WORK / lid
    mark = work / 'parquet.md5'
    if mark.exists() and mark.read_text() != parquet_md5:
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    mark.write_text(parquet_md5)


def published(path: dict[str, Path]) -> dict[str, Path]:
    """The files that get published: a KML or GeoJSON over its size limit gets none (as upload_versioned)."""
    out = {}
    for fmt, p in path.items():
        if pipeline.over_format_limit(fmt, p.stat().st_size):
            log(f'  {fmt} not published: {p.stat().st_size:,} B is over the limit')
        else:
            out[fmt] = p
    return out


def bake(lid: str, raw: Path = RAW, out_dir: Path | None = None,
         deadline: pipeline.Deadline | None = None) -> dict:
    import bake_formats
    from bake_extracts import write_kml_from_geojson
    from bake_whole_layer import write_geojson_whole
    spec = SPECS[lid]
    deadline = deadline or pipeline.Deadline(120)
    got = json.loads((raw / lid / 'pull.json').read_text())
    path = pipeline.layer_paths(out_dir or spec.out_dir, spec.basename, spec.exts)
    path['parquet'].parent.mkdir(parents=True, exist_ok=True)
    con = make_con()
    if not pipeline.is_fresh(path['parquet'], Path(got['path'])):
        log(f'{lid}: parquet (flat bbox, Hilbert order)')
        with pipeline.atomic_output(path['parquet']) as part:
            flat_parquet(Path(got['path']), part)
    counts = layer_counts(con, path['parquet'], lid)
    log(f'{lid}: {json.dumps({k: v for k, v in counts.items() if k != "state"})}')
    prop_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{path['parquet']}'").fetchall()
                 if 'GEOMETRY' not in r[1]]
    steps = (('geojson', 'parquet', lambda p: write_geojson_whole(make_con(), path['parquet'], p)),
             ('kml', 'geojson', lambda p: write_kml_from_geojson(path['geojson'], lid, p)),
             ('shapefile', 'geojson', lambda p: bake_formats.shapefile_zip_from_geojson(
                 path['geojson'], p, bake_formats.short_field_names(prop_cols))))
    for fmt, made_from, write in steps:
        if not pipeline.is_fresh(path[fmt], path[made_from]):
            deadline.check(f'{lid}: {fmt}')
            log(f'{lid}: {fmt}')
            with pipeline.atomic_output(path[fmt]) as part:
                write(part)

    md5 = pipeline.file_md5(path['parquet'])
    name = pipeline.versioned_names({'parquet': path['parquet']})['parquet']
    layer = {'id': lid, 'rows': counts['rows'],
             'parquet': {'url': f'{R2_PUBLIC}/{spec.r2_prefix}/{name}', 'bytes': path['parquet'].stat().st_size}}
    if not bake_filter_stats.is_fresh(bake_filter_stats.STATS_DIR / f'{lid}.json', layer):
        log(f'{lid}: filter stats')
        if not bake_filter_stats.bake_layer(layer, read=path['parquet']):
            raise RuntimeError(f'{lid}: no complete filter stats; re-run the bake')
    tile_work(lid, md5)
    pm, checks = rebake_tiles.build(layer, deadline, {}, src=path['parquet'])
    if not path['pmtiles'].exists() or pipeline.file_md5(path['pmtiles']) != pipeline.file_md5(pm):
        shutil.copyfile(pm, path['pmtiles'])
    summary = {'rows': counts['rows'], 'counts': counts, 'narrowed': checks['narrowed'],
               'tiles': {'fields': checks['fields'], 'max_zoom': checks['audit']['max_zoom'],
                         'probes': checks['tiles']},
               'pull': got, **pipeline.sizes_and_names(published(path))}
    pipeline.write_json(spec.summary, summary)
    log(json.dumps({k: v for k, v in summary.items() if k not in ('pull', 'tiles', 'counts')}, indent=2))
    return summary


# ── register ─────────────────────────────────────────────────────────────────

def _listed(counts: dict) -> str:
    """'2017 (23,895), 2014 (17,995)': values, most rows first."""
    return ', '.join(f'{v} ({n:,})' for v, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _ndem_notes(c: dict) -> list[str]:
    geom = c['geometry']
    points = sum(n for t, n in geom.items() if 'POINT' in t.upper())
    d = c['dates']
    year = (f"year, a year for {sum(d['year'].values()):,} rows: {_listed(d['year'])}")
    same = c.get('year_in_slideno') or {}
    if same.get('slideno') and same['slideno'] == same['same_year']:
        year += f', the year the slide number (slideno) of each of the {same["slideno"]:,} rows that have one ends in'
    return [
        f'Landslides NRSC (ISRO) mapped from satellite images and published on NDEM (National Database for '
        f'Emergency Management), {COMPILER}. {c["rows"]:,} landslides: {c["rows"] - points:,} drawn as polygons '
        f'and {points:,} as points, as published.',
        'NDEM joins mapping batches that each have their own columns, so most columns are blank in most rows; every '
        'column is kept as published, and states and districts are spelt as each batch spells them.',
        f'What the date fields hold, as far as the data shows: {year}; event_date, one date per batch for '
        f"{sum(d['event_date'].values()):,} rows: {_listed(d['event_date'])}, beside the satellite column, which "
        f"names the images (some with their own dates); occurrence, {_listed(d['occurrence'])}, and date_failu, "
        f"{_listed(d['date_failu'])}, on a few rows. {c['undated']:,} rows carry no date or year.",
        'The source does not say whether a year or date is when a batch was mapped, when its images were taken or '
        'when the landslides happened: read them as the mapping batch, not as the date a landslide happened.',
        f'The other landslide layers: {HAZARD} are zones of how prone the ground is, not landslides; {INVENTORY} has '
        f"GSI's landslides as points, with descriptions; Landslide polygons (GSI) outlines the landslides GSI mapped; "
        f'{DISTRICTS} ranks districts from the Landslide Atlas of India.',
    ]


def _gsi_notes(c: dict) -> list[str]:
    kinds = c['data_type']
    buffered = sum(n for k, n in kinds.items() if 'buffer' in k.lower())
    return [
        f'Landslides mapped by the Geological Survey of India, from the National Geoscience Data Repository (NGDR, '
        f'Bhukosh), {COMPILER}. {c["rows"]:,} landslides drawn as polygons, with landslide type (landslide_), '
        f'material (material_t), landform (geom_), land use (lulc), state, district and toposheet. data_type says '
        f'{buffered:,} were mapped as points and drawn as circles by the source; the rest were mapped as polygons.',
        'The source has no date column: nothing here says when a landslide happened or was mapped. wkt repeats '
        'each shape as text; every column is kept as published.',
        f"The other landslide layers: {INVENTORY} has GSI's landslides as points, with descriptions; Landslide "
        f'polygons (NDEM) has the landslides NRSC mapped from satellite images; {HAZARD} are zones of how prone the '
        f'ground is, not landslides; {DISTRICTS} ranks districts from the Landslide Atlas of India.',
    ]


def _shapefile_notes(c: dict) -> list[str]:
    out = []
    if sum(n for t, n in c['geometry'].items() if 'POINT' in t.upper()) and len(c['geometry']) > 1:
        out.append('A shapefile holds one geometry type, so the shapefile download has two: one of polygons and '
                   'one of points.')
    if c.get('long_text'):
        cols = ', '.join(c['long_text'])
        out.append(f'In the shapefile, {cols} is cut to {DBF_TEXT_MAX} characters, the most a .dbf field holds; '
                   'the other downloads keep it whole.')
    return out


def notes(lid: str, summ: dict) -> str:
    out = (_ndem_notes if lid == 'ndem_landslides' else _gsi_notes)(summ['counts'])
    out += _shapefile_notes(summ['counts'])
    out.append(reviewed_terms(lid)[1].strip())
    if lid == 'ndem_landslides':
        out.append('NRSC allows non-commercial use with the credit "Source: NRSC, ISRO/DOS" and a link to '
                   'www.nrsc.gov.in; the compiler\'s CC0 does not lift that.')
    if summ.get('narrowed'):
        out.append(rebake_tiles.NOTE)
    return ' '.join(out)


def search_tags(lid: str) -> list[str]:
    """The layer's tags, kept in search_tags.json (apply_search_tags.py)."""
    import apply_search_tags
    return json.loads(apply_search_tags.TAGS.read_text())[lid]


def catalog_entry(lid: str, summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    spec, cfg, got = SPECS[lid], LAYERS[lid], summ['pull']
    blocks = pipeline.format_blocks(EXT, summ['names'], summ['sizes'], f'{r2_public}/{spec.r2_prefix}')
    blocks['parquet']['upstream_url'] = got['url']
    blocks['parquet'] = {k: blocks['parquet'][k] for k in ('url', 'upstream_url', 'bytes')}
    entry = {'id': lid, 'level': spec.level_key, 'source': spec.source, 'rows': summ['rows'],
             **{fmt: blocks.get(fmt) for fmt in EXT}}
    entry.update({'licence': spec.licence,
                  'attribution': {'primary': {'name': cfg['source_org'], 'url': cfg['source_url']}, 'publisher': None},
                  'category': CATEGORY, 'provenance': 'curated', 'notes': notes(lid, summ),
                  'tags': search_tags(lid), 'fetched_at': got['pulled_at'],
                  'source_check': {'method': 'github_release', 'url': got['url'],
                                   'fingerprint': f'updated_at={got["updated_at"]} size={got["size"]}',
                                   'checked_at': got['pulled_at'], 'changed_at': got['updated_at']}})
    if cfg.get('requested_by'):
        entry['requested_by'] = dict(cfg['requested_by'])
    entry['refresh'] = refresh_block(entry, prev, got['pulled_at'])
    return entry


def register(lid: str, catalog_path: Path = pipeline.CATALOG_PATH, manifest_path: Path = pipeline.MANIFEST_PATH,
             summary_path: Path | None = None, r2_public: str | None = None) -> None:
    """Patch catalog.json + the manifest in place (never rebuild). Idempotent."""
    spec = SPECS[lid]

    def row(summ: dict, _r2: str) -> dict:
        got = summ['pull']
        return spec.manifest_row(summ, notes(lid, summ), version={
            'source_version': f'{TAG} release, sha256 {got["sha256"][:12]}'})
    spec.register(lambda summ, prev, r2: catalog_entry(lid, summ, prev, r2), row, catalog_path, manifest_path,
                  summary_path, r2_public)


def upload(lid: str) -> dict[str, str]:
    """Every published file to its content-versioned key (md5-skipped)."""
    return SPECS[lid].upload()


def main() -> None:
    def chosen(a) -> list[str]:
        return [a.layer] if a.layer else list(LAYERS)

    def each(fn: Callable[[str], object]) -> Callable:
        return lambda a: [fn(lid) for lid in chosen(a)]

    def bake_step(a) -> None:
        deadline = pipeline.Deadline(a.max_minutes)
        for lid in chosen(a):
            bake(lid, deadline=deadline)

    pipeline.step_cli(__doc__, {
        'pull': lambda a: pull(chosen(a), RAW, pipeline.get_json, lambda url, dest: pipeline.download(url, dest)),
        'bake': bake_step, 'register': each(register), 'upload': each(upload),
    }, ('--layer', {'choices': list(LAYERS)}), ('--max-minutes', {'type': float, 'default': 120}))


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    main()
