#!/usr/bin/env python3
"""
Bake geoheritage_sites: India's National Geological Monuments and GSI geo-heritage sites, one point each, with the
district, the rock and landform at the point, how unusual that rock is for India, and what mining or forest is
mapped around it (requested by Ashwin Mahesh with district_geology, req_LeizhizJux).

The list (scripts/geoheritage_sites.csv) is reviewed by hand from:
  mines_2016      the Ministry of Mines' state-wise list of 2016 (Rajya Sabha; data.gov.in, 32 rows, 3 shown NA)
  wikipedia_list  Wikipedia's list of National Geological Monuments (35 in 2026): the 3 NA rows and those since
  unesco_2025     the 7 geo-heritage sites on UNESCO's Tentative List, 27 Aug 2025 (PIB, Ministry of Mines)
Points come from Wikidata (CC0); `precision` says whether a point is the site itself or only near it.

Around each site, recomputed on every bake from the layers bharatlas refreshes: the nearest mapped mine or adit and
how many lie within 5 km (osm_mines_caves), GSI mineral deposits and coal blocks within 5 km, and whether the
point is inside recorded forest (fsi_recorded_forest_area). A missing mine means none is mapped, not none there.

Steps:
    python3 -u scripts/bake_geoheritage_sites.py fetch     # the official list and the input layers (cached)
    python3 -u scripts/bake_geoheritage_sites.py bake      # check the list, join, write every format
    python3 -u scripts/bake_geoheritage_sites.py upload    # to environment/geoheritage-sites/, versioned keys
    python3 -u scripts/bake_geoheritage_sites.py register  # the catalog.json entry, patched in place

Idempotent: fetch skips files it has; bake rewrites the same files from the same inputs; upload skips unchanged
files (md5); register writes the same entry. The bake stops when data.gov.in's list has a row the reviewed list
lacks, so a new official site is never left out silently.
"""
from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from bake_district_geology import top_text  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
SITES = HERE / 'geoheritage_sites.csv'
RAW = ROOT / 'data' / 'raw' / 'geoheritage'
WORK = pipeline.work_dir('geoheritage_sites', 'GEOHERITAGE_WORK')
OUT = WORK / 'out'
GEOLOGY = WORK.parent / 'district_geology'       # district_geology's work folder: its districts, map and layer
LAYER = 'geoheritage_sites'
BASENAME = 'Geoheritage_Sites'
R2_PREFIX = 'environment/geoheritage-sites'
EXT = {'parquet': 'parquet', 'geojson': 'geojson', 'kml': 'kml', 'shapefile': 'shp.zip', 'pmtiles': 'pmtiles'}
DATAGOV_RESOURCE = 'f88f1c28-d16c-4aa0-ba28-7b92da4542b4'
DATAGOV_TEXT = 'geological_heritage_site__national_geological_monument'
LICENCE = 'CC-BY-4.0'      # straight from the government's list (owner rule 2026-12-06); Wikidata points are CC0
GSI_URL = 'https://www.gsi.gov.in/'
NEAR_KM = 5
ROCK_RADIUS_M = 1000   # rocks_1km: the rocks mapped within this distance of the point
INDIA_LCC = 'EPSG:7755'    # WGS 84 / India NSF LCC: metres, for distances to polygons

PRECISION = {'site': 'the site itself', 'approximate': 'near the site (within a few km)',
             'village': 'the village named', 'town': 'the town named', 'block': 'the block (CD block) named',
             'nearby_feature': 'a named feature beside the site'}
STATUS = ('National Geological Monument', 'GSI geo-heritage site')
SOURCE_TEXT = {'mines_2016': 'Ministry of Mines, state-wise list of 2016 (Rajya Sabha; data.gov.in)',
               'wikipedia_list': "Wikipedia's list of National Geological Monuments (GSI's own list is not online)",
               'unesco_2025': "UNESCO Tentative List, 27 Aug 2025 (PIB, Ministry of Mines' review of 2025)"}
SOURCE_URL = {'mines_2016': f'https://www.data.gov.in/resource/{DATAGOV_RESOURCE}',
              'wikipedia_list': 'https://en.wikipedia.org/wiki/National_Geological_Monuments_of_India',
              'unesco_2025': 'https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/dec/'
                             'doc20251231748501.pdf'}
INPUT_LAYERS = {'mines': 'osm_mines_caves', 'deposits': 'gsi_mineral_deposits', 'coal': 'gsi_coal_blocks',
                'forest': 'fsi_recorded_forest_area'}
INPUTS = {'districts': GEOLOGY / 'lgd_districts.parquet', 'lith': GEOLOGY / 'lith50k.one_copy.parquet',
          'landforms': WORK.parent / 'ramseraph' / 'land_water' / 'raw' / 'NGDR_Geomorphology_250k.parquet',
          'district_geology': GEOLOGY / 'out' / 'District_Geology.parquet',
          **{k: WORK / f'{v}.parquet' for k, v in INPUT_LAYERS.items()}}
COLUMNS = ['site_id', 'name', 'what', 'status', 'declared', 'unesco_tentative', 'place', 'dist_lgd', 'dtname',
           'state_lgd', 'stname', 'rock', 'rock_class', 'gsi_rock', 'rock_age', 'rock_group', 'rocks_1km',
           'rock_share_pct',
           'rock_vs_india', 'landform', 'nearest_mine_km', 'mines_5km', 'deposits_5km', 'coal_blocks_5km',
           'in_recorded_forest', 'around', 'precision', 'location', 'wikidata', 'source', 'source_url']
TILE_FIELDS = ['name', 'what', 'status', 'dtname', 'stname', 'rock', 'landform', 'rock_vs_india', 'around']


# ── the reviewed list ────────────────────────────────────────────────────────

def read_sites(path: Path) -> list[dict]:
    """The reviewed list, typed; stops on a precision, status or source the bake does not know."""
    sites = []
    with path.open(newline='') as f:
        for r in csv.DictReader(f):
            for col, allowed in (('precision', PRECISION), ('status', STATUS), ('source', SOURCE_TEXT)):
                if r[col] not in allowed:
                    raise ValueError(f'{r["site_id"]}: {col} {r[col]!r} is not one of {list(allowed)}')
            sites.append({**r, 'lat': float(r['lat']), 'lon': float(r['lon']),
                          'declared': int(r['declared']) if r['declared'] else None,
                          'datagov_sno': int(r['datagov_sno']) if r['datagov_sno'] else None,
                          'unesco_tentative': r['unesco_tentative'] == 'yes'})
    return sites


def check_official(sites: list[dict], records: list[dict]) -> None:
    """Every row of data.gov.in's list is a site (an NA row may be any site filled in from elsewhere)."""
    have = {s['datagov_sno'] for s in sites if s.get('datagov_sno')}
    missing = [f"{r['s_no_']}: {r[DATAGOV_TEXT]}" for r in records
               if int(r['s_no_']) not in have and r[DATAGOV_TEXT].strip().upper() != 'NA']
    if missing:
        raise SystemExit(f'data.gov.in lists sites {SITES.name} lacks: {missing}; add and review them')


# ── fetch ────────────────────────────────────────────────────────────────────

def fetch() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    official = RAW / 'datagov_2016.json'
    if not official.exists():
        answer = pipeline.datagov_get(DATAGOV_RESOURCE, pipeline.datagov_api_key(), limit=100)
        pipeline.write_json(official, answer)
    import bake_formats
    WORK.mkdir(parents=True, exist_ok=True)
    for name, layer in INPUT_LAYERS.items():
        bake_formats.fetch_layer_file(CATALOG, layer, 'parquet', INPUTS[name])
    missing = [str(p) for p in INPUTS.values() if not p.exists()]
    if missing:
        raise SystemExit(f'run bake_district_geology.py fetch and bake first: {missing}')
    pipeline.log('fetch done')


# ── bake ─────────────────────────────────────────────────────────────────────

def lookup_class(text: str | None) -> str | None:
    """The rock class district_geology gives GSI's 1:50,000 wording (the reviewed lookup)."""
    import geology_classes as gc
    if not hasattr(lookup_class, 'table'):
        lookup_class.table = gc.read_lookup(gc.LOOKUP)
    return lookup_class.table.get(('1:50k', text.rstrip())) if text else None


def pressure_text(mine_km: float | None, mines: int, deposits: list[str], coal: list[str], forest: bool) -> str:
    """One line on what is mapped around a site."""
    parts = []
    if mine_km is not None and mine_km <= NEAR_KM:
        parts.append(f'mine or adit {mine_km:.1f} km away ({mines} within {NEAR_KM} km)')
    if deposits:
        parts.append(f'GSI deposit within {NEAR_KM} km: ' + ', '.join(deposits))
    if coal:
        parts.append(f'coal block within {NEAR_KM} km: ' + ', '.join(coal))
    if forest:
        parts.append('inside recorded forest')
    return '; '.join(parts) or f'none mapped within {NEAR_KM} km'


def site_rows(con, sites: list[dict]) -> list[dict]:
    """Each site with its district, rock, landform and what is mapped around it."""
    con.execute('CREATE OR REPLACE TEMP TABLE s (site_id VARCHAR, lon DOUBLE, lat DOUBLE)')
    con.executemany('INSERT INTO s VALUES (?, ?, ?)', [(x['site_id'], x['lon'], x['lat']) for x in sites])
    con.execute('CREATE OR REPLACE TEMP TABLE p AS SELECT site_id, ST_Point(lon, lat) AS g, '
                f"ST_Transform(ST_Point(lon, lat), 'EPSG:4326', '{INDIA_LCC}', always_xy := true) AS m FROM s")
    src = {k: f"read_parquet('{v}')" for k, v in INPUTS.items()}

    def by_site(sql: str) -> dict[str, tuple]:
        return {r[0]: r[1:] for r in con.execute(sql).fetchall()}

    def metres(geom: str) -> str:
        return f"ST_Transform(ST_GeomFromWKB(ST_AsWKB({geom})), 'EPSG:4326', '{INDIA_LCC}', always_xy := true)"

    # The district: the one the point is in, else (a point on an islet or the coast) the nearest within 10 km.
    district = by_site(f"""
        SELECT site_id, dist_lgd, dtname, state_lgd, stname FROM (
            SELECT p.site_id, d.dist_lgd, d.dtname, d.state_lgd, d.stname,
                   row_number() OVER (PARTITION BY p.site_id ORDER BY ST_Distance(p.m, {metres('d.geometry')})) n
            FROM p JOIN {src['districts']} d
              ON ST_DWithin(p.g, ST_GeomFromWKB(ST_AsWKB(d.geometry)), 0.1)
            WHERE ST_Distance(p.m, {metres('d.geometry')}) <= 10000) WHERE n = 1""")
    rock = by_site(f"""
        SELECT p.site_id, any_value(l.lithologic), any_value(l.age),
               any_value(coalesce(nullif(trim(l.formation), ''), nullif(trim(l.group_name), ''),
                                  nullif(trim(l.supergroup), '')))
        FROM p JOIN {src['lith']} l ON l.bbox.xmin <= ST_X(p.g) AND l.bbox.xmax >= ST_X(p.g)
          AND l.bbox.ymin <= ST_Y(p.g) AND l.bbox.ymax >= ST_Y(p.g)
          AND ST_Intersects(ST_GeomFromWKB(ST_AsWKB(l.geometry)), p.g)
        WHERE upper(l.lithologic) <> 'UNMAPPED' GROUP BY p.site_id""")
    # The rocks within ROCK_RADIUS_M: a point a little off the site, or a small feature (a laterite cap, a gneiss
    # hillock), can miss the rock it shows. Overlapping sheets map a strip twice, so each rock's area is a union.
    deg = ROCK_RADIUS_M / 100_000   # a bbox margin wider than the radius at India's latitudes
    near_rocks: dict[str, list] = {}
    for sid, unit, m2 in con.execute(f"""
            WITH b AS (SELECT site_id, ST_X(g) x, ST_Y(g) y, ST_Buffer(m, {ROCK_RADIUS_M}) buf FROM p)
            SELECT b.site_id, trim(l.lithologic),
                   ST_Area(ST_Union_Agg(ST_Intersection(b.buf, {metres('l.geometry')})))
            FROM b JOIN {src['lith']} l ON l.bbox.xmin <= b.x + {deg} AND l.bbox.xmax >= b.x - {deg}
              AND l.bbox.ymin <= b.y + {deg} AND l.bbox.ymax >= b.y - {deg}
            WHERE upper(l.lithologic) <> 'UNMAPPED'
              AND ST_Intersects(b.buf, {metres('l.geometry')})
            GROUP BY ALL""").fetchall():
        near_rocks.setdefault(sid, []).append((unit, m2))
    landform = by_site(f"""
        SELECT p.site_id, any_value(g.legend_sho)
        FROM p JOIN {src['landforms']} g ON g.bbox.xmin <= ST_X(p.g) AND g.bbox.xmax >= ST_X(p.g)
          AND g.bbox.ymin <= ST_Y(p.g) AND g.bbox.ymax >= ST_Y(p.g)
          AND ST_Intersects(ST_GeomFromWKB(ST_AsWKB(g.geometry)), p.g)
        GROUP BY p.site_id""")
    mines = by_site(f"""
        SELECT p.site_id, min(ST_Distance_Spheroid(p.g, ST_GeomFromWKB(ST_AsWKB(m.geometry)))) / 1000,
               count(*) FILTER (WHERE ST_Distance_Spheroid(p.g, ST_GeomFromWKB(ST_AsWKB(m.geometry)))
                                <= {NEAR_KM * 1000})
        FROM p, {src['mines']} m
        WHERE m.man_made IN ('mineshaft', 'adit') OR m.historic IN ('mine', 'mine_shaft', 'mine_adit')
        GROUP BY p.site_id""")
    deposits = by_site(f"""
        SELECT p.site_id, string_agg(DISTINCT trim(d.mineral_or) || ' (' || trim(d.locality) || ')', ', ')
        FROM p, {src['deposits']} d
        WHERE ST_Distance_Spheroid(p.g, ST_GeomFromWKB(ST_AsWKB(d.geometry))) <= {NEAR_KM * 1000}
        GROUP BY p.site_id""")
    coal = by_site(f"""
        SELECT p.site_id, string_agg(DISTINCT trim(c.block_name), ', ')
        FROM p, {src['coal']} c
        WHERE ST_DWithin(p.g, ST_GeomFromWKB(ST_AsWKB(c.geometry)), 0.1)
          AND ST_Distance(p.m, {metres('c.geometry')}) <= {NEAR_KM * 1000}
        GROUP BY p.site_id""")
    forest = by_site(f"""
        SELECT DISTINCT p.site_id FROM p JOIN {src['forest']} f
          ON ST_Intersects(ST_GeomFromWKB(ST_AsWKB(f.geometry)), p.g)""")
    geology = {(r[0], r[1]): r[2:] for r in con.execute(f"""
        SELECT dist_lgd, rock_class, share_pct, vs_india FROM {src['district_geology']}
        WHERE scale = '1:50,000'""").fetchall()}

    import geology_classes as gc
    rows = []
    for x in sites:
        sid = x['site_id']
        dist_lgd, dtname, state_lgd, stname = district.get(sid, (None,) * 4)
        gsi_rock, age, group = rock.get(sid, (None,) * 3)
        cls = lookup_class(gsi_rock)
        share, vs = geology.get((dist_lgd, cls), (None, None))
        mine_km, n_mines = mines.get(sid, (None, 0))
        deps = deposits.get(sid, (None,))[0]
        blocks = coal.get(sid, (None,))[0]
        in_forest = sid in forest
        rows.append({
            'site_id': sid, 'name': x['name'], 'what': x['what'], 'status': x['status'], 'declared': x['declared'],
            'unesco_tentative': x['unesco_tentative'], 'place': x['place'], 'dist_lgd': dist_lgd, 'dtname': dtname,
            'state_lgd': state_lgd, 'stname': stname, 'rock': gc.CLASSES[cls][0] if cls else None,
            'rock_class': cls, 'gsi_rock': gsi_rock.strip() if gsi_rock else None, 'rock_age': age,
            'rock_group': group, 'rocks_1km': top_text(near_rocks.get(sid, []), 3, 'unnamed'),
            'rock_share_pct': share, 'rock_vs_india': vs,
            'landform': landform.get(sid, (None,))[0],
            'nearest_mine_km': round(mine_km, 2) if mine_km is not None else None, 'mines_5km': n_mines,
            'deposits_5km': deps, 'coal_blocks_5km': blocks, 'in_recorded_forest': in_forest,
            'around': pressure_text(mine_km, n_mines, deps.split(', ') if deps else [],
                                    blocks.split(', ') if blocks else [], in_forest),
            'precision': x['precision'], 'location': PRECISION[x['precision']], 'wikidata': x['wikidata'],
            'source': SOURCE_TEXT[x['source']], 'source_url': SOURCE_URL[x['source']],
            'lon': x['lon'], 'lat': x['lat']})
    return rows


def write_parquet(con, rows: list[dict], dst: Path) -> None:
    tmp = dst.with_suffix('.rows.json')
    tmp.write_text(json.dumps(rows, ensure_ascii=False))
    cols = ', '.join(COLUMNS)
    con.execute(f"""COPY (SELECT {cols}, ST_Point(lon, lat) AS geometry FROM read_json('{tmp}', format = 'array')
                     ORDER BY stname, dtname, name) TO '{dst}' (FORMAT PARQUET)""")
    tmp.unlink()


def bake() -> dict:
    sites = read_sites(SITES)
    check_official(sites, json.loads((RAW / 'datagov_2016.json').read_text())['records'])
    con = pipeline.make_con(temp_dir=WORK / 'tmp', memory_limit='8GB')
    rows = site_rows(con, sites)
    for r in rows:
        named = next(s['district_named'] for s in sites if s['site_id'] == r['site_id'])
        if (r['dtname'] or '').lower().replace(' ', '') != named.lower().replace(' ', ''):
            pipeline.log(f"  check: {r['site_id']} named in {named}, falls in {r['dtname']} ({r['precision']})")
    OUT.mkdir(parents=True, exist_ok=True)
    joined = OUT / 'joined.parquet'
    write_parquet(con, rows, joined)
    path = pipeline.layer_paths(OUT, BASENAME, EXT)
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con=con)
    import bake_formats
    files = bake_formats.write_all_formats(con, path, LAYER, prop_cols, TILE_FIELDS, keep_all=True)
    summary = {'rows': len(rows), 'monuments': sum(r['status'] == STATUS[0] for r in rows),
               'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime()), 'held_back': [], **files}
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k != 'sizes'}, indent=2))
    return summary


# ── publish ──────────────────────────────────────────────────────────────────

def upload() -> None:
    names = pipeline.upload_layer(OUT, BASENAME, EXT, R2_PREFIX)
    summary = json.loads((OUT / 'summary.json').read_text())
    if names != summary['names']:
        raise RuntimeError(f'uploaded names {names} differ from the bake summary {summary["names"]}')
    pipeline.log(f'uploaded: {names}')


def where_points_are(sites: list[dict]) -> str:
    """Where the points come from and how near the site each is, counted from the reviewed list."""
    count = {k: sum(x['precision'] == k for x in sites) for k in PRECISION}
    named = count['village'] + count['town'] + count['block']
    lgd = [x['place'] for x in sites if x['location_from'].startswith('lgd_')]
    return (f"{count['site']} of the {len(sites)} points are the site itself; {count['approximate']} are near it "
            f"(within a few km), {count['nearby_feature']} a named feature beside it, and {named} only the village, "
            "town or block named (precision and location say which). Points are from Wikidata (CC0), except "
            f"{' and '.join(lgd)}, placed in the village or block named from the Local Government Directory "
            "(CC-BY-4.0). ")


def notes(s: dict, sites: list[dict] | None = None) -> str:
    sites = read_sites(SITES) if sites is None else sites
    return (
        f"India's National Geological Monuments ({s['monuments']}) and the GSI geo-heritage sites on UNESCO's "
        "Tentative List that are not among them, one point each: what the site shows (what), the year it was "
        "declared, whether it is on UNESCO's Tentative List (27 Aug 2025), its district, the rock and landform "
        "at the point from GSI's 1:50,000 and 1:250,000 maps (rock, gsi_rock, landform), and that rock's share "
        "of the district and how unusual it is for India (rock_share_pct, rock_vs_india, as in district_geology). "
        "A point a little off the site, or a feature smaller than the map shows (a laterite cap, a gneiss "
        "hillock), can miss the rock the site is known for: rocks_1km lists GSI's rocks within 1 km with their "
        "shares. "
        "Around each site (around), recomputed on every rebuild: the nearest mine or adit mapped in OpenStreetMap "
        f"and how many lie within {NEAR_KM} km, GSI mineral deposits and coal blocks within {NEAR_KM} km, and "
        "whether the point is inside recorded forest (FSI). OpenStreetMap maps few mines and no quarry layer is "
        "used, so 'none mapped' does not mean none there. GSI has identified about 92 geo-heritage sites (PIB, "
        "2023) but publishes no list of them; this layer holds the ones a public list names. The list: the "
        "Ministry of Mines' state-wise list of 2016 (data.gov.in), Wikipedia's list of National Geological "
        "Monuments for the three rows that list shows as NA and the sites declared since, and PIB for the UNESCO "
        "sites. " + where_points_are(sites)
        + "Licence: CC-BY-4.0; credit the Ministry of Mines and the Geological Survey of India; "
        "the around column uses OpenStreetMap (ODbL, © OpenStreetMap contributors).")


def level_meta() -> dict:
    return {'label': 'Geo-heritage sites (GSI)', 'unit': 'sites',
            'description': ("India's National Geological Monuments and GSI geo-heritage sites: what each shows, "
                            "its rock and landform, and the mining or forest mapped around it."),
            'seo_title': 'National Geological Monuments of India: map of geo-heritage sites',
            'seo_description': ("Map of India's National Geological Monuments and GSI geo-heritage sites with "
                                "district, rock, landform and nearby mines. Download Parquet, GeoJSON, KML.")}


def catalog_entry(s: dict) -> dict:
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
    return {'id': LAYER, 'level': LAYER, 'source': 'GSI', 'rows': s['rows'], **blocks, 'licence': LICENCE,
            'attribution': {'primary': {'name': 'Geological Survey of India, Ministry of Mines', 'url': GSI_URL},
                            'publisher': None},
            'category': 'environment', 'provenance': 'curated', 'fetched_at': s['fetched_at'], 'notes': notes(s),
            'requested_by': {'name': 'Ashwin Mahesh'},
            'source_check': {'method': 'manual', 'url': SOURCE_URL['mines_2016'],
                             'reason': 'a reviewed list: re-read data.gov.in, PIB and Wikipedia for new '
                                       'declarations; the around column changes with osm_mines_caves, '
                                       'gsi_mineral_deposits, gsi_coal_blocks and fsi_recorded_forest_area'},
            'refresh': {'class': 'regular', 'check': 'weekly', 'rebuild': 'monthly_if_changed',
                        'release': 'on_rebuild',
                        'audit': 'every row of the data.gov.in list is a site; every site in a district',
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
