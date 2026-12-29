#!/usr/bin/env python3
"""
Rebake a catalog layer's map tiles (PMTiles) with popup fields only, or
build them for a layer that has none, from the layer's own parquet (or
GeoJSON when it has no parquet). The source data is never changed: the
parquet and downloads stay as they are; only the tiles are new.

Per layer:
  1. fetch the source (resumable; kept in WORK/<id>/)
  2. a local parquet with flat xmin/ymin/xmax/ymax for the checks (the
     catalog parquet as is, or the GeoJSON read into one)
  3. line-delimited GeoJSON of the popup fields, then tippecanoe with the
     house settings plus a smaller tile budget: polygons coalesce (merged
     shapes still cover the ground), lines and points thin out
  4. checks, by decoding tiles (never by HTTP status or size): at a low,
     a mid and the max zoom, decoded features and the area (polygons) or
     length (lines) they cover against the parquet, never worse than the
     tiles being replaced cover them; and the audit rule (audit_tiles.flag)
     must pass on the new file. A failing bake is tried again closer to
     tippecanoe's defaults (TILE_TRIES)
  5. upload to a new, versioned key (<stem>.<md5[:8]>.pmtiles; the old key
     is cached immutable for 7 days, and stays until the deploy that stops
     using it), then patch catalog.json (and the ingest manifest) in place

Popup fields: every column a click popup or /api/v1/locate would show (the
locate response already leaves out GIS artefact columns), minus geometry,
the flat bbox and nested columns. POPUP_FIELDS narrows a layer whose rows
carry dozens of columns; every column stays in the parquet and downloads.
The tiles also carry each low-cardinality column the Filter panel filters on
(build_filter_stats.tile_filter_columns), so the map can draw every filter.

Run (R2 creds in the env: CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY):
    python3 -u scripts/rebake_tiles.py fsi_beats gb_adm1      # build, check, upload, patch
    python3 -u scripts/rebake_tiles.py --flagged              # every layer audit_tiles flags
    python3 -u scripts/rebake_tiles.py fsi_beats --no-upload  # build + check only
    python3 -u scripts/rebake_tiles.py --minutes 120 ...      # stop cleanly between steps

Idempotent: each step's output is kept (written atomically, so a killed run
redoes only the step it was in), the key is the file's md5, uploads skip on
an md5 match, and the catalog patch is by layer id.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pipeline import log  # noqa: E402
import audit_tiles as at  # noqa: E402
from bake_formats import (  # noqa: E402
    BBOX,
    MIN_MAX_ZOOM,
    gis_artefact_columns,
    pmtiles_args,
    plain_popup_fields,
    tile_fields,
)
from build_filter_stats import panel_stats, stats_for_parquet, tile_filter_columns  # noqa: E402
import tile_probe  # noqa: E402
from pipeline import (  # noqa: E402
    R2_PUBLIC,
    public_r2_key,
    Deadline,
    OutOfTime,
    _remote_has,
    cached,
    download,
    file_md5,
    make_con,
    patch_json,
    patient_r2_client,
    r2_upload_retrying,
    read_head,
    upload_lock,
    write_json,
    TILES_WORK,
)
import tile_keys  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
MANIFEST = HERE / 'external-ingested.json'
WORK = TILES_WORK
LOCK_OWNER = f'rebake_tiles pid {os.getpid()}'

# tippecanoe's default budget is 500,000 bytes a tile, and dense layers fill
# their low-zoom tiles right up to it. A smaller budget keeps country-zoom
# tiles quick; coalescing (polygons, lines) keeps the ground covered.
MAX_TILE_BYTES = 300_000
# Coordinates per tile edge below the max zoom: 2^10 = 1,024 is still finer
# than the 512 px a tile is drawn at; the max zoom keeps tippecanoe's 4,096.
LOW_DETAIL = 10
# Tile settings tried in turn until the tiles pass the
# checks: the smaller tiles first; then tippecanoe's default detail (fine
# parcels in a small area turn to dust at country zoom with the lower one);
# then its default budget too (dense lines keep more length); last, shapes
# left unsimplified (tiny circles lose area when simplified: GSI's 5 m
# landslide buffers). (low detail, budget, suffix, extra flags). Never worse
# coverage than the tiles being replaced.
TILE_TRIES = ((LOW_DETAIL, MAX_TILE_BYTES, '', ()), (None, MAX_TILE_BYTES, '.full-detail', ()),
              (None, None, '.default-budget', ()),
              (None, MAX_TILE_BYTES, '.unsimplified', ('--no-line-simplification',)))
# Never bake fewer zooms than the tiles being replaced had (locate tests a
# point at the max zoom), nor fewer than bake_formats.MIN_MAX_ZOOM.
STEP_TIMEOUT_S = 4 * 3600
COVER_AT_MAX = (0.98, 1.02)     # polygon area in a decoded tile / the parquet's
COVER_BELOW_MAX = (0.9, 1.15)
DUCKDB_MEMORY = os.environ.get('TILES_DUCKDB_MEMORY', '12GB')
NOTE = ('Map tiles rebaked by bharatlas with the popup fields only; every column is in the'
        ' parquet and the downloads.')
NOTE_MARK = 'with the popup fields only'

# Layers whose rows carry more columns than a popup can show. Same choice as
# fsi_recorded_forest_area (scripts/ingest_big_layers.py TILE_FIELDS): names.
POPUP_FIELDS: dict[str, list[str]] = {
    'fsi_beats': ['Beat_Name', 'Name_of_RF', 'Name', 'COMP_NO', 'Range', 'Division', 'Circle_Nam',
                  'ST_Name', 'DT_Name'],
    'fsi_ranges': ['Range', 'Division', 'Circle_Nam', 'ST_Name', 'DT_Name'],
    'fsi_divisions': ['Division', 'Circle_Nam', 'ST_Name'],
    'fsi_circles': ['Circle_Nam', 'ST_Name'],
    # Landslide polygons (bake_landslide_polygons.py): NDEM's batches carry about 60 columns, most blank, and GSI's
    # a wkt copy of each shape.
    'ndem_landslides': ['slideno', 'state', 'district', 'taluk', 'name', 'year', 'event_date', 'occurrence',
                        'date_failu', 'satellite', 'source', 'source_dat', 'activity', 'lanslide_1', 'triggering',
                        'trigger', 'trigg_fact', 'geomorph', 'lithology', 'lulc', 'basin', 'sub_basin', 'toposheet',
                        'length_m', 'width_m', 'height_m', 'area_sqm'],
    'gsi_landslide_polygons': ['landslide_', 'material_t', 'data_type', 'geom_', 'lulc', 'state', 'district',
                               'toposheet', 'id'],
    # The first ten show in the pop-up: with why a water body is not in use, its long id goes last.
    'wbc1_water_bodies': ['State Name', 'District Name', 'Village Name', 'water_body_name',
                          'ref_water_body_type_id_name', 'water_body_ownership_name', 'ref_water_body_in_use_id_name',
                          'scheme_status_reason_name', 'water_spread_area_of_water_body',
                          'ref_selection_id_water_body_encroached_name', 'unique_id'],
    'slusi_soil_health': ['VILLAGE', 'DISTRICT', 'STATE', 'cycle', 'N', 'P', 'K', 'pH', 'EC', 'OC'],
    # LGD layers with bake_lgd_status.py's columns: the fields their tiles carried, plus each unit's LGD standing.
    'lgd_blocks': ['block_name', 'block_lgd', 'block_ver', 'b_pan_code', 'blkcode11', 'code2011', 'district',
                   'dist_lgd', 'dtcode11', 'state', 'state_lgd', 'stcode11',
                   'lgd_status', 'lgd_name', 'dist_lgd_now', 'dtname_now'],
    'lgd_panchayats': ['gp_name', 'gp_code', 'gpname', 'gpcode', 'blkname', 'block_name', 'blklgdcode', 'blk_lgdcod',
                       'b_pan_code', 'b_pan_name', 'd_pan_code', 'd_pan_name', 'sdtname', 'subdtname', 'sdt_lgd',
                       'dtname', 'dt_lgd', 'stname', 'st_lgd', 'vilname11', 'vilcode11', 'pan_local', 'sdtcode11',
                       'dtcode11', 'stcode11', 'st_2011', 'dt_2011', 'sdt_2011', 'dtcode14',
                       'lgd_status', 'lgd_name', 'dist_lgd_now', 'dtname_now'],
    'lgd_villages': ['vilname11', 'vil_lgd', 'vilnam_soi', 'vilcode11', 'gp_name', 'gp_code', 'block_name',
                     'block_lgd', 'sdtname', 'subdt_lgd', 'sdtcode11', 'dtname', 'dist_lgd', 'dtcode11', 'stname',
                     'state_lgd', 'stcode11', 'ac_no', 'Remark',
                     'lgd_status', 'lgd_name', 'dist_lgd_now', 'dtname_now'],
}


# ── fields ───────────────────────────────────────────────────────────────────

def popup_fields(layer_id: str, schema: list[tuple[str, str]], junk: set[str],
                 live_fields: list[str] | None = None) -> list[str]:
    """The columns the tiles carry, in parquet order: POPUP_FIELDS when the
    layer is listed, else every plain column but GIS artefacts, kept to the
    fields the live tiles already carry (a bake that chose popup fields, or
    what /api/v1/locate answers with, is never widened)."""
    names = {c for c, _ in schema}
    if layer_id in POPUP_FIELDS:
        missing = [f for f in POPUP_FIELDS[layer_id] if f not in names]
        if missing:
            raise ValueError(f'{layer_id}: popup fields {missing} are not in the source')
        return list(POPUP_FIELDS[layer_id])
    fields = plain_popup_fields(schema, junk)
    if live_fields is not None:
        fields = [c for c in fields if c in set(live_fields)]
        if live_fields and not fields:
            raise ValueError(f'{layer_id}: none of the live tile fields {live_fields} are in the source')
    return fields


def filter_stats(layer: dict, catalog: dict, src: Path, con, cache: Path) -> dict | None:
    """The column stats the viewer's Filter panel ranks (panel_stats); the
    probe reads the layer's parquet `src` once and is cached."""
    return panel_stats(layer, catalog, lambda: json.loads(cached(cache, lambda p: p.write_text(
        json.dumps(stats_for_parquet(src, con, probe=True), default=str))).read_text()))


# ── tiles ────────────────────────────────────────────────────────────────────

def tippecanoe_args(src: Path, out: Path, layer: str, fields: list[str], kind: str,
                    min_max_zoom: int, low_detail: int | None = LOW_DETAIL,
                    max_tile_bytes: int | None = MAX_TILE_BYTES, extra: tuple[str, ...] = ()) -> list[str]:
    """bake_formats.pmtiles_args (popup fields, -zg, extend zooms while
    still dropping) with a smaller tile budget and lower detail below the
    max zoom; polygons coalesce instead of dropping, so low zooms keep
    covering the ground. Lines and points thin out at low zoom: merging
    lines keeps every vertex, so it cannot shrink a tile of dense roads."""
    args = pmtiles_args(src, out, layer, fields, parallel=True, min_max_zoom=min_max_zoom)
    if kind == 'polygon':
        args[args.index('--drop-densest-as-needed')] = '--coalesce-densest-as-needed'
    if kind in ('point', 'polygon'):
        # No fixed thinning rate: each low-zoom tile keeps as many points as
        # the budget holds (the densest go first), not a sparse sample. -r
        # drops points only: a polygon layer's few points (NDEM_Landslides) stay.
        args.insert(args.index('--force'), '-r1')
    if not fields:
        args.insert(args.index('--force'), '-X')  # no attributes at all (-y with none keeps every one)
    more = list(extra)
    if max_tile_bytes is not None:
        more.insert(0, f'--maximum-tile-bytes={max_tile_bytes}')
    if low_detail is not None:
        more.append(f'--low-detail={low_detail}')
    if kind == 'polygon':
        more.append('--detect-shared-borders')  # neighbours simplify alike: no slivers or gaps
    i = args.index('--force')
    return args[:i] + more + args[i:]


def geometry_kind(con, parquet: Path) -> str:
    """'point', 'line' or 'polygon': the layer's most common geometry type."""
    t = con.execute(f"SELECT ST_GeometryType(geometry)::VARCHAR t, count(*) n FROM read_parquet('{parquet}') "
                    f"WHERE geometry IS NOT NULL GROUP BY t ORDER BY n DESC LIMIT 1").fetchone()[0].upper()
    return 'point' if 'POINT' in t else 'line' if 'LINE' in t else 'polygon'


def schema(con, parquet: Path) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{parquet}')").fetchall()]


# ── checks ───────────────────────────────────────────────────────────────────

def probe_points(con, parquet: Path, n: int = 4) -> list[tuple[float, float]]:
    """Points inside features spread through the file (bakes sort rows along a
    Hilbert curve, so row order spreads them over the map)."""
    rows = con.execute(f"SELECT count(*) FROM read_parquet('{parquet}')").fetchone()[0]
    picks = sorted({int(rows * q) for q in (0.15, 0.4, 0.65, 0.9)[:n]} | {0})[-n:]
    pts = []
    for i in picks:
        x, y = con.execute(f"SELECT ST_X(p), ST_Y(p) FROM (SELECT ST_PointOnSurface(geometry) p "
                           f"FROM read_parquet('{parquet}') WHERE geometry IS NOT NULL LIMIT 1 OFFSET {i})"
                           ).fetchone()
        pts.append((x, y))
    return pts


def amount_sql(kind: str, col: str, env: str) -> str:
    """SQL for the area (polygons) or length (lines) of `col` inside `env`,
    summed; '0' for points. Only the parts of the measured dimension are
    intersected (GEOS refuses a mixed-dimension overlay input). A shape whose
    ST_MakeValid GEOS rejects (a ring of identical points beside a real one)
    falls back to ST_Buffer(0), which drops the zero-area ring."""
    dim = {'polygon': 3, 'line': 2}.get(kind)
    if dim is None:
        return '0'
    measure = 'ST_Area' if kind == 'polygon' else 'ST_Length'
    fallback = f'ST_Buffer({col}, 0)' if kind == 'polygon' else col
    valid = f'ST_CollectionExtract(coalesce(TRY(ST_MakeValid({col})), {fallback}), {dim})'
    return f'coalesce(sum({measure}(ST_Intersection({valid}, {env}))), 0)'


def probes(con, parquet: Path, cache: Path) -> list[tuple[float, float]]:
    """probe_points, picked once per layer (written to `cache`): the live
    tiles and every new try are measured on the same probe tiles."""
    cached(cache, lambda p: p.write_text(json.dumps(probe_points(con, parquet))))
    return [tuple(pt) for pt in json.loads(cache.read_text())]


def check_zooms(max_zoom: int) -> list[int]:
    return sorted({min(3, max_zoom), min(5, max_zoom), min(8, max_zoom), max_zoom})


def tile_report(pm: Path, parquet: Path, con, kind: str, points: list[tuple[float, float]]) -> list[dict]:
    """Per probe tile at a low, a mid and the max zoom: decoded features vs
    parquet features meeting the tile, and the area (polygons) or length
    (lines) each covers inside it. Points compare counts only."""
    max_zoom = at.parse_header(read_head(pm, 127)).max_zoom
    return tile_probe.tile_report(pm, parquet, con, points, check_zooms(max_zoom),
                                  lambda col, env, z: amount_sql(kind, col, env),
                                  measured=kind in ('polygon', 'line'))


def worse_than(live: list[dict] | None, rows: list[dict], kind: str) -> list[str]:
    """Probe tiles (shared with the live tiles' report) the new tiles cover
    worse: polygons further from the parquet's area (by over a point), lines
    shorter (by over 5 points), points fewer (under 90%). Never ship worse
    coverage than the tiles being replaced."""
    before = {(r['z'], r['x'], r['y']): r for r in live or []}
    out = []
    for r in rows:
        old = before.get((r['z'], r['x'], r['y']))
        if not old:
            continue
        tile = f"z{r['z']}/{r['x']}/{r['y']}"
        if kind == 'point':
            if r['decoded'] < 0.9 * old['decoded']:
                out.append(f"{tile}: {r['decoded']:,} points decoded (live tiles {old['decoded']:,})")
        elif r['cover'] is not None and old['cover'] is not None:
            if kind == 'polygon' and abs(r['cover'] - 1) > abs(old['cover'] - 1) + 0.01:
                out.append(f"{tile}: polygons cover {r['cover']:.0%} of the parquet's area "
                           f"(live tiles {old['cover']:.0%})")
            if kind == 'line' and r['cover'] < old['cover'] - 0.05:
                out.append(f"{tile}: lines keep {r['cover']:.0%} of the parquet's length "
                           f"(live tiles {old['cover']:.0%})")
    return out


def report_problems(rows: list[dict], max_zoom: int, kind: str, live: list[dict] | None = None) -> list[str]:
    """The max zoom keeps every feature at its true area (a shortfall the
    `live` tiles share at the same tile, such as sub-pixel fragments
    tippecanoe drops at every zoom, is not new); below it, polygons still
    cover the ground (coalesced shapes do; a dropped one is a hole;
    tippecanoe turns sub-pixel polygons into dust squares of about the same
    total area, hence the band)."""
    shipped = {(r['z'], r['x'], r['y']): r['decoded'] for r in live or []}
    out = []
    for r in rows:
        tile = f"z{r['z']}/{r['x']}/{r['y']}"
        at_max = r['z'] == max_zoom
        if at_max and r['decoded'] < min(r['parquet'], shipped.get((r['z'], r['x'], r['y'])) or r['parquet']):
            out.append(f"{tile}: {r['decoded']:,} decoded < {r['parquet']:,} in the parquet")
        low, high = COVER_AT_MAX if at_max else COVER_BELOW_MAX
        if kind == 'polygon' and r['cover'] is not None and not low <= r['cover'] <= high:
            out.append(f"{tile}: polygons cover {r['cover']:.0%} of the parquet's area")
        if kind == 'line' and r['z'] == max_zoom and r['cover'] is not None and r['cover'] < 0.95:
            out.append(f"{tile}: lines keep {r['cover']:.0%} of the parquet's length")
    return out


# ── build ────────────────────────────────────────────────────────────────────

def source_of(layer: dict) -> tuple[str, str]:
    """(url, 'parquet' | 'geojson'): the parquet when the layer has one."""
    for fmt in ('parquet', 'geojson'):
        if (layer.get(fmt) or {}).get('url'):
            return layer[fmt]['url'], fmt
    raise ValueError(f"{layer['id']}: no parquet or geojson to bake tiles from")


def geometry_column(columns: list[tuple[str, str]]) -> str:
    return next(c for c, t in columns if 'GEOMETRY' in t.upper())


def flat_parquet(con, src: Path, fmt: str, part: Path) -> None:
    """A parquet with `geometry` and flat xmin/ymin/xmax/ymax, for the checks."""
    read = f"read_parquet('{src}')" if fmt == 'parquet' else f"ST_Read('{src}')"
    described = [(r[0], r[1]) for r in con.execute(f'DESCRIBE SELECT * FROM {read}').fetchall()]
    geom = geometry_column(described)
    cols = [c for c, _ in described]
    keep = ', '.join(f'"{c}"' for c in cols if c not in (*BBOX, geom))
    con.execute(f"""COPY (SELECT {keep + ', ' if keep else ''}{geom} AS geometry,
                    ST_XMin({geom}) xmin, ST_YMin({geom}) ymin, ST_XMax({geom}) xmax, ST_YMax({geom}) ymax
                    FROM {read} WHERE {geom} IS NOT NULL) TO '{part}' (FORMAT PARQUET)""")


def start_over_if_changed(work: Path, url: str) -> None:
    """Drop the steps kept in `work` when they were made from another source file: a layer's new parquet has a new
    URL, and tiles kept from the old one must not be published for it."""
    made_from = work / 'source.url'
    if made_from.exists() and made_from.read_text() == url:
        return
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    made_from.write_text(url)


def build(layer: dict, deadline: Deadline, catalog: dict | None = None,
          src: Path | None = None) -> tuple[Path, dict]:
    """The checked PMTiles file for one layer and its check record. `src`: a
    local copy of the layer's parquet (a new layer's bake, before the upload);
    by default the catalog's file is fetched."""
    lid = layer['id']
    work = WORK / lid
    if src is None:
        url, fmt = source_of(layer)
        start_over_if_changed(work, url)
        src = work / f'source.{fmt}'
        download(url, src)
    else:
        fmt = 'parquet'
    con = make_con()
    con.execute(f"SET temp_directory = '{work / 'duckdb_tmp'}'")
    con.execute('SET preserve_insertion_order = false')
    con.execute(f"SET memory_limit = '{DUCKDB_MEMORY}'")  # several bakes can share the host

    deadline.check(f'{lid}: flat parquet')
    src_cols = schema(con, src) if fmt == 'parquet' else []
    ready = {'xmin', 'ymax'} <= {c for c, _ in src_cols} and geometry_column(src_cols) == 'geometry'
    flat = src if ready else cached(work / 'flat.parquet', lambda p: flat_parquet(con, src, fmt, p))
    kind = geometry_kind(con, flat)
    columns = schema(con, flat)
    live = live_tiles(layer)
    junk = gis_artefact_columns()
    stats = filter_stats(layer, catalog or {}, src, con, work / 'filter_stats.json')
    fields = tile_fields(popup_fields(lid, columns, junk, live['fields'] if live else None),
                         tile_filter_columns(stats) if stats else [], columns)
    # Narrowed: the tiles leave out a column a reader could want (not just artefacts).
    narrowed = bool(set(popup_fields('', columns, junk)) - set(fields))
    log(f'  {lid}: {kind}s, tile fields {fields}')

    deadline.check(f'{lid}: live tiles report')
    points = probes(con, flat, work / 'probes.json')
    before = live_report(layer, work, flat, con, kind, points)
    seq = work / 'tiles.geojsonl'
    try:
        for i, (detail, budget, suffix, flags) in enumerate(TILE_TRIES):
            pm = work / f'tiles{suffix}.pmtiles'
            if not pm.exists():
                deadline.check(f'{lid}: GeoJSONSeq')
                cols = ''.join(f'"{f}", ' for f in fields)
                cached(seq, lambda p: con.execute(
                    f"COPY (SELECT {cols}geometry FROM read_parquet('{flat}') WHERE geometry IS NOT NULL) "
                    f"TO '{p}' WITH (FORMAT GDAL, DRIVER 'GeoJSONSeq')"))
                deadline.check(f'{lid}: tippecanoe')
                min_max_zoom = max(live['max_zoom'] if live else 0, MIN_MAX_ZOOM)
                log(f'  {lid}: tippecanoe, low detail {detail or "default"}, tile budget {budget or "default"} '
                    f'({seq.stat().st_size / 1e6:,.0f} MB in)')
                t0 = time.monotonic()
                cached(pm, lambda p: subprocess.run(
                    tippecanoe_args(seq, p, lid, fields, kind, min_max_zoom, detail, budget, flags),
                    check=True, capture_output=True,
                    timeout=min(STEP_TIMEOUT_S, max(60, deadline.end - deadline.clock()))))
                log(f'  {lid}: {pm.stat().st_size / 1e6:,.1f} MB of tiles in {time.monotonic() - t0:,.0f} s')
            deadline.check(f'{lid}: checks')
            checks, record = tile_checks(layer, pm, flat, con, kind, points, fields, narrowed,
                                         work / f'checks{suffix}.json', before)
            failed = checks['flags'] + checks['problems'] + worse_than(before, checks['tiles'], kind)
            if not failed:
                return pm, checks
            if i + 1 < len(TILE_TRIES):
                log(f'  {lid}: {failed}; trying the next tile settings')
        raise RuntimeError(f"{lid}: tiles fail the checks: {failed} (see {record})")
    finally:
        if not isinstance(sys.exc_info()[1], OutOfTime):  # a stopped run keeps it for the re-run
            seq.unlink(missing_ok=True)


def live_report(layer: dict, work: Path, flat: Path, con, kind: str,
                points: list[tuple[float, float]]) -> list[dict] | None:
    """tile_report of the tiles being replaced (None when there are none):
    the baseline worse_than holds the new tiles to. Written once."""
    url = (layer.get('pmtiles') or {}).get('url')
    if not url:
        return None
    record = work / 'live_report.json'
    if not record.exists():
        pm = work / 'live.pmtiles'
        download(url, pm)
        cached(record, lambda p: p.write_text(json.dumps(tile_report(pm, flat, con, kind, points))))
        pm.unlink()
    return json.loads(record.read_text())


def tile_checks(layer: dict, pm: Path, flat: Path, con, kind: str, points: list[tuple[float, float]],
                fields: list[str], narrowed: bool, record: Path,
                live: list[dict] | None = None) -> tuple[dict, Path]:
    """The check record of one tiles file (written once), with today's rule applied."""
    if not record.exists():
        audit = at.audit_archive(at.file_reader(pm))
        rows = tile_report(pm, flat, con, kind, points)
        out = {'kind': kind, 'fields': fields, 'narrowed': narrowed, 'audit': audit, 'tiles': rows}
        record.write_text(json.dumps(out, indent=1))
    checks = json.loads(record.read_text())
    # The rule may have changed since the record was written: apply today's.
    checks['flags'] = at.flag(checks['audit'], layer.get('rows'))
    checks['problems'] = report_problems(checks['tiles'], checks['audit']['max_zoom'], checks['kind'], live)
    for r in checks['tiles']:
        log(f"    z{r['z']}/{r['x']}/{r['y']}: decoded {r['decoded']:,}  parquet {r['parquet']:,}  cover {r['cover']}")
    return checks, record


def live_tiles(layer: dict) -> dict | None:
    """The audit of the tiles the catalog points at now (cached), or None."""
    pm = layer.get('pmtiles') or {}
    return at.cached_audit(pm['url'], pm.get('bytes')) if pm.get('url') else None


# ── publish ──────────────────────────────────────────────────────────────────

def versioned_key(layer: dict, md5: str) -> str:
    """<stem>.<md5[:8]>.pmtiles next to the current tiles, or next to the
    file the tiles were made from when the layer had none."""
    url = (layer.get('pmtiles') or {}).get('url') or source_of(layer)[0]
    key = public_r2_key(url)
    if key is None:
        raise ValueError(f'not an R2 public URL: {url}')
    return tile_keys.versioned_key(key, md5, 'pmtiles')


def with_note(notes: str | None) -> str:
    """Notes that say the tiles carry the popup fields only (said once)."""
    if notes and NOTE_MARK in notes:
        return notes
    if not notes:
        return NOTE
    return f"{notes}{'' if notes.rstrip().endswith(('.', ')')) else '.'} {NOTE}"


def patched_layer(layer: dict, key: str, nbytes: int, narrowed: bool) -> dict:
    """The layer pointing at the new tiles. The tiles are bharatlas's own
    now, so the compiler's tile link goes."""
    out = {**layer, 'pmtiles': {'url': f'{R2_PUBLIC}/{key}', 'bytes': nbytes}}
    if narrowed:
        out['notes'] = with_note(out.get('notes'))
    return out


def patch_catalog(lid: str, key: str, nbytes: int, narrowed: bool, catalog: Path = CATALOG,
                  manifest: Path = MANIFEST) -> None:
    def patch(c: dict) -> dict:
        c['layers'] = [patched_layer(layer, key, nbytes, narrowed) if layer['id'] == lid else layer
                       for layer in c['layers']]
        return c

    patch_json(catalog, patch)
    # The ingest manifest names each layer's files: keep it in step.
    rows = json.loads(manifest.read_text())
    for r in rows:
        if r.get('id') == lid and key.startswith(f"{r.get('r2_prefix')}/"):
            r['pmtiles_file'], r['pmtiles_bytes'] = key.rsplit('/', 1)[1], nbytes
            if narrowed:
                r['notes'] = with_note(r.get('notes'))
    write_json(manifest, rows)


def publish(layer: dict, pm: Path, checks: dict) -> str:
    md5 = file_md5(pm)
    key = versioned_key(layer, md5)
    s3 = patient_r2_client()
    if not _remote_has(s3, key, md5):  # the md5 skip, before taking the upload lock
        with upload_lock(owner=LOCK_OWNER):
            r2_upload_retrying(s3, pm, key)
    patch_catalog(layer['id'], key, pm.stat().st_size, checks['narrowed'])
    return key


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv: list[str]) -> int:
    args = argv[1:]
    do_upload = '--no-upload' not in args
    minutes = 600.0
    if '--minutes' in args:
        i = args.index('--minutes')
        minutes = float(args.pop(i + 1))
    ids = [a for a in args if not a.startswith('--')]
    catalog = json.loads(CATALOG.read_text())
    if '--flagged' in args:
        report = json.loads((at.CACHE / 'report.json').read_text())
        ids += [i for i, r in report.items() if r['reasons'] and i not in ids]
    if do_upload:
        missing = [k for k in ('CLOUDFLARE_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY')
                   if k not in os.environ]
        if missing:
            log(f'ERROR: not set in env: {missing}')
            return 2
    deadline = Deadline(minutes)
    failed = []
    for lid in ids:
        layer = next((x for x in catalog['layers'] if x['id'] == lid), None)
        if layer is None:
            log(f'{lid}: not in catalog.json')
            failed.append(lid)
            continue
        log(f'\n-> {lid}')
        try:
            pm, checks = build(layer, deadline, catalog)
            if do_upload:
                log(f'  {lid}: on R2 as {publish(layer, pm, checks)}')
        except OutOfTime as e:
            log(f'STOPPED: {e}; finished steps are kept, re-run to continue')
            return 3
        except (RuntimeError, ValueError, StopIteration, duckdb.Error,
                subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            tail = (getattr(e, 'stderr', None) or b'')[-800:]
            log(f'  FAILED {lid}: {e}' + (f"\n{tail.decode(errors='replace')}" if tail else ''))
            failed.append(lid)
    if failed:
        log(f'\nfailed: {failed}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(main(sys.argv))
