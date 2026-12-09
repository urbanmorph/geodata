"""
Build two derived datasets for the home ward search, kept apart because their licences differ.

A. Official ward names (government, CC-BY-4.0 with credit) for ward maps that carry only numbers.
   Lists are found and extracted by hand (or by an agent) into data/wards_derived/official/<layer>/:
   raw/ (each source file as served), sources.json (url, date, licence, sha256), pass1.csv and pass2.csv (two
   independent extractions) and findings.json (status, vintage reasoning). This script checks them, it never
   resolves a disagreement: a name is accepted only when both passes agree, the number is a ward on the map,
   the number has one name and the counts fit; everything else goes to issues.csv. OpenStreetMap is used only
   to say whether a name sits plausibly where the map puts the ward; no OSM name is ever copied into A.

B. A neighbourhood index (OpenStreetMap, ODbL): every named place (place=suburb|neighbourhood|quarter|locality|
   hamlet|village, and named landuse=locality) in each ward city, placed in the ward of each of the city's maps
   that contains it, with a flag for areas that span wards. Checks: containment re-tested with shapely (not
   DuckDB), names twice in a city flagged as ambiguous, a 50-name sample reviewed against Overture divisions
   and the feature's wikidata tag, and keys that collide with ward names reported.

OpenStreetMap comes from a dated Geofabrik India extract (md5-checked; the same source as the repo's other OSM
layers), read with DuckDB's ST_ReadOSM in three cached passes (the named places, the ways their relations are made
of, the nodes of those ways), then cut per city. Overpass was tried first: it turns away automated load.

Every step's result is cached as it is made (data/wards_derived/cache/, backed up to R2 under
cache/wards_derived/ unless --local-only), so a stopped run continues; a second run with the same inputs reads
nothing again and writes nothing. Each output folder's manifest.json records each input's version (extract date
and md5, ward parquet URL, official source dates) and sha256, and each output's sha256.

Usage:
    python3 scripts/build_wards_derived.py [all|fetch|official|neighbourhoods] [--extract FILE] [--refresh]
        [--local-only] [--max-minutes N] [--overture FILE]
    python3 scripts/build_wards_derived.py sidecars   # merge the official names into web/public/ward-index (offline)
Env: WARDS_DERIVED_DIR (default <repo>/data/wards_derived); GEODATA_SOURCES, a sources/india-geodata folder to
read ward parquets from before downloading them (a worktree has none of its own).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
from pipeline import Deadline, OutOfTime, cache_backup, cached, haversine_m, log, write_atomic  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('WARDS_DERIVED_DIR') or ROOT / 'data' / 'wards_derived')
CATALOG = ROOT / 'catalog.json'
WARD_PLACES_TS = ROOT / 'web' / 'functions' / 'lib' / 'ward-places.ts'
WARD_INDEX = ROOT / 'web' / 'public' / 'ward-index'
WARD_COLUMNS = json.loads((ROOT / 'shared' / 'ward_columns.json').read_text())
OFFICIAL_CONFIG = ROOT / 'scripts' / 'ward_official_names.json'
OFFICIAL_MANIFEST = ROOT / 'scripts' / 'ward_official_names.manifest.json'

KINDS = ('suburb', 'neighbourhood', 'quarter', 'locality', 'hamlet', 'village')
LANDUSE_KIND = 'locality (landuse)'
PLACE_FILTER_SQL = (f"tags['name'] IS NOT NULL AND (tags['place'] IN ({', '.join(repr(k) for k in KINDS)}) "
                    f"OR tags['landuse'] = 'locality')")
ALT_TAGS = ('name:en', 'name', 'alt_name', 'old_name', 'official_name', 'short_name', 'loc_name', 'alt_name:en')
GEOFABRIK_DIR = 'https://download.geofabrik.de/asia/india/'
BBOX_PAD = 0.01          # degrees around a city's ward maps
SPAN_MIN_SHARE = 0.05    # an area spans a ward when at least this share of it lies there
NEAR_KM = 1.5            # a sampled name agrees with Overture when a division of its key is this close
SAMPLE_N = 50
OSM_CREDIT = '© OpenStreetMap contributors'
OSM_LICENCE = 'ODbL-1.0'


# ── names ────────────────────────────────────────────────────────────────────

def _words(s: str) -> list[str]:
    return [w for w in re.split(r'[^a-z0-9]+', s.lower()) if w]


def name_key(s: str) -> str:
    """web/src/ward-names.ts nameKey: letters and digits only, ee as i, oo as u, doubled letters (not digits) once."""
    k = ''.join(_words(s)).replace('ee', 'i').replace('oo', 'u')
    return re.sub(r'([a-z])\1+', r'\1', k)          # digits stay: Sector 2 is not Sector 22


def is_latin(s: str) -> bool:
    return bool(re.search('[A-Za-z]', s or ''))


def junk(name: str) -> bool:
    import fetch_osm_areas
    return fetch_osm_areas.junk(name)


def feature_names(tags: dict) -> tuple[str, list[str], str]:
    """(name, alternative names, name in a local script): the English or Latin name first; alternatives are the
    other Latin names (any ;-list) whose key differs from the name's and from each other's."""
    raw = tags.get('name', '').strip()
    latin = [v.strip() for t in ALT_TAGS for v in (tags.get(t) or '').split(';') if is_latin(v) and v.strip()]
    name = latin[0] if latin else raw
    local = raw if raw and not is_latin(raw) else ''
    seen, alts = {name_key(name)}, []
    for v in latin[1:]:
        k = name_key(v)
        if k and k not in seen:
            seen.add(k)
            alts.append(v)
    return name, alts, local


# ── OpenStreetMap places ─────────────────────────────────────────────────────

def extract_record(pbf: Path) -> dict:
    """A local dated Geofabrik extract: its date (from the name), md5 and the URL it was published at."""
    from bake_transit import osm_date
    return {'url': GEOFABRIK_DIR + pbf.name, 'file': str(pbf), 'md5': pipeline.file_md5(pbf),
            'bytes': pbf.stat().st_size, 'as_of': osm_date(pbf.name)}


def extract_places(rec: dict, deadline: Deadline) -> Path:
    """Three cached passes over the extract (each written whole, so a killed run redoes only its pass): the named
    places, the ways their relations are made of, and the nodes of all those ways."""
    out, con = DATA / 'cache' / 'osm' / rec['as_of'], connect()
    read = f"ST_ReadOSM('{rec['file']}')"
    passes = {
        'tagged': f"""SELECT kind::VARCHAR AS kind, id, tags, refs, ref_types::VARCHAR[] AS ref_types, ref_roles, lat, lon
                      FROM {read} WHERE kind IN ('node', 'way', 'relation') AND {PLACE_FILTER_SQL}""",
        'member_ways': f"""SELECT id, refs FROM {read} WHERE kind = 'way' AND id IN (
                             SELECT ref FROM (SELECT UNNEST(refs) AS ref, UNNEST(ref_types) AS t
                                              FROM read_parquet('{out / 'tagged.parquet'}') WHERE kind = 'relation')
                             WHERE t = 'way')""",
        'way_nodes': f"""SELECT id, lon, lat FROM {read} WHERE kind = 'node' AND id IN (
                           SELECT UNNEST(refs) FROM read_parquet('{out / 'tagged.parquet'}') WHERE kind = 'way'
                           UNION ALL SELECT UNNEST(refs) FROM read_parquet('{out / 'member_ways.parquet'}'))""",
    }
    for name, sql in passes.items():
        deadline.check(f'extract pass {name}')
        dest = out / f'{name}.parquet'
        if not dest.exists():
            t0 = time.monotonic()
            cached(dest, lambda part, sql=sql: con.execute(f"COPY ({sql}) TO '{part}' (FORMAT parquet)"))
            log(f'  extract {name}: {pipeline.parquet_rows(dest):,} rows in {time.monotonic() - t0:,.0f} s')
    return out


def _tags(m) -> dict:
    """A DuckDB MAP as a dict (older DuckDB returns {'key': [...], 'value': [...]})."""
    if isinstance(m, dict) and set(m) == {'key', 'value'} and isinstance(m['key'], list):
        return dict(zip(m['key'], m['value']))
    return dict(m or {})


def city_elements(con, osm: Path, bbox: tuple[float, float, float, float]) -> list[dict]:
    """The extract's named places in a box, in the shape Overpass answers `out geom` with: nodes with lat/lon;
    ways with their geometry in node order; relations with their way members' geometry. A way or relation is in
    the box when any of its points is."""
    w, s, e, n = bbox
    t, mw, wn = (f"read_parquet('{osm / f}.parquet')" for f in ('tagged', 'member_ways', 'way_nodes'))
    inside = f'lon BETWEEN {w} AND {e} AND lat BETWEEN {s} AND {n}'
    con.execute(f"""CREATE OR REPLACE TEMP TABLE pts AS
        SELECT u.id, u.i, n.lon::DOUBLE AS lon, n.lat::DOUBLE AS lat FROM (
            SELECT id, UNNEST(refs) AS ref, UNNEST(generate_series(1, len(refs))) AS i FROM {t} WHERE kind = 'way'
            UNION ALL SELECT id, UNNEST(refs), UNNEST(generate_series(1, len(refs))) FROM {mw}) u
        JOIN {wn} n ON n.id = u.ref""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE way_geom AS
        SELECT id, list({{'lon': lon, 'lat': lat}} ORDER BY i) AS geom, bool_or({inside}) AS hit FROM pts GROUP BY id""")
    els = [{'type': 'node', 'id': i, 'lat': la, 'lon': lo, 'tags': _tags(tg)} for i, tg, la, lo in con.execute(
        f"SELECT id, tags, lat::DOUBLE, lon::DOUBLE FROM {t} WHERE kind = 'node' AND {inside} ORDER BY id").fetchall()]
    els += [{'type': 'way', 'id': i, 'tags': _tags(tg), 'geometry': g} for i, tg, g in con.execute(
        f"""SELECT t.id, t.tags, g.geom FROM {t} t JOIN way_geom g USING (id) WHERE t.kind = 'way' AND g.hit
            ORDER BY t.id""").fetchall()]
    rels = con.execute(f"""
        SELECT r.id, any_value(r.tags), list({{'type': 'way', 'role': r.role, 'geometry': g.geom}} ORDER BY r.i)
        FROM (SELECT id, tags, UNNEST(refs) AS ref, UNNEST(ref_types) AS rt, UNNEST(ref_roles) AS role,
                     UNNEST(generate_series(1, len(refs))) AS i FROM {t} WHERE kind = 'relation') r
        JOIN way_geom g ON g.id = r.ref AND r.rt = 'way'
        GROUP BY r.id HAVING bool_or(g.hit) ORDER BY r.id""").fetchall()
    els += [{'type': 'relation', 'id': i, 'tags': _tags(tg), 'members': m} for i, tg, m in rels]
    return els


def city_answer(dest: Path, rec: dict, bbox: tuple[float, float, float, float], cut) -> str:
    """One city's places cut from the extract (`cut()`), saved whole with the extract's record and the box;
    'cached' when the same extract (md5) and box were cut before."""
    if dest.exists():
        old = json.loads(dest.read_text())
        if old.get('extract', {}).get('md5') == rec['md5'] and old.get('bbox') == list(bbox):
            return 'cached'
    els = cut()
    write_atomic(dest, json.dumps({'extract': rec, 'bbox': list(bbox), 'elements': els}, ensure_ascii=False).encode())
    return f'{len(els)} elements'


def _ring(points: list[dict]):
    return [(p['lon'], p['lat']) for p in points]


def _area(el: dict):
    """A way's or multipolygon relation's polygon (shapely), or None when it does not close."""
    from shapely.geometry import Polygon
    from shapely.ops import linemerge, polygonize, unary_union
    if el['type'] == 'way':
        pts = _ring(el.get('geometry') or [])
        return Polygon(pts) if len(pts) >= 4 and pts[0] == pts[-1] else None
    lines = {'outer': [], 'inner': []}
    for m in el.get('members') or []:
        if m.get('type') == 'way' and m.get('geometry') and m.get('role', 'outer') in ('outer', 'inner', ''):
            lines['inner' if m.get('role') == 'inner' else 'outer'].append(_ring(m['geometry']))
    outer = list(polygonize(linemerge(lines['outer']))) if lines['outer'] else []
    if not outer:
        return None
    shape = unary_union(outer)
    if lines['inner']:
        shape = shape.difference(unary_union(list(polygonize(linemerge(lines['inner'])))))
    return shape if not shape.is_empty else None


def features(answer: dict) -> list[dict]:
    """The named places in a city's elements (city_elements; Overpass's `out geom` shape): {osm_type, osm_id, name,
    alt_names, name_local, kind, wikidata, lon, lat, wkt}. A node is its point; an area is a point inside it plus
    its polygon (wkt, made valid where drawn crossing itself); an area that does not close keeps the middle of its
    bounds and no polygon."""
    out = []
    for el in answer.get('elements', []):
        tags = el.get('tags') or {}
        kind = tags.get('place') if tags.get('place') in KINDS else (
            LANDUSE_KIND if tags.get('landuse') == 'locality' else None)
        name, alts, local = feature_names(tags)
        if not kind or not name or junk(name):
            continue
        wkt = None
        if el['type'] == 'node':
            lon, lat = el['lon'], el['lat']
        else:
            shape = _area(el)
            if shape is not None and not shape.is_valid:
                from shapely import make_valid
                shape = make_valid(shape)
                shape = shape if shape.geom_type in ('Polygon', 'MultiPolygon') else None
            if shape is not None and shape.area > 0:
                p = shape.representative_point()
                lon, lat, wkt = p.x, p.y, shape.wkt
            else:
                bd = el.get('bounds') or {}
                if not bd:
                    pts = [pt for pt in el.get('geometry') or []]
                    if not pts:
                        continue
                    bd = {'minlon': min(p['lon'] for p in pts), 'maxlon': max(p['lon'] for p in pts),
                          'minlat': min(p['lat'] for p in pts), 'maxlat': max(p['lat'] for p in pts)}
                lon, lat = (bd['minlon'] + bd['maxlon']) / 2, (bd['minlat'] + bd['maxlat']) / 2
        out.append({'osm_type': el['type'], 'osm_id': el['id'], 'name': name, 'alt_names': alts, 'name_local': local,
                    'kind': kind, 'wikidata': tags.get('wikidata', ''), 'lon': round(lon, 6), 'lat': round(lat, 6),
                    'wkt': wkt})
    return out


# ── ward maps ────────────────────────────────────────────────────────────────

def city_layers(ts: str) -> dict[str, list[str]]:
    """{city: [ward layer ids, the current map first]} from web/functions/lib/ward-places.ts."""
    out: dict[str, list[str]] = {}
    for lid, city in re.findall(r"^\s+(wards_\w+): \{ city: '([^']+)'", ts, re.M):
        out.setdefault(city, []).append(lid)
    return out


def connect():
    return pipeline.make_con()


def _clean(v) -> str:
    import build_ward_index
    return build_ward_index.clean(v)


def ward_polygons(con, layer_id: str, pq: Path, number_col: str | None = None) -> list[dict]:
    """[{no, group, wkt}] per ward of a map, its features dissolved per ward, numbered as the ward-index sidecar
    numbers them (shared/ward_columns.json: plain columns, a number parsed out of a name, or a group)."""
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{pq}'").fetchall()]
    geom = next(c for c, t, *_ in con.execute(f"DESCRIBE SELECT * FROM '{pq}'").fetchall() if str(t).startswith('GEOMETRY'))
    present = {c.lower(): c for c in cols}
    parse = WARD_COLUMNS['parse'].get(layer_id)
    group = WARD_COLUMNS['groups'].get(layer_id)
    if number_col is None and not parse:
        import build_ward_index
        number_col = build_ward_index.resolve_columns(layer_id, cols)[0]
    src = present.get((parse[0] if parse else number_col).lower())
    gcol = present.get(group[0].lower()) if group else None
    rows = con.execute(f'''SELECT "{src}", {f'"{gcol}"' if gcol else "''"}, TRY(ST_AsText(ST_MakeValid("{geom}"))),
                                  ST_AsText("{geom}") FROM '{pq}' WHERE "{geom}" IS NOT NULL''').fetchall()
    from shapely import make_valid
    from shapely import wkt as W
    from shapely.ops import unary_union
    by: dict[tuple[str, str], list[str]] = {}
    for v, g, wkt, raw in rows:
        no = _clean(v)
        if parse:
            m = re.match(parse[2], no, re.I)
            no = m.group(1) if m else ''
        if wkt is None:          # a ring drawn without its closing point (Bhopal ward 04): closed here, for placing only
            wkt = make_valid(W.loads(close_rings(raw))).wkt
            log(f'  {layer_id}: ward {no} has a ring left open; closed for placing names (the layer is unchanged)')
        if no:
            by.setdefault((_clean(g), no), []).append(wkt)
    return [{'group': g, 'no': no, 'key': ward_key(g, no), 'wkt': unary_union([W.loads(x) for x in wkts]).wkt}
            for (g, no), wkts in sorted(by.items())]


def close_rings(wkt: str) -> str:
    """The WKT with every ring ending on its first point."""
    def close(m):
        pts = [p.strip() for p in m.group(1).split(',')]
        return '(' + ', '.join(pts + ([pts[0]] if pts[0] != pts[-1] else [])) + ')'
    return re.sub(r'\(([^()]+)\)', close, wkt)


def ward_key(group: str, no: str) -> str:
    """A ward's identity on its map: the number, or group/number where numbers restart per group (Greater
    Bengaluru's corporations)."""
    return f'{group}/{no}' if group else no


def load_table(con, name: str, columns: str, rows: list[tuple], select: str) -> None:
    """A temp table `name` made by `select` over `rows` (plain values: DuckDB binds no geometry parameters)."""
    con.execute(f'CREATE OR REPLACE TEMP TABLE {name}_raw ({columns})')
    if rows:
        con.executemany(f'INSERT INTO {name}_raw VALUES ({", ".join("?" * len(rows[0]))})', rows)
    con.execute(f'CREATE OR REPLACE TEMP TABLE {name} AS SELECT {select} FROM {name}_raw')


def assign(con, feats: list[dict], wards: list[dict], names: dict[str, str]) -> list[dict]:
    """Each feature in the ward whose polygon contains its point (DuckDB spatial); features in no ward are left
    out; a point on two overlapping wards takes the smaller. Areas list every ward holding at least
    SPAN_MIN_SHARE of them; spans_wards is True when that is more than one."""
    load_table(con, 'w', 'wi INTEGER, t VARCHAR', [(i, x['wkt']) for i, x in enumerate(wards)],
               'wi, ST_GeomFromText(t) AS g')
    load_table(con, 'f', 'fi INTEGER, x DOUBLE, y DOUBLE, t VARCHAR',
               [(i, x['lon'], x['lat'], x['wkt']) for i, x in enumerate(feats)],
               'fi, ST_Point(x, y) AS p, CASE WHEN t IS NULL THEN NULL ELSE ST_GeomFromText(t) END AS a')
    hit = dict(con.execute('''SELECT fi, arg_min(wi, ST_Area(g)) FROM f JOIN w ON ST_Contains(g, p) GROUP BY fi''').fetchall())
    shares: dict[int, list[tuple[int, float]]] = {}
    for fi, wi, share in con.execute('''SELECT fi, wi, ST_Area(ST_Intersection(a, g)) / ST_Area(a) FROM f JOIN w
                                        ON a IS NOT NULL AND ST_Intersects(a, g)''').fetchall():
        if share >= SPAN_MIN_SHARE:
            shares.setdefault(fi, []).append((wi, share))
    out = []
    for fi, x in enumerate(feats):
        if fi not in hit:
            continue
        ward = wards[hit[fi]]
        spanned = sorted({wards[wi]['key'] for wi, _ in shares.get(fi, [])} | ({ward['key']} if fi in shares else set()),
                         key=_no_key)
        r = {k: v for k, v in x.items() if k != 'wkt'}
        out.append({**r, 'is_area': x['wkt'] is not None, 'ward_group': ward['group'], 'ward_no': ward['no'],
                    'ward_key': ward['key'], 'ward_name': names.get(ward['key'], ''), 'spans_wards': len(spanned) > 1,
                    'wards_spanned': spanned if len(spanned) > 1 else []})
    return out


def _no_key(no: str):
    m = re.match(r'\d+', no)
    return (0, int(m.group()), no) if m else (1, 0, no)


# ── checks for B ─────────────────────────────────────────────────────────────

def recheck_containment(rows: list[dict], wards: list[dict]) -> list[dict]:
    """Every row's point re-tested against its assigned ward with shapely (independent of DuckDB)."""
    from shapely import wkt as W
    from shapely.geometry import Point
    from shapely.prepared import prep
    poly = {x['key']: prep(W.loads(x['wkt'])) for x in wards}
    bad = []
    for r in rows:
        p = poly.get(_wk(r))
        if p is None or not p.intersects(Point(r['lon'], r['lat'])):
            bad.append({'osm_type': r['osm_type'], 'osm_id': r['osm_id'], 'name': r['name'], 'ward_no': r['ward_no'],
                        'problem': 'point not in assigned ward'})
    return bad


def duplicate_names(rows: list[dict], current: dict[str, str] | None = None) -> list[dict]:
    """Names (by key) that sit in more than one ward of a city's current map: a search for them is ambiguous.
    `current` maps a city to its current map; rows on its other maps are left out of this check."""
    by: dict[tuple[str, str], dict] = {}
    for r in rows:
        if current and current.get(r['city']) != r['ward_layer']:
            continue
        k = name_key(r['name'])
        if not k:
            continue
        d = by.setdefault((r['city'], k), {'city': r['city'], 'key': k, 'names': set(), 'wards': set(), 'osm': set()})
        d['names'].add(r['name'])
        d['wards'].add(_wk(r))
        d['osm'].add(f"{r['osm_type']}/{r['osm_id']}")
    return [{**d, 'names': sorted(d['names']), 'wards': sorted(d['wards'], key=_no_key), 'osm': sorted(d['osm'])}
            for d in by.values() if len(d['wards']) > 1]


def ward_name_collisions(rows: list[dict], ward_names: dict) -> list[dict]:
    """Neighbourhood names whose key is a ward name's key on the same map: same_ward says whether the
    neighbourhood sits in that ward (a consistent answer) or another (search would name two wards)."""
    named: dict[tuple[str, str], set[str]] = {}
    for li, no, nm in ward_names['wards']:
        named.setdefault((ward_names['layers'][li][0], name_key(nm)), set()).add(str(no))
    out = []
    for r in rows:
        nos = named.get((r['ward_layer'], name_key(r['name'])))
        if nos:
            out.append({'city': r['city'], 'ward_layer': r['ward_layer'], 'name': r['name'], 'osm_id': r['osm_id'],
                        'osm_type': r['osm_type'], 'in_ward': _wk(r), 'ward_named': ';'.join(sorted(nos, key=_no_key)),
                        'same_ward': _wk(r) in nos})
    return out


def _wk(r: dict) -> str:
    return r.get('ward_key') or r['ward_no']


def review_sample(rows: list[dict], n: int = SAMPLE_N) -> list[dict]:
    """A fixed sample (the same rows give the same sample), taken round-robin across cities."""
    def h(r):
        return hashlib.sha1(f"{r['osm_type']}/{r['osm_id']}".encode()).hexdigest()
    by: dict[str, list[dict]] = {}
    for r in sorted(rows, key=h):
        by.setdefault(r['city'], []).append(r)
    out, i = [], 0
    while len(out) < n and any(i < len(v) for v in by.values()):
        for c in sorted(by):
            if i < len(by[c]) and len(out) < n:
                out.append(by[c][i])
        i += 1
    return out


def review_against_overture(sample: list[dict], overture: list[dict]) -> list[dict]:
    """Each sampled name against Overture divisions (a second source, built mostly from OSM but checked by
    Overture) and the feature's own wikidata tag."""
    ov: dict[str, list[dict]] = {}
    for o in overture:
        ov.setdefault(name_key(o['name'] or ''), []).append(o)
    out = []
    for r in sample:
        near = sorted((haversine_m(r['lon'], r['lat'], o['lon'], o['lat']), o['id']) for o in ov.get(name_key(r['name']), []))
        ok = near and near[0][0] <= NEAR_KM * 1000
        out.append({'city': r['city'], 'name': r['name'], 'osm_type': r['osm_type'], 'osm_id': r['osm_id'],
                    'ward_layer': r['ward_layer'], 'ward_no': r['ward_no'], 'wikidata': r.get('wikidata', ''),
                    'overture': f'same name within {NEAR_KM} km' if ok else 'no division of this name nearby',
                    'overture_id': near[0][1] if ok else '', 'overture_m': round(near[0][0]) if near else ''})
    return out


# ── Dataset A: official names ────────────────────────────────────────────────

def _norm(s: str) -> str:
    return re.sub(r'\s+', ' ', (s or '').strip())


def local_key(s: str) -> str:
    """A name in a local script compared as written, without zero-width joiners, spaces or punctuation (a
    vowel sign that differs still differs: नेहरुनगर is not नेहरूनगर)."""
    import unicodedata
    s = unicodedata.normalize('NFC', s or '').replace('‍', '').replace('‌', '')
    return ''.join(ch for ch in s if not (ch.isspace() or unicodedata.category(ch).startswith('P')))


def check_official(layer_id: str, map_nos: list[str], pass1: list[dict], pass2: list[dict],
                   official_count: int | None) -> tuple[list[dict], list[dict]]:
    """(accepted names, issues). A name is accepted only when it is one name for a ward on the map and the second
    pass reads the same: each field both passes give is compared (English by name key, a local script exactly, as
    it has no key), and at least one must be. An English name the second pass does not give is accepted but
    flagged (name_checked False, and an issue). A map ward drawn in parts (58_1, 58_2) takes its ward's name,
    flagged. Nothing is resolved: every disagreement is an issue."""
    issues = []

    def issue(no, kind, detail=''):
        issues.append({'layer_id': layer_id, 'ward_no': no, 'kind': kind, 'detail': detail})

    def by_no(rows):
        by: dict[str, list[tuple[str, str]]] = {}
        for r in rows:
            pair = (_norm(r.get('name')), _norm(r.get('name_local')))
            if any(pair) and pair not in by.get(_norm(r['ward_no']), []):
                by.setdefault(_norm(r['ward_no']), []).append(pair)
        return by
    p1, p2 = by_no(pass1), by_no(pass2)
    first = {_norm(r['ward_no']): r for r in pass1}
    parts: dict[str, list[str]] = {}
    for n in map_nos:
        parts.setdefault(re.sub(r'_\d+$', '', n), []).append(n)
    if official_count is not None and official_count != len(parts):
        issue('', 'count differs from map', f'official {official_count}, map {len(parts)}')
    if len(p1) != (official_count if official_count is not None else len(parts)):
        issue('', 'count differs from official count', f'pass 1 names {len(p1)} wards, official {official_count}')
    accepted = []
    for no in sorted(set(p1) | set(parts), key=_no_key):
        if no not in parts:
            issue(no, 'not a ward on the map', '; '.join(' / '.join(filter(None, p)) for p in p1[no]))
            continue
        if no not in p1:
            issue(no, 'no official name')
            continue
        if len(p1[no]) > 1:
            issue(no, 'more than one name', '; '.join(' / '.join(filter(None, p)) for p in p1[no]))
            continue
        (en, local), = p1[no]
        other = p2.get(no, [])
        en2, local2 = other[0] if len(other) == 1 else ('', '')
        compared = [(en and en2, name_key(en) == name_key(en2)), (local and local2, local_key(local) == local_key(local2))]
        if len(other) != 1 or not any(c for c, _ in compared) or not all(ok for c, ok in compared if c):
            issue(no, 'passes disagree', f'pass 1 {p1[no]!r}; pass 2 {other!r}')
            continue
        if (en2 and en != en2) or (local2 and local != local2):
            issue(no, 'passes differ in spacing or punctuation only', f'pass 1 {p1[no]!r}; pass 2 {other!r}')
        checked = not en or bool(en2)
        if not checked:
            issue(no, 'name read in one pass only', en)
        if parts[no] != [no]:
            issue(no, 'map draws this ward in parts', ', '.join(parts[no]))
        for n in parts[no]:
            accepted.append({'ward_no': n, 'name': en, 'name_local': local, 'source_id': first[no].get('source_id', ''),
                             'name_checked': checked, 'part_of': no if n != no else ''})
    return accepted, issues


def name_plausible(name: str, near_keys: set[str]) -> bool:
    """A ward name sits plausibly when it, or one of its parts (names joined by - , / & and), is the key of an
    OSM place in or near the ward."""
    parts = [name] + re.split(r'\s*(?:[-,/&]|\band\b)\s*', name)
    return any(name_key(p) in near_keys for p in parts if name_key(p))


def read_csv(path: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding='utf-8-sig')))) if path.exists() else []


# ── outputs and the manifest ─────────────────────────────────────────────────

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def input_entry(kind: str, path: Path, version: str | None = None, **extra) -> dict:
    return {'kind': kind, **extra, 'file': path.name, 'version': version, 'sha256': sha256(path)}


def write_rows_json(path: Path, data) -> bool:
    """Deterministic JSON (sorted keys), written only when its bytes change."""
    return pipeline.write_if_changed(path, json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + '\n')


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> bool:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, extrasaction='ignore', lineterminator='\n')
    w.writeheader()
    for r in rows:
        w.writerow({k: (';'.join(map(str, v)) if isinstance(v, list) else v) for k, v in r.items()})
    return pipeline.write_if_changed(path, buf.getvalue())


def search_file(rows: list[dict], current: dict[str, str]) -> dict:
    """The compact file the home search would load: names on each city's current map with a search key,
    once per name and ward: [name, layer index, ward (number, or group/number), spans wards 0|1, alternative names]."""
    layers: list[str] = []
    seen, names = set(), []
    for r in sorted(rows, key=lambda r: (r['city'], name_key(r['name']), _no_key(_wk(r)), r['osm_id'])):
        if current.get(r['city']) != r['ward_layer'] or not name_key(r['name']):
            continue
        key = (r['ward_layer'], name_key(r['name']), _wk(r))
        if key in seen:
            continue
        seen.add(key)
        if r['ward_layer'] not in layers:
            layers.append(r['ward_layer'])
        names.append([r['name'], layers.index(r['ward_layer']), _wk(r), int(bool(r['spans_wards'])),
                      list(r.get('alt_names') or [])])
    return {'licence': OSM_LICENCE, 'credit': f'Neighbourhood names {OSM_CREDIT} (ODbL)', 'layers': layers,
            'names': names}


# ── the build ────────────────────────────────────────────────────────────────

def _catalog() -> dict:
    return {l['id']: l for l in json.loads(CATALOG.read_text())['layers']}


def ward_parquet(layer: dict, cat: dict) -> Path:
    """The map's parquet: a local copy (pipeline.find_parquet, or GEODATA_SOURCES), else the catalog's file,
    downloaded once. A local copy is found by its unversioned file name, so it is used only when no other catalog
    layer shares that name (wards_hyderabad and wards_hyderabad_osm both unversion to wards_hyderabad.parquet)."""
    from tile_keys import unversioned_name
    url = layer['parquet']['url']
    name = unversioned_name(url)
    shared = sum(1 for l in cat.values() if (l.get('parquet') or {}).get('url')
                 and unversioned_name(l['parquet']['url']) == name) > 1
    if not shared:
        local = pipeline.find_parquet(layer)
        if local:
            return local
        for d in filter(None, [os.environ.get('GEODATA_SOURCES')]):      # another checkout's sources/india-geodata
            if (Path(d) / name).exists():
                return Path(d) / name
    dest = DATA / 'cache' / 'parquet' / url.rsplit('/', 1)[1]
    if not dest.exists():
        pipeline.download(url, dest)
    return dest


def sidecar_names(layer_id: str) -> dict[str, str]:
    f = WARD_INDEX / f'{layer_id}.json'
    if not f.exists():
        return {}
    return {ward_key(r.get('group') or '', r['no']): r.get('name') or '' for r in json.loads(f.read_text())['rows']}


def city_bbox(con, pqs: list[Path]) -> tuple[float, float, float, float]:
    import fetch_osm_areas
    boxes = [fetch_osm_areas.bbox_of(con, p) for p in pqs]
    return (round(min(b[0] for b in boxes) - BBOX_PAD, 4), round(min(b[1] for b in boxes) - BBOX_PAD, 4),
            round(max(b[2] for b in boxes) + BBOX_PAD, 4), round(max(b[3] for b in boxes) + BBOX_PAD, 4))


def _slug(city: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', city.lower()).strip('_')


def step_fetch(args, cities: dict[str, list[str]], cat: dict, con, deadline: Deadline) -> None:
    if not args.overture:
        log(f'  Overture divisions {args.overture_release}: {fetch_overture(args.overture_release).name}')
    rec = extract_source(args)
    log(f'  extract {rec["url"]} (as of {rec["as_of"]}, md5 {rec["md5"]})')
    osm = extract_places(rec, deadline)
    for n, (city, lids) in enumerate(cities.items(), 1):
        deadline.check(f'cutting {city}')
        bbox = city_bbox(con, [ward_parquet(cat[l], cat) for l in lids])
        log(f'  [{n}/{len(cities)}] {city}: {city_answer(city_cache(city), rec, bbox, lambda: city_elements(con, osm, bbox))}')


def city_cache(city: str) -> Path:
    return DATA / 'cache' / 'cities' / f'{_slug(city)}.json'


def extract_source(args) -> dict:
    """The extract this build reads, recorded once in cache/extract.json: a local file (--extract), else the
    current India extract pulled from Geofabrik and md5-checked (bake_osm_underground.pull); --refresh asks again."""
    path = DATA / 'cache' / 'extract.json'
    old = json.loads(path.read_text()) if path.exists() else None
    if old and not args.refresh and (not args.extract or old['file'] == str(Path(args.extract))):
        return old
    if args.extract:
        rec = extract_record(Path(args.extract))
    else:
        from bake_osm_underground import pull
        from bake_transit import dated_extract_url, get_text, head_location
        from populate_source_check import GEOFABRIK_INDIA
        rec = pull(DATA / 'extract', lambda: dated_extract_url(GEOFABRIK_INDIA, head_location),
                   lambda url, dest: pipeline.download(url, dest, timeout=600), get_text, refresh=args.refresh)
    write_atomic(path, (json.dumps(rec, indent=1) + '\n').encode())
    return rec


OVERTURE_SQL = """INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';
COPY (SELECT id, names.primary AS name, ST_X(geometry) AS lon, ST_Y(geometry) AS lat
      FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=divisions/type=division/*', hive_partitioning=1)
      WHERE country = 'IN' AND subtype IN ('neighborhood', 'microhood', 'locality', 'macrohood')
        AND bbox.xmin BETWEEN 68 AND 98 AND bbox.ymin BETWEEN 6 AND 38) TO '{out}' (FORMAT parquet)"""


def fetch_overture(release: str) -> Path:
    """India's Overture divisions (neighbourhoods and localities) of one release, read once into the cache: the
    second source for the sample review."""
    dest = DATA / 'cache' / f'overture_divisions_{release}.parquet'
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with pipeline.atomic_output(dest) as part:
            connect().execute(OVERTURE_SQL.format(release=release, out=part))
    return dest


def load_overture(path: Path | None) -> tuple[list[dict], str | None]:
    if not path or not path.exists():
        return [], None
    import duckdb
    rows = duckdb.connect().execute(f"SELECT id, name, lon, lat FROM '{path}' WHERE name IS NOT NULL").fetchall()
    return [{'id': i, 'name': nm, 'lon': x, 'lat': y} for i, nm, x, y in rows], sha256(path)


def step_neighbourhoods(args, cities: dict[str, list[str]], cat: dict, con) -> dict:
    out, inputs = DATA / 'neighbourhoods', []
    rows, bad, outside = [], [], {}
    for city, lids in cities.items():
        cache = city_cache(city)
        if not cache.exists():
            log(f'  {city}: not cut from the extract yet, run the fetch step')
            continue
        answer = json.loads(cache.read_text())
        ex = answer['extract']
        inputs.append({'kind': 'osm_extract', 'url': ex['url'], 'version': ex['as_of'], 'md5': ex['md5']})
        inputs.append(input_entry('osm_city_cut', cache, ex['as_of'], city=city))
        feats = features(answer)
        placed = set()
        for lid in lids:
            pq = ward_parquet(cat[lid], cat)
            inputs.append(input_entry('ward_parquet', pq, cat[lid]['parquet']['url'], layer=lid))
            wards = ward_polygons(con, lid, pq)
            got = assign(con, feats, wards, sidecar_names(lid))
            for r in got:
                r.update(city=city, ward_layer=lid, current_map=lid == lids[0])
                placed.add((r['osm_type'], r['osm_id']))
            bad += [dict(b, city=city, ward_layer=lid) for b in recheck_containment(got, wards)]
            rows += got
        outside[city] = sum(1 for f in feats if (f['osm_type'], f['osm_id']) not in placed)
        log(f'  {city}: {len(feats)} named places, {len(feats) - outside[city]} inside a ward, '
            f'{outside[city]} outside every map')
    rows.sort(key=lambda r: (r['city'], r['ward_layer'], _no_key(r['ward_no']), r['name'], r['osm_type'], r['osm_id']))
    current = {c: l[0] for c, l in cities.items()}
    fields = ['city', 'ward_layer', 'current_map', 'ward_group', 'ward_no', 'ward_name', 'name', 'alt_names',
              'name_local', 'kind', 'osm_type', 'osm_id', 'wikidata', 'lon', 'lat', 'is_area', 'spans_wards',
              'wards_spanned']
    write_csv(out / 'neighbourhoods.csv', rows, fields)
    write_rows_json(out / 'neighbourhood-search.json', search_file(rows, current))
    ward_names = ward_names_index(cities)
    dups = duplicate_names(rows, current)
    coll = ward_name_collisions(rows, ward_names)
    ov_path = Path(args.overture) if args.overture else DATA / 'cache' / f'overture_divisions_{args.overture_release}.parquet'
    overture, ov_hash = load_overture(ov_path)
    if ov_hash:
        inputs.append({'kind': 'overture_divisions', 'file': ov_path.name, 'version': args.overture_release, 'sha256': ov_hash})
    sample = review_against_overture(review_sample([r for r in rows if r['current_map']]), overture) if overture else []
    write_csv(out / 'checks' / 'containment_failures.csv', bad,
              ['city', 'ward_layer', 'osm_type', 'osm_id', 'name', 'ward_no', 'problem'])
    write_csv(out / 'checks' / 'ambiguous_names.csv', dups, ['city', 'key', 'names', 'wards', 'osm'])
    write_csv(out / 'checks' / 'ward_name_collisions.csv', coll,
              ['city', 'ward_layer', 'name', 'osm_type', 'osm_id', 'in_ward', 'ward_named', 'same_ward'])
    write_csv(out / 'checks' / 'sample_review.csv', sample, ['city', 'name', 'osm_type', 'osm_id', 'ward_layer',
                                                             'ward_no', 'wikidata', 'overture', 'overture_id', 'overture_m'])
    per_city = {}
    for c in cities:
        cur = [r for r in rows if r['city'] == c and r['current_map']]
        per_city[c] = {'current_map': current[c], 'names_in_wards': len(cur),
                       'distinct_keys': len({name_key(r['name']) for r in cur if name_key(r['name'])}),
                       'areas_spanning_wards': sum(r['spans_wards'] for r in cur),
                       'outside_every_map': outside.get(c), 'ambiguous_keys': sum(1 for d in dups if d['city'] == c),
                       'ward_name_collisions': sum(1 for x in coll if x['city'] == c and x['ward_layer'] == current[c]),
                       'collisions_other_ward': sum(1 for x in coll if x['city'] == c and x['ward_layer'] == current[c]
                                                    and not x['same_ward'])}
    summary = {'licence': OSM_LICENCE, 'credit': OSM_CREDIT, 'rows': len(rows), 'containment_failures': len(bad),
               'ambiguous_keys': len(dups), 'ward_name_collisions': len(coll),
               'sample_reviewed': len(sample),
               'sample_agree_overture': sum(1 for s in sample if s['overture'].startswith('same')),
               'sample_with_wikidata': sum(1 for s in sample if s['wikidata']), 'cities': per_city}
    write_rows_json(out / 'summary.json', summary)
    write_manifest(out, inputs)
    log(f'  neighbourhoods: {len(rows)} rows, {len(bad)} containment failures, {len(dups)} ambiguous, '
        f'{len(coll)} ward-name collisions, sample {summary["sample_agree_overture"]}/{len(sample)} agree with Overture')
    return summary


def ward_names_index(cities: dict[str, list[str]]) -> dict:
    """Every ward name the search could answer, in web/src/ward-names.ts's shape: each map's own names (its
    ward-index sidecar) plus the official names Dataset A accepted (official_names/official_ward_names.csv)."""
    official: dict[str, dict[str, str]] = {}
    for r in read_csv(DATA / 'official_names' / 'official_ward_names.csv'):
        if r.get('name'):
            official.setdefault(r['layer_id'], {})[r['ward_no']] = r['name']
    layers, wards = [], []
    for city, lids in cities.items():
        for lid in lids:
            layers.append([lid, city, 0, ''])
            names = {**sidecar_names(lid), **official.get(lid, {})}
            wards += [[len(layers) - 1, no, nm] for no, nm in names.items() if nm]
    return {'layers': layers, 'wards': wards}


def osm_keys_near(con, wards: list[dict], feats: list[dict], metres: float = 500) -> dict[str, set[str]]:
    """{ward no: keys of OSM places inside the ward or within `metres` of it} (for the plausibility check only)."""
    load_table(con, 'w', 'no VARCHAR, t VARCHAR', [(x['no'], x['wkt']) for x in wards], 'no, ST_GeomFromText(t) AS g')
    load_table(con, 'p', 'k VARCHAR, x DOUBLE, y DOUBLE',
               [(name_key(n), f['lon'], f['lat']) for f in feats for n in [f['name'], *f['alt_names']] if name_key(n)],
               'k, ST_Point(x, y) AS g')
    deg = metres / 111_000
    out: dict[str, set[str]] = {}
    for no, k in con.execute(f'SELECT w.no, p.k FROM w JOIN p ON ST_DWithin(w.g, p.g, {deg})').fetchall():
        out.setdefault(no, set()).add(k)
    return out


def step_official(cities: dict[str, list[str]], cat: dict, con) -> dict:
    root, inputs = DATA / 'official', []
    city_of = {lid: c for c, lids in cities.items() for lid in lids}
    accepted_all, issues_all, report = [], [], {}
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith('_')) if root.exists() else []:
        lid = d.name
        findings = json.loads((d / 'findings.json').read_text()) if (d / 'findings.json').exists() else {}
        sources = json.loads((d / 'sources.json').read_text()) if (d / 'sources.json').exists() else []
        for s in sources:
            raw = d / (s.get('file') or '')
            ok = raw.is_file() and sha256(raw) == s.get('sha256')
            inputs.append({'kind': 'official_source', 'layer': lid, 'url': s.get('url'), 'version': s.get('published'),
                           'retrieved_at': s.get('retrieved_at'), 'licence': s.get('licence'), 'sha256': s.get('sha256'),
                           'file_matches_hash': ok})
            if not ok:
                issues_all.append({'layer_id': lid, 'ward_no': '', 'kind': 'source file missing or changed',
                                   'detail': s.get('file') or s.get('url')})
        status = findings.get('status', 'missing findings')
        if lid not in cat:
            continue
        wards = ward_polygons(con, lid, ward_parquet(cat[lid], cat))
        map_nos = [x['no'] for x in wards]
        p1, p2 = read_csv(d / 'pass1.csv'), read_csv(d / 'pass2.csv')
        issues_all += [{'layer_id': lid, 'ward_no': i.get('ward_no', ''), 'kind': f"agent: {i.get('kind', '')}",
                        'detail': i.get('detail', '')} for i in findings.get('issues', [])]
        if status not in ('matched', 'partial') or not p1:
            report[lid] = {'status': status, 'accepted': 0, 'map_wards': len(map_nos),
                           'official_count': findings.get('official_ward_count'),
                           'delimitation': findings.get('official_delimitation_year')}
            continue
        accepted, issues = check_official(lid, map_nos, p1, p2, findings.get('official_ward_count'))
        cache = city_cache(city_of.get(lid, ''))
        near = osm_keys_near(con, wards, features(json.loads(cache.read_text()))) if cache.exists() else {}
        for a in accepted:
            a.update(layer_id=lid, city=city_of.get(lid, ''),
                     osm_plausible=name_plausible(a['name'] or a['name_local'], near.get(a['ward_no'], set())))
        accepted_all += accepted
        issues_all += issues
        src = {s['id']: s for s in sources}
        report[lid] = {'status': status, 'accepted': len(accepted), 'map_wards': len(map_nos),
                       'official_count': findings.get('official_ward_count'),
                       'delimitation': findings.get('official_delimitation_year'),
                       'osm_plausible': sum(a['osm_plausible'] for a in accepted),
                       'issues': len(issues), 'sources': sorted({src.get(i, {}).get('url', '') for a in accepted
                                                                 for i in a['source_id'].split(';')})}
    out = DATA / 'official_names'
    write_csv(out / 'official_ward_names.csv', accepted_all, ['layer_id', 'city', 'ward_no', 'name', 'name_local',
                                                              'source_id', 'name_checked', 'part_of', 'osm_plausible'])
    write_csv(out / 'issues.csv', issues_all, ['layer_id', 'ward_no', 'kind', 'detail'])
    write_rows_json(out / 'summary.json', {'licence': 'CC-BY-4.0 (government sources, credited per layer)',
                                           'layers': report, 'accepted': len(accepted_all), 'issues': len(issues_all)})
    write_manifest(out, inputs)
    log(f'  official: {len(accepted_all)} names accepted, {len(issues_all)} issues, {len(report)} layers')
    return report


# ── official names and localities into the ward-index sidecars ───────────────
# scripts/ward_official_names.json names, per ward map, the checked names file it reads, the credit shown under its
# ward list and its sources. Matched by ward number; a map that carries its own names is never touched. The
# sidecars are view-only: the layer and its downloads keep what the map's source published.

_AND = re.compile(r'\s+and\s+', re.I)
_PART_OF = re.compile(r'part of\s+(.+)', re.I)


def _split_outside_brackets(text: str, sep: str) -> list[str]:
    parts, cur, depth, i = [], '', 0, 0
    while i < len(text):
        ch = text[i]
        depth += (ch == '(') - (ch == ')')
        if depth == 0:
            if ch == sep:
                parts, cur, i = parts + [cur], '', i + 1
                continue
            m = _AND.match(text, i)
            if m:
                parts, cur, i = parts + [cur], '', m.end()
                continue
        cur, i = cur + ch, i + 1
    return parts + [cur]


def split_localities(text: str, bare_number: str = '') -> list[str]:
    """An official "areas included" text as a list: split on semicolons (or, without any, commas) and on "and",
    never inside brackets; "Part of X" reads "X (part)"; a bare number takes `bare_number` (Chandigarh's sectors);
    a name the source repeats is listed once."""
    out, seen = [], set()
    for t in _split_outside_brackets(text or '', ';' if ';' in (text or '') else ','):
        t = re.sub(r'\s+', ' ', t).strip().rstrip('.').strip()
        if t.startswith('(') and t.endswith(')') and t.count('(') == 1:
            t = t[1:-1].strip()
        m = _PART_OF.fullmatch(t)
        if m:
            t = f'{m.group(1)} (part)'
        if bare_number and t[:1].isdigit():
            t = bare_number + t
        if t and name_key(t) not in seen:
            seen.add(name_key(t))
            out.append(t)
    return out


def official_rows(path: Path, layer_id: str) -> dict[str, dict]:
    """A names file's rows for one map, by ward number: name, name in the local script, locality text."""
    return {r['ward_no'].strip(): {'name': (r.get('name') or '').strip(), 'name_local': (r.get('name_local') or '').strip(),
                                   'localities': (r.get('localities') or '').strip()}
            for r in read_csv(path) if r.get('layer_id') == layer_id and (r.get('ward_no') or '').strip()}


def merge_official(side: dict, names: dict[str, dict], cfg: dict) -> dict:
    """The sidecar with the official names (and the local-script name and localities) on the wards of the same
    number, and their credit. A name that is only the ward's code again ("Ward A") is left out. Rebuilt from the
    names on every run, so a second run with the same names changes nothing."""
    ours = 'namesSource' in side
    if side.get('nameLabel') is not None and not ours:
        return side
    rows = []
    for r in side['rows']:
        r = {k: v for k, v in r.items() if k not in ('nameLocal', 'localities')}
        if ours:
            r['name'] = ''
        o = names.get(str(r['no']))
        if o:
            name = re.sub(r'[\s,.;]+$', '', o['name'])
            if name and name_key(name) != name_key(f"Ward {r['no']}"):
                r['name'] = name
            if o['name_local']:
                r['nameLocal'] = o['name_local']
            places = split_localities(o['localities'], cfg.get('bare_number', ''))
            if places:
                r['localities'] = places
        rows.append(r)
    named = any(r.get('name') or r.get('nameLocal') for r in rows)
    placed = any(r.get('localities') for r in rows)
    out = {k: v for k, v in side.items() if k not in ('namesSource', 'nameLocalLang')}
    out.update(nameLabel='Name' if named else None, rows=rows)
    if named or placed:
        what = ' and '.join(w for w, on in (('Ward names', named), ('localities', placed)) if on)
        out['namesSource'] = {'what': what[0].upper() + what[1:], 'credit': cfg['credit'], 'licence': 'CC-BY-4.0'}
    if cfg.get('lang') and any(r.get('nameLocal') for r in rows):
        out['nameLocalLang'] = cfg['lang']
    return out


def sidecar_text(idx: dict) -> str:
    """A sidecar as scripts/build_ward_index.py writes it."""
    return json.dumps(idx, ensure_ascii=False, separators=(',', ':')) + '\n'


def official_config() -> dict:
    return json.loads(OFFICIAL_CONFIG.read_text())


def apply_official(idx: dict, cfg: dict | None = None) -> dict:
    """scripts/build_ward_index.py's hook: a freshly built sidecar with its official names, when the names file is
    here; unchanged otherwise."""
    cfg = cfg or official_config()
    c = cfg['layers'].get(idx['id'])
    f = DATA / c['file'] if c else None
    if not f or not f.exists():
        return idx
    return merge_official(idx, official_rows(f, idx['id']), c)


def step_sidecars(cfg: dict | None = None, manifest: Path | None = None) -> list[str]:
    """Merge each configured map's official names into its sidecar (written only when it changes) and record each
    source's url, date and sha256 in the manifest. A map whose names file is absent keeps its manifest entry."""
    cfg = cfg or official_config()
    manifest = manifest or OFFICIAL_MANIFEST
    entries = json.loads(manifest.read_text()).get('layers', {}) if manifest.exists() else {}
    changed = []
    for lid, c in cfg['layers'].items():
        f, dest = DATA / c['file'], WARD_INDEX / f'{lid}.json'
        if not f.exists() or not dest.exists():
            log(f'  {lid}: {"no names file" if not f.exists() else "no sidecar"}, skipped')
            continue
        side = json.loads(dest.read_text())
        merged = merge_official(side, official_rows(f, lid), c)
        if pipeline.write_if_changed(dest, sidecar_text(merged)):
            changed.append(lid)
        rows = merged['rows']
        log(f"  {lid}: {sum(1 for r in rows if r.get('name'))} names, "
            f"{sum(1 for r in rows if r.get('nameLocal'))} local names, "
            f"{sum(1 for r in rows if r.get('localities'))} locality lists of {len(rows)} wards")
        entries[lid] = {
            'credit': c['credit'], 'licence': cfg.get('licence', 'CC-BY-4.0'),
            'names_file': {'file': c['file'], 'sha256': sha256(f)},
            'sources': [{**s, 'sha256': sha256(DATA / s['file']) if s.get('file') and (DATA / s['file']).is_file()
                         else None} for s in c['sources']],
            'source_check': cfg.get('source_check'), 'refresh': cfg.get('refresh'),
        }
    write_rows_json(manifest, {'about': 'Sources of the official ward names in web/public/ward-index '
                               '(scripts/ward_official_names.json; scripts/build_wards_derived.py sidecars).',
                               'layers': entries})
    log(f'  sidecars: {len(changed)} changed')
    return changed


def write_manifest(out: Path, inputs: list[dict]) -> bool:
    """out/manifest.json: the step's inputs (version, sha256) and its outputs' sha256, sorted; rewritten only when
    one of them changed, so a run with the same inputs changes nothing."""
    files = sorted(p for p in out.rglob('*') if p.is_file() and p.name != 'manifest.json')
    uniq = {json.dumps(i, sort_keys=True): i for i in inputs}
    manifest = {'inputs': [uniq[k] for k in sorted(uniq)],
                'outputs': [{'file': str(p.relative_to(out)), 'sha256': sha256(p)} for p in files]}
    return write_rows_json(out / 'manifest.json', manifest)


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', nargs='?', default='all', choices=['all', 'fetch', 'official', 'neighbourhoods', 'sidecars'])
    ap.add_argument('--extract', help='a local dated Geofabrik India extract (india-YYMMDD.osm.pbf) to read')
    ap.add_argument('--refresh', action='store_true', help='pull the current extract again')
    ap.add_argument('--local-only', action='store_true', help='keep the cache on this machine (no R2 backup)')
    ap.add_argument('--max-minutes', type=float, default=150)
    ap.add_argument('--overture', help='Overture divisions parquet (id, name, lon, lat) for the sample review')
    ap.add_argument('--overture-release', default='2026-11-18.0')
    args = ap.parse_args(argv)
    if args.step == 'sidecars':      # no OSM, no parquet: the names files and the sidecars only
        step_sidecars()
        return 0
    cat = _catalog()
    cities = {c: [l for l in lids if l in cat] for c, lids in city_layers(WARD_PLACES_TS.read_text()).items()}
    cities = {c: lids for c, lids in cities.items() if lids}
    con = connect()
    deadline = Deadline(args.max_minutes)
    log(f'wards-derived: {len(cities)} cities, {sum(map(len, cities.values()))} ward maps -> {DATA}')
    backup = (lambda: __import__('contextlib').nullcontext()) if args.local_only else \
        (lambda: cache_backup(DATA / 'cache', 'wards_derived'))
    try:
        with backup():
            if args.step in ('all', 'fetch'):
                step_fetch(args, cities, cat, con, deadline)
            if args.step in ('all', 'official'):
                step_official(cities, cat, con)
            if args.step in ('all', 'neighbourhoods'):
                step_neighbourhoods(args, cities, cat, con)
            if args.step == 'all':
                step_sidecars()
    except OutOfTime as e:
        log(f'stopped: {e}; what was done is cached, run again to continue')
        return 3
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
