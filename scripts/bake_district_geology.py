#!/usr/bin/env python3
"""
Bake district_geology: the rock at the surface of every district, from GSI's maps, one feature per district per
rock class (requested by Ashwin Mahesh, req_LeizhizJux).

Each feature is all the ground of one rock class inside one district, as one (multi)polygon, with its area, its
share of the district, the ages and GSI's own wording of the main rock units in it, and the district's 1:50,000
coverage and main landforms. Rock classes are bharatlas's grouping of GSI's wording (scripts/geology_classes.py,
reviewed lookup scripts/geology_lithology_classes.csv); GSI's wording stays beside the class.

Sources (all GSI via NGDR / Bhukosh, compiled by ramSeraph/indianopenmaps, CC0 from the compiler):
  1:50,000 lithology   indian_land_features/geology NGDR_Lithology_50k (11 copies of one map; one kept)
  1:2,000,000 geology  indian_land_features/geology NGDR_Geology_2M: fill where the 1:50,000 map has no rock
  1:250,000 landforms  indian_land_features/geomorphology NGDR_Geomorphology_250k: the district's landforms
  districts            bharatlas lgd_districts (NIC Bharatmaps)

Where the 1:50,000 map has no rock (outside its extent, or areas it marks UNMAPPED), the 1:2,000,000 map fills
the gap, in separate features whose `scale` says so: the two scales never mix in one feature. Districts whose
1:50,000 gap is under 0.1% of their area take no fill.

Steps:
    python3 -u scripts/bake_district_geology.py fetch     # the four sources into the work folder (resumable)
    python3 -u scripts/bake_district_geology.py bake      # overlay, then the layer's parquet and downloads
    python3 -u scripts/bake_district_geology.py upload    # to environment/district-geology/, versioned keys
    python3 -u scripts/bake_district_geology.py register  # the catalog.json entry, patched in place

Restartable and idempotent: downloads resume and are never repeated; each overlay step is a table in
<work>/overlay.duckdb, made once (a killed run redoes only the step it was in); a re-run of bake rewrites the
same files, of upload skips unchanged files (md5), of register writes the same entry.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import geology_classes as gc  # noqa: E402
import pipeline  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
WORK = pipeline.work_dir('district_geology', 'DISTRICT_GEOLOGY_WORK')
RAW = WORK.parent / 'ramseraph' / 'land_water' / 'raw'   # shared with bake_land_water: one download
OUT = WORK / 'out'
DB = WORK / 'overlay.duckdb'
LAYER = 'district_geology'
BASENAME = 'District_Geology'
R2_PREFIX = 'environment/district-geology'
EXT = {'parquet': 'parquet', 'geojson': 'geojson', 'kml': 'kml', 'shapefile': 'shp.zip', 'pmtiles': 'pmtiles'}
RS = 'https://github.com/ramSeraph/indian_land_features/releases/download'
SOURCES = {
    'lith50k': f'{RS}/geology/NGDR_Lithology_50k.parquet',
    'geo2m': f'{RS}/geology/NGDR_Geology_2M.parquet',
    'landforms': f'{RS}/geomorphology/NGDR_Geomorphology_250k.parquet',
}
FORMAT_NAMES = {'geojson': 'GeoJSON', 'kml': 'KML', 'shapefile': 'shapefile', 'parquet': 'Parquet'}
SCALE_50K, SCALE_2M = '1:50,000', '1:2,000,000'
FILL_MIN_SHARE = 0.001   # a district takes 1:2M fill only when its 1:50k gap is at least this share of its area
TOP_UNITS, TOP_AGES, TOP_LANDFORMS = 3, 4, 5
COLUMNS = ['dist_lgd', 'dtname', 'state_lgd', 'stname', 'rock_class', 'rock', 'cover_type', 'scale', 'area_km2',
           'share_pct', 'ages', 'main_units', 'rock_groups', 'district_km2', 'mapped_50k_pct', 'fill_2m_pct',
           'landforms']
# The map's popup fields. main_units and landforms stay out: with them tippecanoe dropped features at z3, z4 and z6
# (holes at country zoom); without them it keeps every feature. They stay in the parquet, downloads and API.
TILE_FIELDS = ['dtname', 'stname', 'dist_lgd', 'rock', 'rock_class', 'scale', 'share_pct', 'ages']
LICENCE = 'CC0-1.0'   # owner 2026-12-07: CC0, as the GSI layers it is derived from (ramSeraph's CC0)
GSI_URL = 'https://bhukosh.gsi.gov.in/'


def raw(name: str) -> Path:
    return RAW / SOURCES[name].rsplit('/', 1)[1]


# ── fetch ────────────────────────────────────────────────────────────────────

def fetch() -> None:
    for name, url in SOURCES.items():
        pipeline.log(f'{name}: {url}')
        pipeline.download(url, raw(name))
    pipeline.cached(WORK / 'lith50k.one_copy.parquet', lambda part: pipeline.log(
        f'lith50k: dropped {drop_copies(raw("lith50k"), part):,} copies'))
    import bake_formats
    bake_formats.fetch_layer_file(CATALOG, 'lgd_districts', 'parquet', WORK / 'lgd_districts.parquet')
    pipeline.log('fetch done')


def drop_copies(src: Path, dst: Path) -> int:
    """GSI publishes the 1:50k map 11 times; keep one copy (bake_land_water's rule for gsi_lithology_50k)."""
    import bake_land_water
    return bake_land_water.drop_copies(src, dst, 'gid', pipeline.make_con())


# ── text summaries ───────────────────────────────────────────────────────────

def pct_text(part: float, whole: float) -> str:
    """'54%', or '<1%' for a share that rounds below 1."""
    share = 100 * part / whole if whole else 0
    return '<1%' if share < 0.5 else f'{round(share)}%'


def top_text(items: list[tuple[str | None, float]], n: int, blank: str) -> str | None:
    """'A 54%, B 30%, C 9%' for the n largest of (name, area); a name of None reads `blank`; '...' marks more."""
    merged: dict[str, float] = {}
    for name, area in items:
        key = name.strip() if name and name.strip() else blank
        merged[key] = merged.get(key, 0) + area
    whole = sum(merged.values())
    if not whole:
        return None
    ranked = sorted(merged.items(), key=lambda kv: (-kv[1], kv[0]))
    text = ', '.join(f'{k} {pct_text(v, whole)}' for k, v in ranked[:n])
    return text + (', ...' if len(ranked) > n else '')


# ── bake ─────────────────────────────────────────────────────────────────────

def has_table(con, name: str) -> bool:
    return bool(con.execute('SELECT 1 FROM duckdb_tables() WHERE table_name = ?', [name]).fetchall())


def step(con, name: str, sql: str) -> None:
    """CREATE TABLE name AS sql, unless an earlier run made it (each step commits on its own)."""
    if has_table(con, name):
        return
    t = time.time()
    con.execute(f'CREATE TABLE {name} AS {sql}')
    pipeline.log(f'  {name}: {con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]:,} rows, '
                 f'{time.time() - t:.0f}s')


def key(col: str) -> str:
    """A wording as the lookup keys it: without trailing whitespace (geology_classes.read_lookup)."""
    return f"regexp_replace({col}, '\\s+$', '')"


def bbox_join(a: str, b: str) -> str:
    return (f'{b}.xmin <= {a}.xmax AND {b}.xmax >= {a}.xmin AND {b}.ymin <= {a}.ymax AND {b}.ymax >= {a}.ymin '
            f'AND ST_Intersects({a}.g, {b}.g)')


def load_lookup(con) -> None:
    """lk(source, text, cls) from the reviewed lookup and era(age, era); stops on a wording the lookup lacks."""
    if not has_table(con, 'lk'):
        rows = [(s, t, c) for (s, t), c in gc.read_lookup(gc.LOOKUP).items()]
        con.execute('CREATE TABLE lk (source VARCHAR, text VARCHAR, cls VARCHAR)')
        con.executemany('INSERT INTO lk VALUES (?, ?, ?)', rows)
    missing = con.execute(f"""
        SELECT DISTINCT '1:50k', lithologic FROM read_parquet('{WORK / 'lith50k.one_copy.parquet'}')
        WHERE lithologic IS NOT NULL AND ('1:50k', {key('lithologic')}) NOT IN (SELECT (source, text) FROM lk)
        UNION ALL
        SELECT DISTINCT '1:2M', index_ FROM read_parquet('{raw('geo2m')}')
        WHERE index_ IS NOT NULL AND ('1:2M', {key('index_')}) NOT IN (SELECT (source, text) FROM lk)""").fetchall()
    if missing:
        raise SystemExit(f'{len(missing)} GSI wordings are not in {gc.LOOKUP.name} (first: {missing[:5]}); '
                         'add and review them: python3 scripts/geology_classes.py <lithology> <geology_2m>')
    if not has_table(con, 'era'):
        ages = [a for (a,) in con.execute(f"""
            SELECT DISTINCT age FROM read_parquet('{WORK / 'lith50k.one_copy.parquet'}') WHERE age IS NOT NULL
            UNION SELECT DISTINCT age FROM read_parquet('{raw('geo2m')}') WHERE age IS NOT NULL""").fetchall()]
        con.execute('CREATE TABLE era (age VARCHAR, era VARCHAR)')
        con.executemany('INSERT INTO era VALUES (?, ?)', [(a, gc.era(a)) for a in ages])


def overlay(con) -> None:
    """The steps up to pieces: every piece of rock inside a district at 1:50k, the gaps 1:2M fills, the 1:2M
    pieces inside them, and the landform areas per district."""
    lith, geo2m, land = WORK / 'lith50k.one_copy.parquet', raw('geo2m'), raw('landforms')
    step(con, 'd', f"""
        SELECT *, ST_XMin(g) xmin, ST_YMin(g) ymin, ST_XMax(g) xmax, ST_YMax(g) ymax, ST_Area_Spheroid(g) / 1e6 km2
        FROM (SELECT OBJECTID AS did, dist_lgd, dtname, state_lgd, stname,
                     ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(geometry))) AS g
              FROM read_parquet('{WORK / 'lgd_districts.parquet'}') WHERE geometry IS NOT NULL)""")
    load_lookup(con)
    src = ("SELECT *, ST_MakeValid(ST_GeomFromWKB(ST_AsWKB(geometry))) AS g, bbox.xmin AS xmin, bbox.ymin AS ymin, "
           "bbox.xmax AS xmax, bbox.ymax AS ymax FROM read_parquet('{}')")
    step(con, 'p50', f"""
        SELECT d.did, lk.cls, l.lithologic AS unit, l.age,
               coalesce(nullif(trim(l.group_name), ''), nullif(trim(l.supergroup), '')) AS grp,
               ST_CollectionExtract(ST_Intersection(d.g, l.g), 3) AS g
        FROM d JOIN ({src.format(lith)}) l ON {bbox_join('d', 'l')}
        JOIN lk ON lk.source = '1:50k' AND lk.text = {key('l.lithologic')}
        WHERE lk.cls <> 'outside_india'""")
    # GSI's 1:50k sheets overlap at their edges (both sheets map the strip): areas come from merged shapes, never
    # from summed pieces, or a district on a sheet edge counts that strip twice (Palwal summed to 124%).
    step(con, 'u50', """
        SELECT did, ST_Union_Agg(g) AS g FROM p50 WHERE cls <> 'not_mapped' GROUP BY did""")
    step(con, 'cover50', 'SELECT did, ST_Area_Spheroid(g) / 1e6 AS km2 FROM u50')
    step(con, 'gap', f"""
        SELECT d.did, ST_CollectionExtract(ST_Difference(d.g, u.g), 3) AS g
        FROM d JOIN u50 u USING (did) JOIN cover50 c USING (did)
        WHERE d.km2 - c.km2 >= {FILL_MIN_SHARE} * d.km2
        UNION ALL
        SELECT did, g FROM d WHERE did NOT IN (SELECT did FROM p50 WHERE cls <> 'not_mapped')""")
    step(con, 'p2m', f"""
        WITH gap AS (SELECT did, g, ST_XMin(g) xmin, ST_YMin(g) ymin, ST_XMax(g) xmax, ST_YMax(g) ymax
                     FROM gap WHERE NOT ST_IsEmpty(g))
        SELECT gap.did, lk.cls, m.index_ AS unit, m.age,
               coalesce(nullif(trim(m.group_), ''), nullif(trim(m.supergroup), '')) AS grp,
               ST_CollectionExtract(ST_Intersection(gap.g, m.g), 3) AS g
        FROM gap JOIN ({src.format(geo2m)}) m ON {bbox_join('gap', 'm')}
        JOIN lk ON lk.source = '1:2M' AND lk.text = {key('m.index_')}""")
    step(con, 'land', f"""
        SELECT d.did, f.legend_sho AS landform, sum(ST_Area_Spheroid(ST_Intersection(d.g, f.g))) / 1e6 AS km2
        FROM d JOIN ({src.format(land)}) f ON {bbox_join('d', 'f')}
        WHERE f.legend_sho IS NOT NULL AND f.legend_sho <> 'Unmapped'
        GROUP BY ALL""")
    step(con, 'pieces', f"""
        SELECT did, cls, '{SCALE_50K}' AS scale, unit, age, grp, g, ST_Area_Spheroid(g) / 1e6 AS km2
        FROM p50 WHERE cls <> 'not_mapped' AND NOT ST_IsEmpty(g)
        UNION ALL
        SELECT did, cls, '{SCALE_2M}', unit, age, grp, g, ST_Area_Spheroid(g) / 1e6
        FROM p2m WHERE NOT ST_IsEmpty(g)""")
    step(con, 'shapes', """
        SELECT *, ST_Area_Spheroid(g) / 1e6 AS km2 FROM (
            SELECT did, cls, scale, ST_Union_Agg(g) AS g FROM pieces GROUP BY ALL)""")


def summaries(con) -> dict:
    """Per feature (did, cls, scale): ages, main units and groups as text; per district: landforms."""
    def grouped(sql: str) -> dict:
        out: dict = {}
        for *key, name, km2 in con.execute(sql).fetchall():
            out.setdefault(tuple(key), []).append((name, km2))
        return out
    ages = grouped('SELECT did, cls, scale, era.era, sum(km2) FROM pieces LEFT JOIN era USING (age) GROUP BY ALL')
    units = grouped('SELECT did, cls, scale, unit, sum(km2) FROM pieces GROUP BY ALL')
    groups = grouped('SELECT did, cls, scale, grp, sum(km2) FROM pieces GROUP BY ALL')
    land = grouped('SELECT did, landform, km2 FROM land')
    return {
        'ages': {k: top_text(v, TOP_AGES, 'age not given') for k, v in ages.items()},
        'units': {k: top_text(v, TOP_UNITS, 'not named') for k, v in units.items()},
        'groups': {k: top_text([x for x in v if x[0]], TOP_UNITS, '') for k, v in groups.items()},
        'landforms': {k[0]: top_text(v, TOP_LANDFORMS, '') for k, v in land.items()},
    }


def feature_rows(con) -> list[tuple]:
    s = summaries(con)
    rows = con.execute(f"""
        SELECT s.did, d.dist_lgd, d.dtname, d.state_lgd, d.stname, s.cls, s.scale, s.km2, d.km2,
               coalesce(c.km2, 0), coalesce(f.km2, 0), ST_AsWKB(s.g)
        FROM shapes s JOIN d USING (did) LEFT JOIN cover50 c USING (did)
        LEFT JOIN (SELECT did, sum(km2) km2 FROM pieces WHERE scale = '{SCALE_2M}' GROUP BY did) f USING (did)
        ORDER BY d.stname, d.dtname, s.scale DESC, s.km2 DESC""").fetchall()
    out = []
    for did, dist, dtname, st, stname, cls, scale, km2, dkm2, cover, fill, wkb in rows:
        key = (did, cls, scale)
        label, cover_type = gc.CLASSES[cls]
        out.append((dist, dtname, st, stname, cls, label, cover_type, scale, round(km2, 2),
                    round(100 * km2 / dkm2, 2), s['ages'].get(key), s['units'].get(key), s['groups'].get(key),
                    round(dkm2, 1), round(min(100.0, 100 * cover / dkm2), 1), round(100 * fill / dkm2, 1),
                    s['landforms'].get(did), wkb))
    return out


def write_parquet(con, rows: list[tuple], dst: Path) -> None:
    types = ['INTEGER', 'VARCHAR', 'INTEGER', 'VARCHAR', 'VARCHAR', 'VARCHAR', 'VARCHAR', 'VARCHAR', 'DOUBLE',
             'DOUBLE', 'VARCHAR', 'VARCHAR', 'VARCHAR', 'DOUBLE', 'DOUBLE', 'DOUBLE', 'VARCHAR']
    con.execute('CREATE OR REPLACE TEMP TABLE f (' + ', '.join(f'{c} {t}' for c, t in zip(COLUMNS, types))
                + ', wkb BLOB)')
    con.executemany(f'INSERT INTO f VALUES ({", ".join("?" * (len(COLUMNS) + 1))})', rows)
    con.execute(f"COPY (SELECT * EXCLUDE (wkb), ST_GeomFromWKB(wkb) AS geometry FROM f) TO '{dst}' (FORMAT PARQUET)")


def bake() -> dict:
    WORK.mkdir(parents=True, exist_ok=True)
    con = pipeline.make_con(temp_dir=WORK / 'tmp', database=DB)
    overlay(con)
    rows = feature_rows(con)
    OUT.mkdir(parents=True, exist_ok=True)
    joined = OUT / 'joined.parquet'
    write_parquet(con, rows, joined)
    path = pipeline.layer_paths(OUT, BASENAME, EXT)
    out_con = pipeline.make_con(temp_dir=WORK / 'tmp')
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con=out_con)
    import bake_formats
    files = published(bake_formats.write_all_formats(out_con, path, LAYER, prop_cols, TILE_FIELDS))
    summary = {**stats(con, rows), **files}
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k not in ('sizes', 'classes')}, indent=2))
    return summary


def published(files: dict) -> dict:
    """The bake's {sizes, names} without the formats too big to publish (pipeline.FORMAT_MAX_BYTES: the upload
    leaves them out, so the catalog must too), and which those were (held_back)."""
    held = sorted(f for f, n in files['sizes'].items() if pipeline.over_format_limit(f, n))
    return {'sizes': {f: n for f, n in files['sizes'].items() if f not in held},
            'names': {f: n for f, n in files['names'].items() if f not in held}, 'held_back': held}


def stats(con, rows: list[tuple]) -> dict:
    districts = {(r[0], r[1]) for r in rows}
    fill = sorted({r[1] for r in rows if r[7] == SCALE_2M})
    by_class: dict[str, float] = {}
    for r in rows:
        by_class[r[4]] = by_class.get(r[4], 0) + r[8]
    lowest = con.execute("""
        SELECT d.dtname, round(100 * coalesce(c.km2, 0) / d.km2, 1) FROM d LEFT JOIN cover50 c USING (did)
        ORDER BY 2 LIMIT 5""").fetchall()
    fetched = time.time()   # the layer is made here: its date is the bake's
    return {'rows': len(rows), 'districts': len(districts), 'fill_districts': len(fill),
            'lowest_50k_cover': lowest, 'classes': dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
            'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(fetched))}


# ── publish ──────────────────────────────────────────────────────────────────

def upload() -> None:
    names = pipeline.upload_layer(OUT, BASENAME, EXT, R2_PREFIX)
    summary = json.loads((OUT / 'summary.json').read_text())
    if names != summary['names']:
        raise RuntimeError(f'uploaded names {names} differ from the bake summary {summary["names"]}')
    pipeline.log(f'uploaded: {names}')


def notes(s: dict) -> str:
    return (
        f"The rock at the surface of each district, from the Geological Survey of India's maps: one feature per "
        f"district per rock class ({s['rows']:,} features in {s['districts']:,} districts), with its area, its share "
        "of the district (share_pct), the ages present, GSI's own wording of the main rock units (main_units) and "
        "groups, and the district's main landforms from GSI's 1:250,000 geomorphology. Rock and sediment at the "
        "surface as mapped at 1:50,000; nothing about depth. Rock classes (rock, rock_class) are bharatlas's "
        "grouping of GSI's 2,201 rock descriptions (lookup published in the bharatlas repository, "
        "scripts/geology_lithology_classes.csv), not GSI's legend. cover_type: bedrock, cover (alluvium and other "
        "loose sediment, or ice) or cap (laterite, a weathering crust). Where the 1:50,000 map has no rock, the "
        "1:2,000,000 map fills the gap in features marked scale 1:2,000,000 (fill_2m_pct of the district; "
        f"{s['fill_districts']} districts, most of Leh and slivers of border districts); its group-named units "
        "take the rock the 1:50,000 map shows most inside them. mapped_50k_pct is the district's 1:50,000 cover. "
        "Shares total a little under 100% where the district line runs past GSI's coastline or border (Anand, 95%); "
        "Lakshadweep has no GSI map at either scale and no features. "
        + (f"No whole-layer {' or '.join(FORMAT_NAMES[f] for f in s['held_back'])} (too large to open); use "
           "Filter & export on the map for a state or district. " if s.get('held_back') else '') +
        "GSI's mapping spans many decades and sheets, so a unit's name can change at a sheet edge. District lines: "
        "lgd_districts (NIC). Licence: CC0, as the GSI layers it is made from (compiled by ramSeraph/indianopenmaps, "
        "DataMeet); credit the Geological Survey of India.")


def level_meta() -> dict:
    return {'label': 'Geology of each district (GSI)', 'unit': 'rock classes by district',
            'description': ("The rock at the surface of every district: each rock class's area and share, with ages, "
                            "GSI's rock units and the main landforms. From GSI's 1:50,000 map."),
            'seo_title': 'District Geology of India: rock types by district (GSI)',
            'seo_description': ("Rock types at the surface of every Indian district from GSI's 1:50,000 map: each "
                                "rock's share, ages and landforms. Download Parquet or shapefile.")}


def catalog_entry(s: dict) -> dict:
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
    return {'id': LAYER, 'level': LAYER, 'source': 'NGDR', 'rows': s['rows'], **blocks, 'licence': LICENCE,
            'attribution': {'primary': {'name': 'Geological Survey of India (NGDR / Bhukosh)', 'url': GSI_URL},
                            'publisher': None},
            'category': 'environment', 'provenance': 'curated', 'fetched_at': s['fetched_at'], 'notes': notes(s),
            'requested_by': {'name': 'Ashwin Mahesh'},
            'source_check': {'method': 'manual', 'url': SOURCES['lith50k'],
                             'reason': 'derived from gsi_lithology_50k, gsi_geology_2m and gsi_geomorphology_250k; '
                                       'rebake when they change'},
            'refresh': {'class': 'slow', 'check': 'weekly', 'rebuild': 'on_change', 'release': 'on_rebuild',
                        'audit': 'row count within 2% of the previous version; every district drawn by '
                                 'lgd_districts present; shares per district sum to at most 100',
                        'audited_at': None, 'next_due': None}}


def register() -> None:
    s = json.loads((OUT / 'summary.json').read_text())
    catalog = json.loads(CATALOG.read_text())
    pipeline.upsert_layer(catalog, catalog_entry(s), level_meta())
    pipeline.write_json(CATALOG, catalog)
    pipeline.log(f'{LAYER}: catalog entry written')


if __name__ == '__main__':
    steps = {'fetch': fetch, 'bake': bake, 'upload': upload, 'register': register}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
