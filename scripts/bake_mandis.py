#!/usr/bin/env python3
"""
Bake mandis: India's agricultural markets (mandis, APMC yards, farmers' markets), one point each. No prices: they
change every day. Each market keeps the name and number Agmarknet, the government's price site, knows it by.

Names:   Agmarknet's market list; older names from India Data Portal's price files and Gramhal's list.
Points:  idp     India Data Portal, APMC arrivals and prices, new and old file (ODC-By)
         state   state boards: Himachal Pradesh, Tamil Nadu, Telangana (scripts/mandi_state_points.csv, copied by
                 hand from the pages named in it; points already seen to be wrong are left out)
         bhuvan  NRSC's Bhuvan mandis, ramSeraph's copy (NRSC terms: non-commercial, with credit)

A point is used only when it falls in the market's district (within 2 km, or up to 40 km when it is at a town or
village of the market's name: districts get split), has two decimals or more, is not shared by a market of another name in the
same source, and is not over 10 km from the town or village of the market's name, where one is known. When sources
differ, the one at that town wins, then two that agree, then one well inside the district, then the order above;
over 20 km apart with no town to settle it, none is used. `location` says which it was. A name Agmarknet does not
list needs a second check too: its town, a second source, or a state board that places it.
A market with no such point is left out and counted in the summary.

    python3 -u scripts/bake_mandis.py fetch      # inputs, cached; the two large files continue where they stopped
    python3 -u scripts/bake_mandis.py bake       # choose the points, write every format
    python3 -u scripts/bake_mandis.py upload     # versioned keys, unchanged files skipped
    python3 -u scripts/bake_mandis.py register   # patch catalog + manifest, and the filter, search and extent files

India Data Portal goes down at times and its old file is 3.6 GB (markets repeat daily: the first 1 GB names nearly all
of them), so the bake reads a part-downloaded file too, and the summary and notes say so. Same inputs,
same output.
"""
from __future__ import annotations

import csv
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from math import cos, hypot, radians
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from pipeline import log  # noqa: E402

LAYER_ID = 'mandis'
WORK = pipeline.work_dir(LAYER_ID, 'MANDIS_WORK')
RAW = WORK / 'raw'
STATE_POINTS = HERE / 'mandi_state_points.csv'
TOWNS = HERE.parent / 'shared' / 'town_index.json'

AGMARKNET = 'https://agmarknet.gov.in/'
AGMARKNET_LIST = 'https://api.agmarknet.gov.in/v1/dashboard-filters/?dashboard_name=marketwise_price_arrival'
IDP = 'https://ckan.indiadataportal.com/dataset/1749d812-35b4-4635-ac29-dd3116ed31b0'
IDP_FILES = {'new': (f'{IDP}/resource/13f9964a-9398-4d49-a7b8-2f57c2396c48/download/'
                     'apmc-arrivals-and-prices-new-source.csv', 802731921),
             'old': (f'{IDP}/resource/08eb465c-258c-4792-9abb-fe55b70bf2ac/download/'
                     'apmc-arrivals-and-prices-old-data.csv', 3645190613)}
BHUVAN = 'https://github.com/ramSeraph/indian_facilities/releases/download/agriculture/Bhuvan_Mandis.parquet'
GRAMHAL = ('https://raw.githubusercontent.com/Gramhal-Foundation/bolbhav-data/main/'
           'Agmark%20Mandis%20and%20locations.csv')

METRES = "ST_Transform({}, 'EPSG:4326', 'EPSG:7755', always_xy := true)"
NEAR_KM = 5            # two points this close are the same place
DISTRICT_KM = 2        # how far outside its district's line a point may fall
SPLIT_KM = 40          # how far outside it a point at a place of its name may fall: the district was split since
LAST_2011_DISTRICT = 640   # the 2011 census numbered its districts 1 to 640
DIFFER_KM = 20         # sources further apart than this, with no town to settle it, are not used
TOWN_KM = 10           # further than this from the town of its name, a point is refused
DOUBLE_KM = 1          # an older name this close to a listed market of a like name is that market
ORDER = ('idp', 'state', 'bhuvan')
SOURCE_NAME = {'idp': 'India Data Portal', 'state': 'State marketing board', 'bhuvan': 'Bhuvan (NRSC, ISRO)'}
POINT_LICENCE = {'idp': 'ODC-By-1.0', 'state': 'All rights reserved by the state board; used with credit',
                 'bhuvan': 'NRSC terms (non-commercial, with credit)'}
LOCATIONS = ('at the town', 'two sources agree', 'one source', 'sources differ')
PHONE = re.compile(r'(?<![\d.])[6-9]\d{9}(?!\d)')
YARD_WORDS = re.compile(r'\b(apmc|amc|rmc|smy|pmy|market|yard|mandi|sub|principal|primary|the|veg|vegetable|fruit|'
                        r'fruits|grain|agricultural|produce|committee)\b')
YARD_BRACKET = re.compile(r'\((?:f&v|grain|veg[^)]*|fruit[^)]*)\)')
# In a market's name but not in its town's: Kerala's VFPCK, Tamil Nadu's uzhavar sandhai, Andhra's rythu bazar.
SCHEME_WORDS = re.compile(r'\b(vfpck|uzhavar|santhai|sandhai|rythu|bazar|bazaar|rbz|farmers?|new|old)\b')
STATES = {'chattisgarh': 'chhattisgarh', 'keralam': 'kerala', 'nct of delhi': 'delhi', 'pondicherry': 'puducherry',
          'tamilnadu': 'tamil nadu', 'orissa': 'odisha', 'uttrakhand': 'uttarakhand',
          'andaman and nicobar': 'andaman and nicobar islands', 'dadra and nagar haveli': 'dnhdd',
          'daman and diu': 'dnhdd', 'dadra and nagar haveli and daman and diu': 'dnhdd',
          'dadra nagar haveli daman and diu': 'dnhdd'}


# ── names ────────────────────────────────────────────────────────────────────

def base(name: str | None) -> str:
    """The name without yard words: 'Lasalgaon Apmc' -> 'lasalgaon'."""
    return re.sub(r'[^a-z0-9]+', ' ', YARD_WORDS.sub(' ', YARD_BRACKET.sub(' ', (name or '').lower()))).strip()


def state_key(name: str | None) -> str:
    s = re.sub(r'[^a-z]+', ' ', (name or '').lower().replace('&', ' and ')).strip().removeprefix('the ')
    return STATES.get(s, s)


def letters(name: str | None) -> str:
    return re.sub(r'[^a-z]', '', (name or '').lower().replace('district', ''))


def town_names(name: str) -> list[str]:
    """The towns or villages a market may be named after: its whole name, and the place in brackets, which is where a
    sub-yard is ('Bardoli(Madhi)' is at Madhi)."""
    parts = [name, *re.findall(r'\(([^)]*)\)', name)]
    return list(dict.fromkeys(k for p in parts if (k := letters(SCHEME_WORDS.sub(' ', base(p))))))


def outer_names(name: str) -> list[str]:
    """town_names, and the name with its brackets left out ('Babai (Makhan Nagar)' -> babai)."""
    return town_names(name) + town_names(re.sub(r'\([^)]*\)', ' ', name))


def alike(a: str, b: str, need: float) -> float:
    """How alike two names are, or 0 when under `need`."""
    m = difflib.SequenceMatcher(None, a, b)
    if m.real_quick_ratio() < need or m.quick_ratio() < need:
        return 0
    r = m.ratio()
    return r if r >= need else 0


def marks(name: str) -> tuple[str, frozenset]:
    """What tells two markets of one town apart: the place in brackets, and a number (I, II, 1, 2)."""
    inside = letters(base(' '.join(re.findall(r'\(([^)]*)\)', name))))
    return inside, frozenset(re.findall(r'\b(?:\d+|i{1,3}|iv|v)\b', name.lower()))


class Book:
    """The markets, found by name: exactly, or by a near spelling that starts with the same letter. `real`: the
    (state, district) names as LGD spells them; two different real districts are never the same market,
    unless one was split from the other (`kin`, see split_families)."""

    def __init__(self, real: set[tuple[str, str]] = frozenset(), kin: dict[tuple, set[str]] | None = None):
        self.real = real
        self.split = kin or {}
        self.kin = {k: {letters(d) for d in v} for k, v in (kin or {}).items()}
        self.rows: list[dict] = []
        self.exact: dict[tuple, list[dict]] = defaultdict(list)
        self.initial: dict[tuple, list[dict]] = defaultdict(list)

    def add(self, name: str, state: str, district: str | None, **more) -> dict:
        row = {'name': name.strip(), 'state': state, 'district': district, 'key': base(name), 'sk': state_key(state),
               'dk': letters(district), 'also': set(), 'sources': set(), 'points': [], **more}
        self.rows.append(row)
        if row['key']:
            self.exact[row['key'], row['sk']].append(row)
            self.initial[row['sk'], row['key'][0]].append(row)
        return row

    def find(self, name: str, state: str, district: str | None) -> tuple[dict | None, str]:
        key, sk, dk = base(name), state_key(state), letters(district)
        if not key:
            return None, 'blank'

        def possible(h: dict) -> bool:
            return (h['dk'] == dk or (sk, dk) not in self.real or (sk, h['dk']) not in self.real
                    or h['dk'] in self.kin.get((sk, dk), ()) or dk in self.kin.get((sk, h['dk']), ()))
        hits = self.exact.get((key, sk), [])
        same = next((h for h in hits if h['dk'] == dk), None)
        if same:
            return same, 'exact'
        if hits:
            return (hits[0], 'exact') if len(hits) == 1 and possible(hits[0]) else (None, 'none')
        mine, best, score = marks(name), None, 0
        for h in self.initial.get((sk, key[0]), []):
            if possible(h) and marks(h['name'])[1] == mine[1]:
                theirs = marks(h['name'])[0]
                if theirs == mine[0] or (theirs and mine[0] and alike(theirs, mine[0], .8)):
                    r = alike(key, h['key'], .84 if h['dk'] == dk else .93)
                    if r > score:
                        best, score = h, r
        return (best, 'near') if best else (None, 'none')


# ── points ───────────────────────────────────────────────────────────────────

def decimals(x: float) -> int:
    text = repr(float(x))
    return len(text.split('.')[1].rstrip('0')) if '.' in text and 'e' not in text else 0


def km_between(a: dict, b: dict) -> float:
    return pipeline.haversine_m(a['lon'], a['lat'], b['lon'], b['lat']) / 1000


def km_to_box(lat: float, lon: float, box: tuple[float, float, float, float]) -> float:
    w, s, e, n = box
    return hypot(max(w - lon, 0, lon - e) * 111.3 * cos(radians(lat)), max(s - lat, 0, lat - n) * 111.3)


def refusal(c: dict) -> str | None:
    """Why a point is not used, or None."""
    if not c['in_state']:
        return 'outside the state'
    if min(decimals(c['lat']), decimals(c['lon'])) < 2:
        return 'rounded'
    if c['shared']:
        return 'shared with another market'
    if c['district_known']:
        at_name = c['name_km'] is not None and c['name_km'] <= 1
        if c['district_km'] is None or c['district_km'] > (SPLIT_KM if at_name else DISTRICT_KM):
            return 'outside the district'
    elif c['town_km'] is None or c['town_km'] > NEAR_KM:
        return 'district not known'
    if c['town_km'] is not None and c['town_km'] > TOWN_KM:
        return 'far from its town'
    return None


def is_shared(name: str, users: dict[str, str], town_km: float | None) -> bool:
    """Does a source give this market's point to others too ({plain name: name} of all it gives it to)? Sources put
    sub-yards on their parent's point: it stays with the market at its town, or the one the others are named after."""
    me = letters(base(name))
    others = [letters(k) for k in users if letters(k) != me]
    if not others or (town_km is not None and town_km <= 1):
        return False
    return not all(o.startswith(me) for o in others)


def learn_districts(falls: dict[tuple, dict[str, int]], real: set[tuple[str, str]]) -> dict[tuple, set[str]]:
    """(state, district as the lists spell it) -> the districts most of its points fall in, for spellings LGD does
    not have (Bhatinda, Bathinda; Osmanabad, Dharashiv). Each needs three points and a fifth of them. A district
    under its real name is only itself: wrong points must not widen it."""
    out = {}
    for key, counts in falls.items():
        if key in real:
            continue
        total = sum(counts.values())
        if found := {d for d, n in counts.items() if n >= 3 and n >= total / 5}:
            out[key] = found
    return out


def split_families(rows: Iterable[tuple[str, str, str, int]]) -> dict[tuple, set[str]]:
    """(state, district) -> itself and the districts split from it since 2011: those with a fifth or more of their
    villages under its main 2011 census code. Rows: state, district today, 2011 code, villages."""
    by: dict[tuple, Counter] = defaultdict(Counter)
    for sk, district, code, n in rows:
        by[sk, district][code] += n
    out = {}
    for (sk, district), codes in by.items():
        main = max(sorted(codes), key=codes.get)
        out[sk, letters(district)] = {district} | {
            d for (s, d), c in by.items() if s == sk and c[main] >= sum(c.values()) / 5}
    return out


def choose(cands: list[dict]) -> dict | None:
    """The best point of a market, with how sure it is (`location`) and how far the others are (`differ_km`)."""
    good = sorted((c for c in cands if not refusal(c)), key=lambda c: ORDER.index(c['source']))
    if not good:
        return None

    def at_town(c: dict) -> bool:
        return c['town_km'] is not None and c['town_km'] <= NEAR_KM

    def agrees(c: dict) -> bool:
        return any(o['source'] != c['source'] and km_between(c, o) <= NEAR_KM for o in good)
    best = min(good, key=lambda c: (not at_town(c), not agrees(c), (c['district_km'] or 0) > 0))
    others = [km_between(best, o) for o in good if o['source'] != best['source']]
    if others and max(others) > DIFFER_KM and not at_town(best) and not agrees(best):
        return None
    where = ('at the town' if at_town(best) else 'two sources agree' if agrees(best) else
             'sources differ' if others else 'one source')
    return {**best, 'location': where, 'differ_km': round(max(others), 1) if others else None}


def trusted(r: dict, p: dict) -> bool:
    """May this market be on the map? One Agmarknet lists may; an older name needs a second check of its point."""
    return bool(r['agmarknet_id']) or p['source'] == 'state' or p['location'] in ('at the town', 'two sources agree')


def drop_doubles(rows: list[dict]) -> list[dict]:
    """Without the older names that are a market already there, spelt another way: within DOUBLE_KM, a like name or
    one named after the same place; within NEAR_KM, the very same name. Markets Agmarknet lists all stay."""
    kept: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r['agmarknet_id']:
            kept[state_key(r['state'])].append(r)

    def double(r: dict, x: dict) -> bool:
        if abs(r['lat'] - x['lat']) > .05 or (km := km_between(r, x)) > NEAR_KM:
            return False
        a, b = base(r['name']), base(x['name'])
        return a == b or km <= DOUBLE_KM and bool(
            alike(a, b, .7) or set(town_names(r['name'])) & set(outer_names(x['name']))
            or set(outer_names(r['name'])) & set(town_names(x['name'])))
    out = []
    for r in rows:
        if not r['agmarknet_id']:
            there = kept[state_key(r['state'])]
            if any(double(r, x) for x in there):
                continue
            there.append(r)
        out.append(r)
    return out


def read_state_points(path: Path = STATE_POINTS) -> list[dict]:
    with path.open(newline='') as f:
        return [{**r, 'lat': float(r['lat']), 'lon': float(r['lon'])} for r in csv.DictReader(f)]


# ── fetch ────────────────────────────────────────────────────────────────────

def fetch() -> None:
    listing = RAW / 'agmarknet' / 'list.json'
    if not listing.exists():
        # the record first: a stop between the two leaves no list, so the next run fetches it again
        data = pipeline.get_json(AGMARKNET_LIST, headers={'User-Agent': 'Mozilla/5.0'})
        if len((data.get('data') or data).get('market_data') or []) < 3000:
            raise SystemExit('Agmarknet answered with too few markets')
        listing.parent.mkdir(parents=True, exist_ok=True)
        pipeline.write_json(listing.with_name('pull.json'), {'pulled_at': pipeline.now_iso()})
        pipeline.write_json(listing, data)
    for url, dest in ((BHUVAN, RAW / 'bhuvan' / 'm.parquet'), (GRAMHAL, RAW / 'gramhal' / 'agmark.csv')):
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            pipeline.download(url, dest)
    import bake_formats
    for layer, dest in (('lgd_districts', RAW / 'lgd' / 'd.parquet'), ('lgd_villages', RAW / 'lgd' / 'v.parquet')):
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            bake_formats.fetch_layer_file(pipeline.CATALOG_PATH, layer, 'parquet', dest)
    (RAW / 'idp').mkdir(exist_ok=True)
    for kind, (url, size) in IDP_FILES.items():
        dest = RAW / 'idp' / f'{kind}.csv'
        if dest.exists() and dest.stat().st_size == size:
            continue
        if dest.exists():      # not whole: go on from it
            dest.replace(pipeline.part_path(dest))
        try:
            pipeline.download(url, dest)
        except Exception as e:   # the portal is often down: what is here is kept, and the bake says it is partial
            log(f'India Data Portal, {kind} file: {type(e).__name__}; what is here is kept')
    log('fetch done')


# ── read ─────────────────────────────────────────────────────────────────────

def read_listing() -> tuple[list[dict], str]:
    folder = RAW / 'agmarknet'
    data = json.loads((folder / 'list.json').read_text())
    data = data.get('data', data)
    states = {x['state_id']: x['state_name'] for x in data['state_data']}
    districts = {x['id']: x['district_name'] for x in data['district_data']}
    kinds = {x['id']: x['mkt_category_name'] for x in data['market_category_data']}
    rows = [{'id': x['id'], 'name': ' '.join(x['mkt_name'].split()), 'state': states[x['state_id']],
             'district': districts.get(x['district_id']), 'type': kinds.get(x['market_category_id'])}
            for x in data['market_data'] if x['state_id'] in states]
    return rows, json.loads((folder / 'pull.json').read_text())['pulled_at']


def read_idp(con, kind: str) -> tuple[list[dict], bool]:
    """The markets of one price file with their points, most rows first, and whether the file is whole. The scan is
    kept by file size, so it runs once per download."""
    path = RAW / 'idp' / f'{kind}.csv'
    whole = path.exists()
    path = path if whole else pipeline.part_path(path)
    if not path.exists():
        return [], False
    cols = {'new': 'market_center_name, state_name, district_name, try_cast(market_center_code AS INTEGER)',
            'old': 'market_center, state_name, district_name, NULL'}[kind]
    out = WORK / 'cache' / f'markets_{kind}_{path.stat().st_size}.parquet'
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        with pipeline.atomic_output(out) as tmp:
            con.execute(f"""COPY (SELECT name, state, district, code, lat, lon, count(*) n FROM (
                SELECT {cols}, nullif(try_cast(latitude AS DOUBLE), 0), nullif(try_cast(longitude AS DOUBLE), 0)
                FROM read_csv('{path}', all_varchar = true, ignore_errors = true, header = true))
                AS t(name, state, district, code, lat, lon) WHERE name IS NOT NULL AND state IS NOT NULL
                GROUP BY ALL) TO '{tmp}' (FORMAT PARQUET)""")
    cur = con.execute(f"SELECT * FROM '{out}' ORDER BY n DESC, name, state, district, lat, lon")
    keys = [d[0] for d in cur.description]
    return [dict(zip(keys, r)) for r in cur.fetchall()], whole


def districts(con) -> dict[tuple, set[str]]:
    """Table d, today's districts in metres; and each district with those split from it since 2011. The villages layer
    gives new districts new codes, but its 2011 village codes run district by district, so a village of a new district
    was in the district its nearest code belongs to. Kept, as it only changes with the two layers."""
    names = con.execute(f"SELECT dist_lgd, stname FROM '{RAW / 'lgd' / 'd.parquet'}'").fetchall()
    con.execute('CREATE OR REPLACE TEMP TABLE k (dist_lgd INTEGER, sk VARCHAR)')
    con.execute('INSERT INTO k SELECT unnest(?), unnest(?)', [[n[0] for n in names], [state_key(n[1]) for n in names]])
    con.execute(f"""CREATE OR REPLACE TEMP TABLE d AS SELECT k.*, x.dtname, x.stname,
        ST_Simplify({METRES.format('ST_GeomFromWKB(ST_AsWKB(x.geometry))')}, 50) AS g
        FROM k JOIN '{RAW / 'lgd' / 'd.parquet'}' x USING (dist_lgd)""")
    out, villages = WORK / 'cache' / 'districts_2011.parquet', RAW / 'lgd' / 'v.parquet'
    if not pipeline.is_fresh(out, villages, RAW / 'lgd' / 'd.parquet'):
        out.parent.mkdir(parents=True, exist_ok=True)
        with pipeline.atomic_output(out) as tmp:
            con.execute(f"""COPY (WITH v AS (
                    SELECT try_cast(vilcode11 AS INTEGER) AS vil, try_cast(dtcode11 AS INTEGER) AS dt,
                           {METRES.format('ST_Point((xmin + xmax) / 2, (ymin + ymax) / 2)')} AS g
                    FROM '{villages}' WHERE length(vilcode11) = 6),
                old AS (SELECT vil, min(dt) AS dt FROM v WHERE dt <= {LAST_2011_DISTRICT} GROUP BY vil),
                near AS (SELECT v.g, CASE WHEN v.dt <= {LAST_2011_DISTRICT} THEN v.dt
                                          WHEN b.vil IS NULL OR a.vil - v.vil < v.vil - b.vil THEN a.dt
                                          ELSE b.dt END AS code
                         FROM v ASOF LEFT JOIN old b ON v.vil >= b.vil ASOF LEFT JOIN old a ON v.vil <= a.vil)
                SELECT d.sk, d.dtname, near.code, count(*) n FROM near JOIN d ON ST_Intersects(d.g, near.g)
                WHERE near.code IS NOT NULL GROUP BY ALL) TO '{tmp}' (FORMAT PARQUET)""")
    return split_families(con.execute(f"SELECT * FROM '{out}' ORDER BY ALL").fetchall())


def gather(con) -> tuple[Book, dict]:
    """Every market by name, each with the points its sources give."""
    listing = read_listing()
    kin = districts(con)
    real = {(sk, letters(d)) for sk, d in con.execute('SELECT sk, dtname FROM d').fetchall()}
    book = Book(real, kin)
    by_id = {}
    for r in listing[0]:
        by_id[r['id']] = book.add(r['name'], r['state'], r['district'], agmarknet_id=r['id'], type=r['type'])
        by_id[r['id']]['sources'].add('Agmarknet')
    matched: dict[str, Counter] = defaultdict(Counter)

    def put(label: str, x: dict, source: str | None = None, new: bool = True) -> None:
        row, how = (by_id[x['code']], 'number') if x.get('code') in by_id else \
            book.find(x['name'], x['state'], x['district'])
        matched[label][how] += 1
        if how == 'blank' or (row is None and not new):
            return
        if row is None:
            row = book.add(x['name'], x['state'], x['district'], agmarknet_id=None, type=x.get('type'))
        if how == 'near':
            row['also'].add(' '.join(x['name'].split()))
        row['sources'].add(label)
        point = {'source': source, 'lat': x.get('lat'), 'lon': x.get('lon')}
        if source and point['lat'] and point['lon'] and point not in row['points']:
            row['points'].append(point)

    whole = True
    for kind in ('new', 'old'):
        rows, ok = read_idp(con, kind)
        whole = whole and ok
        # one line a market: the point most of its rows carry
        first: dict[tuple, dict] = {}
        for r in sorted(rows, key=lambda r: r['lat'] is None):
            first.setdefault((r['name'], r['state'], r['district'], r['code']), r)
        for r in first.values():
            put('India Data Portal', r, 'idp')
        log(f'India Data Portal, {kind} file: {len(first)} markets{"" if ok else " (file not whole)"}')
    with (RAW / 'gramhal' / 'agmark.csv').open(newline='') as f:
        for g in csv.DictReader(f):   # names only: where its points come from is not stated
            put('Gramhal', {'name': g['Mandi Name - Agmark'], 'state': g['State Name'],
                            'district': g['District Name - Agmark']})
    for r in read_state_points():
        put('State marketing board', r, 'state')
    for name, state, district, lat, lon in con.execute(
            'SELECT Mandi, State, District, try_cast(Latitude AS DOUBLE), try_cast(Longitude AS DOUBLE) '
            f"FROM '{RAW / 'bhuvan' / 'm.parquet'}' WHERE Mandi IS NOT NULL ORDER BY id").fetchall():
        put('Bhuvan', {'name': name, 'state': state, 'district': district, 'lat': lat, 'lon': lon}, 'bhuvan')
    return book, {'listed': len(listing[0]), 'pulled_at': listing[1], 'idp_complete': whole,
                  'matched': {k: dict(v) for k, v in matched.items()}}


# ── check ────────────────────────────────────────────────────────────────────

def towns(con) -> dict[tuple[str, str], list[tuple[tuple, str | None]]]:
    """(name, state) -> the boxes of the towns (any district) and villages (their district) of that name."""
    out = defaultdict(list)
    for name, state, _wards, w, s, e, n, others, *_ in json.loads(TOWNS.read_text())['towns']:
        for each in (name, *others):
            out[letters(base(each)), state_key(state)].append(((w, s, e, n), None))
    for name, state, district, *box in con.execute(
            f"""SELECT vilname11, stname, dtname, xmin, ymin, xmax, ymax FROM '{RAW / 'lgd' / 'v.parquet'}'
                WHERE vilname11 IS NOT NULL""").fetchall():
        out[letters(base(name)), state_key(state)].append((tuple(box), letters(district)))
    out.pop(('', ''), None)
    return out


def check_points(con, book: Book) -> None:
    """Add to every point: is it in the state, how far from the district and from the town of the market's name,
    and does another market of the same source share it."""
    pts = [(i, j, p['lat'], p['lon'], r['sk'], r['dk']) for i, r in enumerate(book.rows)
           for j, p in enumerate(r['points'])]
    con.execute('CREATE OR REPLACE TEMP TABLE p (i INTEGER, j INTEGER, lat DOUBLE, lon DOUBLE, sk VARCHAR, dk VARCHAR)')
    con.execute('INSERT INTO p SELECT ' + ', '.join(['unnest(?)'] * 6), [list(z) for z in zip(*pts)])
    names = con.execute('SELECT dist_lgd, dtname, stname FROM d').fetchall()
    con.execute(f"""CREATE OR REPLACE TEMP TABLE m AS SELECT *, {METRES.format('ST_Point(lon, lat)')} AS g FROM p
        WHERE lat BETWEEN 6 AND 37.5 AND lon BETWEEN 68 AND 98""")
    inside = {(i, j): rest for i, j, *rest in con.execute(
        """SELECT m.i, m.j, arg_min(d.sk, d.dist_lgd), arg_min(d.dtname, d.dist_lgd),
                  arg_min(d.stname, d.dist_lgd), min(d.dist_lgd)
           FROM m JOIN d ON ST_Intersects(d.g, m.g) GROUP BY m.i, m.j""").fetchall()}
    users: dict[tuple, dict] = defaultdict(dict)
    for r in book.rows:
        for p in r['points']:
            users[p['source'], p['lat'], p['lon']][r['key']] = r['name']
    # what a district's points teach: each point once, none that is rounded or given to several markets
    taught = defaultdict(lambda: defaultdict(set))
    for i, r in enumerate(book.rows):
        for j, p in enumerate(r['points']):
            at = inside.get((i, j))
            if (at and at[0] == r['sk'] and min(decimals(p['lat']), decimals(p['lon'])) >= 2
                    and not is_shared(r['name'], users[p['source'], p['lat'], p['lon']], None)):
                taught[r['sk'], r['dk']][at[1]].add((p['lat'], p['lon']))
    falls = {k: {d: len(v) for d, v in by.items()} for k, by in taught.items()}
    named = {(state_key(n[2]), letters(n[1])): {n[1]} for n in names}
    for key, found in learn_districts(falls, set(named)).items():
        named[key] = found
    for (sk, dk), found in list(named.items()):
        named[sk, dk] = found.union(*(book.split.get((sk, letters(d)), set()) for d in found))
    for sk, dk in {(r['sk'], r['dk']) for r in book.rows if letters(r['sk']) == r['dk']}:   # Delhi, Chandigarh
        named[sk, dk] = {n[1] for n in names if state_key(n[2]) == sk}
    pairs = [(sk, dk, d) for (sk, dk), found in sorted(named.items()) for d in sorted(found)]
    con.execute('CREATE OR REPLACE TEMP TABLE a (sk VARCHAR, dk VARCHAR, dtname VARCHAR)')
    con.execute('INSERT INTO a SELECT unnest(?), unnest(?), unnest(?)', [list(z) for z in zip(*pairs)])
    away = {(i, j): km for i, j, km in con.execute(
        """SELECT m.i, m.j, min(ST_Distance(d.g, m.g)) / 1000 FROM m JOIN a ON a.sk = m.sk AND a.dk = m.dk
           JOIN d ON d.sk = a.sk AND d.dtname = a.dtname GROUP BY ALL""").fetchall()}
    places = towns(con)
    allowed = {k: {letters(d) for d in v} | {k[1]} for k, v in named.items()}
    for i, r in enumerate(book.rows):
        here = allowed.get((r['sk'], r['dk']), {r['dk']})
        named_so = [x for t in town_names(r['name']) for x in places.get((t, r['sk']), [])]
        for j, p in enumerate(r['points']):
            sk, dtname, stname, dist = inside.get((i, j), (None,) * 4)
            far = [(km_to_box(p['lat'], p['lon'], b), dk is None or dk in here) for b, dk in named_so]
            name_km = min((k for k, _ in far), default=None)
            town_km = min((k for k, ours in far if ours), default=None)
            if town_km is None and name_km is not None and name_km <= 1:
                town_km = name_km
            p.update(in_state=sk == r['sk'], dtname=dtname, stname=stname, dist_lgd=dist, town_km=town_km,
                     name_km=name_km, district_km=away.get((i, j)), district_known=(r['sk'], r['dk']) in named,
                     shared=is_shared(r['name'], users[p['source'], p['lat'], p['lon']], town_km))


# ── bake ─────────────────────────────────────────────────────────────────────

COLUMNS = {'name': 'VARCHAR', 'also_written': 'VARCHAR', 'type': 'VARCHAR', 'district': 'VARCHAR', 'state': 'VARCHAR',
           'dist_lgd': 'INTEGER', 'on_agmarknet': 'VARCHAR', 'agmarknet_id': 'INTEGER', 'location': 'VARCHAR',
           'point_from': 'VARCHAR', 'point_licence': 'VARCHAR', 'town_km': 'DOUBLE', 'differ_km': 'DOUBLE',
           'named_in': 'VARCHAR'}
TILE_ZOOM = 12     # points within 3 m; left to itself the tile tool stops at zoom 3 for this few points, a kilometre off
TILE_FIELDS = ('name', 'type', 'district', 'state', 'on_agmarknet', 'location', 'point_from')


def layer_row(r: dict, p: dict) -> dict:
    """A market and its point as the layer shows them; the district is the one the point is in."""
    return {'name': r['name'], 'also_written': '; '.join(sorted(r['also'])) or None, 'type': r['type'] or None,
            'district': p['dtname'], 'state': p['stname'], 'dist_lgd': p['dist_lgd'],
            'on_agmarknet': 'Yes' if r['agmarknet_id'] else 'No', 'agmarknet_id': r['agmarknet_id'],
            'location': p['location'], 'point_from': SOURCE_NAME[p['source']],
            'point_licence': POINT_LICENCE[p['source']],
            'town_km': None if p['town_km'] is None else round(p['town_km'], 1), 'differ_km': p['differ_km'],
            'named_in': '; '.join(sorted(r['sources'])), 'lat': p['lat'], 'lon': p['lon']}


def bake() -> dict:
    import bake_formats
    con = pipeline.make_con(temp_dir=WORK / 'tmp', memory_limit='8GB')
    book, facts = gather(con)
    log(f'{len(book.rows)} names; matched {facts["matched"]}')
    check_points(con, book)
    refused = Counter(f"{p['source']}: {why}" for r in book.rows for p in r['points'] if (why := refusal(p)))
    placed = [layer_row(r, p) for r in book.rows if (p := choose(r['points'])) and trusted(r, p)]
    rows = drop_doubles(placed)
    rows.sort(key=lambda r: (r['state'], r['district'], r['name'], r['agmarknet_id'] or 0, r['lat'], r['lon']))
    listed_by_state = Counter(state_key(r['state']) for r in book.rows if r['agmarknet_id'])
    on_map = Counter(state_key(r['state']) for r in rows if r['agmarknet_id'])

    SPEC.out_dir.mkdir(parents=True, exist_ok=True)
    path = pipeline.layer_paths(SPEC.out_dir, SPEC.basename, SPEC.exts)
    WORK.mkdir(parents=True, exist_ok=True)
    flat, joined = WORK / 'rows.json', WORK / 'joined.parquet'
    flat.write_text(json.dumps(rows, ensure_ascii=False))
    schema = ', '.join(f"{c}: '{t}'" for c, t in {**COLUMNS, 'lat': 'DOUBLE', 'lon': 'DOUBLE'}.items())
    con.execute(f"""COPY (SELECT {', '.join(COLUMNS)}, ST_Point(lon, lat) AS geometry
        FROM read_json('{flat}', format = 'array', columns = {{{schema}}})) TO '{joined}' (FORMAT PARQUET)""")
    n, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con=con)
    files = bake_formats.write_all_formats(con, path, LAYER_ID, prop_cols, TILE_FIELDS, keep_all=True, max_zoom=TILE_ZOOM)
    summary = {'rows': n, **facts, 'all_names': len(book.rows),
               'on_agmarknet': sum(on_map.values()), 'town_checked': sum(r['town_km'] is not None for r in rows),
               'doubles_dropped': len(placed) - len(rows),
               'by_source': dict(Counter(next(k for k, v in SOURCE_NAME.items() if v == r['point_from'])
                                         for r in rows)),
               'by_location': dict(Counter(r['location'] for r in rows)), 'refused': dict(refused.most_common()),
               'by_state': {s: [on_map[s], k] for s, k in listed_by_state.most_common()}, **files}
    pipeline.write_json(SPEC.summary, summary)
    log(json.dumps({k: v for k, v in summary.items() if k not in ('sizes', 'names')}, indent=1))
    return summary


# ── register ─────────────────────────────────────────────────────────────────

ATTRIBUTION = {'name': 'NRSC, ISRO/DOS', 'url': 'https://www.nrsc.gov.in/'}
TAGS = ['mandi', 'mandis', 'APMC', 'agricultural market', 'krishi upaj mandi', 'market yard', 'wholesale market',
        'regulated market', 'farmers market', 'uzhavar sandhai', 'rythu bazar', 'vegetable market', 'grain market',
        'Agmarknet', 'agriculture', 'farmers']
SPEC = pipeline.LayerSpec(
    LAYER_ID, 'Mandis (agricultural markets)', 'mandis',
    "Where India's mandis are: wholesale and farmers' markets for farm produce, and which of them you can look up on "
    'Agmarknet, the government price site.',
    'agriculture', 'Agmarknet, India Data Portal, Bhuvan and state boards', 'NRSC terms', ATTRIBUTION, 'Mandis',
    'agriculture/mandis', TAGS, source_url=AGMARKNET,
    source_org='Agmarknet (DMI), India Data Portal, NRSC Bhuvan and state marketing boards', as_built=True)


def notes(s: dict) -> str:
    src, loc = s['by_source'], s['by_location']
    partial = ('' if s['idp_complete'] else " India Data Portal's older price file (2021 onwards) is very large and was "
               'read in part.')
    return (f"{s['rows']:,} mandis with a location we could check. {s['on_agmarknet']:,} of them are among the "
            f"{s['listed']:,} markets Agmarknet listed on {s['pulled_at'][:10]}; the rest are names from older lists or "
            'state boards and may be closed or renamed (on_agmarknet says which). This is not every mandi in India: '
            'those with no location we could trust are left out, and so are older names with nothing to confirm '
            'them. '
            'The map holds no prices, because they change every day: look a mandi up by its name on Agmarknet '
            '(https://agmarknet.gov.in/). '
            f"Locations: {src.get('idp', 0):,} from India Data Portal (APMC arrivals and prices, ODC-By), "
            f"{src.get('state', 0):,} published by the state marketing boards of Himachal Pradesh and Tamil Nadu (All "
            'rights reserved on their sites) and by Telangana\'s open data site (no licence stated), used with credit, '
            f"and {src.get('bhuvan', 0):,} from Bhuvan (Source: NRSC, ISRO/DOS), compiled by ramSeraph (DataMeet) and "
            'used under the NRSC terms: non-commercial only. point_from and point_licence say which applies to each '
            f'mandi.{partial} Older names also come from Gramhal (CC0). '
            "A location is used only when it is in the mandi's district (or one split off from it) and agrees with "
            "the town or village of its "
            f"name, within {TOWN_KM} km, where we could find one: {s['town_checked']:,} of them had that second check. "
            f"location says how sure it is: at the town ({loc.get('at the town', 0):,}, within "
            f"{NEAR_KM} km of a town or village of that name), two sources agree ({loc.get('two sources agree', 0):,}), "
            f"one source ({loc.get('one source', 0):,}), sources differ ({loc.get('sources differ', 0):,}, by "
            'differ_km).')


def catalog_entry(s: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    from populate_source_check import override
    entry = {'id': LAYER_ID, 'level': LAYER_ID, 'source': SPEC.source, 'rows': s['rows'],
             **pipeline.format_blocks(SPEC.exts, s['names'], s['sizes'], f'{r2_public}/{SPEC.r2_prefix}'),
             'licence': SPEC.licence, 'non_commercial': True,
             'attribution': {'primary': dict(ATTRIBUTION),
                             'publisher': {'name': 'India Data Portal (ISB)', 'url': 'https://indiadataportal.com/'}},
             'category': SPEC.category, 'provenance': 'curated', 'notes': notes(s), 'tags': TAGS,
             'fetched_at': s['pulled_at'],
             'source_check': {**override(LAYER_ID), 'checked_at': s['pulled_at'], 'changed_at': None}}
    entry['refresh'] = refresh_block(entry, prev, s['pulled_at'])
    return entry


def register() -> None:
    SPEC.register(catalog_entry, lambda s, _r2: SPEC.manifest_row(
        s, notes(s), version={'source_version': f"Agmarknet list of {s['pulled_at'][:10]}"}))
    index()


def index() -> None:
    """The files the site's filter, search and map list read, from this machine's copy of the layer."""
    import bake_filter_stats
    import bake_name_index
    import bake_place_index
    catalog = json.loads(pipeline.CATALOG_PATH.read_text())
    layer = next(x for x in catalog['layers'] if x['id'] == LAYER_ID)
    if not bake_filter_stats.bake_layer(layer, read=pipeline.local_copy(layer['parquet']['url'])):
        raise SystemExit('no filter counts: see the line above')
    bake_name_index.main(['bake', '--layers', LAYER_ID])
    bake_place_index.bake_extents(catalog)


if __name__ == '__main__':
    pipeline.run_cli(SPEC, {'fetch': lambda a: fetch(), 'bake': lambda a: bake(), 'register': lambda a: register()},
                     doc=__doc__)
