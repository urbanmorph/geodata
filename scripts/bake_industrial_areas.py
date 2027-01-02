#!/usr/bin/env python3
"""industrial_areas: India's industrial areas, parks, estates and special economic zones, checked with official lists.

Parks are from the India Industrial Land Bank (IILB) as shown on PM GatiShakti in March 2026, and zones from its SEZ
map. A park that the map shows only as a point gets an outline from its plots in the IILB (October 2026), and named
parks whose plots are there but which the map lacks are added. SEZs are looked up in the Commerce Ministry's lists.
A place that is still a point takes the outline of the same place where another entry or its own named plots have one.
Names, phone numbers and emails of park officers are left out, and so are account and payment fields.

  fetch     the two maps (the plots file is put in raw by hand: plot owners' columns were dropped when it was read)
  zones     read the two SEZ lists (raw/sez_*.pdf) into scripts/sez_lists_2026.csv (needs pdfplumber)
  bake, upload, register
"""
from __future__ import annotations

import difflib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_formats  # noqa: E402
import pipeline  # noqa: E402
import survey_layers as sl  # noqa: E402
from pipeline import log  # noqa: E402

LAYER_ID = 'industrial_areas'
WORK = pipeline.work_dir(LAYER_ID, 'INDUSTRIAL_AREAS_WORK')
RAW = WORK / 'raw'
RELEASE = 'https://github.com/ramSeraph/indian_industries/releases/download/general/'
PARKS, SEZ = RAW / 'GatiShakti_Industrial_Parks.parquet', RAW / 'GatiShakti_SEZ_Parks.parquet'
PLOTS = RAW / 'iilb_plots_min.parquet'
ZONES, ZONES_REVIEWED = HERE / 'sez_lists_2026.csv', HERE / 'sez_reviewed_matches.csv'
PIB = HERE / 'industrial_parks_2025-12.csv'
RUNNING = 'operational (list of 31 March 2026)'
NOTIFIED = 'notified, not operational (list of 31 December 2025)'
NOT_FOUND = 'not found in either list'
WORDS = {'operational': RUNNING, 'notified': NOTIFIED, 'not found': NOT_FOUND}      # sez_reviewed_matches.csv
OTHER = 'Other'
KINDS = {'Industrial Area': 'Industrial area', 'Industrial Park': 'Industrial park', 'Industrial Estate': 'Industrial estate',
         'Special Economic Zones': 'Special economic zone'}
# park officers, accounts, payments, paths on the portal's own server, and a row number GDAL takes for its own
LEFT_OUT = re.compile(r'^(adm_|mkt_|user|role|payment_|importid|upload_mode|tenant_file|lat_backup|lon_backup|url_enquir|'
                      r'date_latlon|updatedate_backup|shape_type|entry_status|minx|miny|maxx|maxy|plon|plat|__gid|geometry|'
                      r'bbox|OGC_FID)|_doc$')
SAME_NAME, SAME_DAY_NAME, SAME_PLACE = 0.85, 0.3, 0.5     # a zone notified there on the same day may be renamed
PLOTS_KM = 3                 # a park's plots further than this from its point are not its outline
NEW_KM = 1                   # plots nearer than this to a mapped park are taken as that park
GAP_M = 20                   # roads and drains up to twice this wide between plots are inside the park
METRES = "ST_Transform({}, 'EPSG:4326', 'EPSG:7755', always_xy := true)"
DEGREES = "ST_Transform({}, 'EPSG:7755', 'EPSG:4326', always_xy := true)"


# ── special economic zones ───────────────────────────────────────────────────

def first_date(text: str | None) -> tuple[int, int, int] | None:
    """The first date in a list's date column: 22nd June 2007, 11th Sep 2007/..., 22.6.2007."""
    t = (text or '').lower()
    if m := re.match(r'\s*(\d{1,2})[./-](\d{1,2})[./-](\d{4})', t):
        return int(m[3]), int(m[2]), int(m[1])
    months = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()
    m = re.match(r'\s*(\d{1,2})\s*(?:st|nd|rd|th)?\s*,?\s*([a-z]{3})[a-z]*\.?,?\s*(\d{4})', t)
    return (int(m[3]), months.index(m[2]) + 1, int(m[1])) if m and m[2] in months else None


def _alike(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


NOT_A_PLACE = frozenset("""village villages vill
    taluka taluk tal tehsil mandal district distt dist near and the new road plot plots no survey
    sector phase industrial area estate park midc gidc apiic special economic zone sez nagar in of
    andhra pradesh telangana tamil nadu
    karnataka kerala maharashtra gujarat haryana uttar madhya west bengal odisha orissa rajasthan punjab goa jharkhand""".split())


def names(text: str) -> list[str]:
    """A developer's present name and its former one: a zone keeps its place when its company is renamed."""
    now, *before = re.split(r'\(?\b(?:formerly|earlier|erstwhile|previously|now)\b', text or '', flags=re.I)
    return [n for n in (sl.words(t) for t in (now, *before)) if n]


def same_place(a: str, b: str) -> float:
    """The share of the shorter address's own place names that the longer one has too."""
    pa, pb = ({w for w in re.findall(r'[a-z]{4,}', t.lower()) if w not in NOT_A_PLACE} for t in (a, b))
    few, many = sorted((pa, pb), key=len)
    if not few:
        return float(pa == pb)
    return sum(any(_alike(w, x) >= 0.8 for x in many) for w in few) / len(few)


class ZoneLists:
    """The two lists. Each row is one zone, so it goes to one zone of the map only: the closest. The notified list has
    dates, so a renamed company's zone is found there first, then looked up in the operational list by its new name."""
    def __init__(self, rows: list[dict]):
        rows = [{**r, '_n': names(r['name']), '_d': first_date(r['date'])} for r in rows]
        self.notified = [r for r in rows if r['list'] == 'notified']
        self.operational = [r for r in rows if r['list'] == 'operational']

    @staticmethod
    def _scores(rows: list[dict], name: str, place: str, day: tuple | None) -> dict[int, float]:
        """{row number: how well it agrees} for the rows that can be this zone."""
        mine, out = names(name), {}
        for i, r in enumerate(rows):
            where = same_place(place, r['location'])
            if where < SAME_PLACE:
                continue
            alike = max((_alike(a, b) for a in mine for b in r['_n']), default=0)
            dated = day is not None and day == r['_d']
            if alike >= (SAME_DAY_NAME if dated else SAME_NAME):
                out[i] = alike + where + dated
        return out

    @staticmethod
    def _assign(scores: dict[str, dict[int, float]]) -> dict[str, int]:
        pairs = sorted(((-v, zone, row) for zone, s in scores.items() for row, v in s.items()))
        out, used = {}, set()
        for _, zone, row in pairs:
            if zone not in out and row not in used:
                out[zone] = row
                used.add(row)
        return out

    def statuses(self, zones: dict[str, tuple[str, str, str | None, str]],
                 by_hand: dict[str, str] | None = None) -> dict[str, str]:
        """{zone: status} for {zone: (name, location, date, state)}. by_hand: a person's reading, which wins."""
        by_hand = by_hand or {}
        listed = self._assign({z: {i: v for i, v in self._scores(self.notified, n, p, first_date(d)).items()
                                   if self.notified[i]['state'] == st} for z, (n, p, d, st) in zones.items()})
        runs = {}
        for z, (n, p, _, _) in zones.items():
            runs[z] = self._scores(self.operational, n, p, None)
            if z in listed:
                r = self.notified[listed[z]]
                for i, v in self._scores(self.operational, r['name'], r['location'], None).items():
                    runs[z][i] = max(v, runs[z].get(i, 0))
        self.running = self._assign({z: s for z, s in runs.items() if z not in by_hand})
        return {z: by_hand.get(z) or (RUNNING if z in self.running else NOTIFIED if z in listed else NOT_FOUND)
                for z in zones}


def zones() -> None:
    rows = []
    for _, r in sl.tables(RAW / 'sez_notified.pdf'):
        if len(r) == 8 and r[1].isdigit():
            rows.append(dict(list='notified', state=r[5], name=r[2], location=r[3], type=r[4], area_ha=r[6], date=r[7]))
    for _, r in sl.tables(RAW / 'sez_operational.pdf'):
        if len(r) == 6 and r[0].isdigit():
            rows.append(dict(list='operational', state='', name=r[2], location=r[3], type=r[4], area_ha='', date=''))
    sl.write_csv(ZONES, ['list', 'state', 'name', 'location', 'type', 'area_ha', 'date'], rows)


FAR_DEGREES = 0.5            # about 50 km: a park further than this from the state it is listed in is in the wrong place


def far_from_state(state: str, shape: str) -> str:
    """SQL: whether `shape` is far from the state named in `state` (table `states`: state_name, state_shape); NULL for
    an unknown name. Daman & Diu and Dadra & Nagar Haveli are one territory now, under a name that holds both."""

    def key(x: str) -> str:
        return f"regexp_replace(regexp_replace({x}, ' UT$', ''), '[^A-Z]', '', 'g')"
    return f"""(SELECT min(ST_Distance(x.state_shape, {shape})) > {FAR_DEGREES} FROM states x
        WHERE contains({key('upper(x.state_name)')}, {key(f'upper({state})')}))"""


# ── parks ────────────────────────────────────────────────────────────────────

def kind(park_type: str | None, name: str | None = None) -> str:
    """The source's own type; where it gives none of these, the kind that the place's name says."""
    said = re.search(r'industrial[ _]+(area|park|estate)\b', name or '', re.I)
    return KINDS.get(park_type or '') or (f'Industrial {said[1].lower()}' if said else OTHER)


def outlines(table: str) -> str:
    """One outline per park: its plots joined, with the roads between them closed."""
    joined = f"ST_Union_Agg(ST_MakeValid({METRES.format('geometry')}))"
    closed = f'ST_Simplify(ST_Buffer(ST_Buffer({joined}, {GAP_M}), -{GAP_M}), 1)'
    return f"""SELECT pid, st, min(nm) AS nm, count(*) AS plots, {DEGREES.format(closed)} AS g
        FROM {table} GROUP BY pid, st"""


def read_plots(con) -> None:
    """Tables `filled` (an outline for a park shown as a point) and `found` (a named park the map lacks)."""
    con.execute(f"""CREATE TABLE parks AS SELECT objectid, st_name, {METRES.format('geometry')} AS m,
        ST_Dimension(geometry) AS dim FROM '{PARKS}'""")
    con.execute(f"""CREATE TABLE plots AS SELECT ltrim(park_id, '0') AS pid, st_name AS st, nullif(trim(park_name), '') AS nm,
        geometry FROM '{PLOTS}' WHERE geometry IS NOT NULL AND park_id IS NOT NULL""")
    con.execute(f"""CREATE TABLE boxes AS SELECT pid, st, min(nm) AS nm, count(*) AS n,
        {METRES.format('ST_Envelope_Agg(geometry)')} AS m FROM plots GROUP BY pid, st""")
    con.execute("""CREATE TABLE point_parks AS SELECT p.pid, p.st FROM boxes p JOIN parks k
        ON k.objectid = p.pid AND k.st_name = p.st WHERE k.dim = 0""")
    con.execute(f"""CREATE TABLE new_parks AS SELECT b.pid, b.st FROM boxes b WHERE b.nm IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM parks k WHERE k.objectid = b.pid)
        AND NOT EXISTS (SELECT 1 FROM parks k WHERE ST_DWithin(b.m, k.m, {NEW_KM * 1000}))""")
    con.execute('CREATE TABLE pf AS SELECT p.* FROM plots p SEMI JOIN point_parks USING (pid, st)')
    con.execute('CREATE TABLE pn AS SELECT p.* FROM plots p SEMI JOIN new_parks USING (pid, st)')
    con.execute(f"""CREATE TABLE filled AS SELECT o.pid, o.st, o.plots, o.g FROM ({outlines('pf')}) o JOIN parks k
        ON k.objectid = o.pid AND k.st_name = o.st WHERE ST_Distance({METRES.format('o.g')}, k.m) <= {PLOTS_KM * 1000}""")
    con.execute(f"CREATE TABLE found AS {outlines('pn')}")


# ── a point whose place has an outline under another entry ───────────────────

NEAR_M = 1000                # a point further than this from an outline is another place
SAME_SITE = 0.85             # Vettampadi is Vettambadi
SMALLEST_HA = 1              # a smaller outline beside a point is a shed or a plot, not the estate
AREA_WITHIN = 2              # an outline over twice, or under half, the listed area is not the whole place
COMMON = frozenset('''ip industrial indl industrila industrail indusrial park area estate ia ie apiic private pvt limited ltd sez
    special economic zone sidco sipcot the formerly udl layout of and at midc gidc developers company phase stage'''.split())
TELLING = frozenset('expn exp extn expansion it emc msme an micro mip fpip'.split())    # words that part two neighbours
NUMBERS = {'i': '1', 'ii': '2', 'iii': '3', 'iv': '4', 'v': '5', 'ist': '1', '1st': '1', '2nd': '2', '3rd': '3', '4th': '4',
           '4h': '4'}


def site(name: str) -> tuple[str, list[str], set[str]]:
    """A place's own name, its phase or block numbers, and the words that tell it from a neighbour."""
    plain = re.sub(r'\(\s*formerly.*', '', (name or '').lower())
    found = [NUMBERS.get(w, w) for w in re.findall(r'[a-z]+|\d+(?:st|nd|rd|th|h)?', plain)]
    own = [w for w in found if len(w) > 1 and not w.isdigit() and w not in COMMON and w not in TELLING]
    return ''.join(own), sorted(w for w in found if w.isdigit() or len(w) == 1), TELLING & set(found)


def same_site(a: str, b: str, inside: bool) -> bool:
    (x, nx, tx), (y, ny, ty) = site(a), site(b)
    if inside:                                       # an auto nagar (AN) entered twice, once without the letters
        tx, ty = tx - {'an'}, ty - {'an'}
    return len(x) > 3 and nx == ny and tx == ty and _alike(x, y) >= SAME_SITE


AP_UNIT_HA = 4046.86         # Andhra Pradesh's areas under 0.5 fit its shapes as tens of thousands of acres


def hectares(sez_area: str | None, total_land: str | None, state: str | None = None) -> float | None:
    """The listed area. A zone's ends with the sum after its additions; a park's under 1 is in an unknown unit, but for
    Andhra Pradesh's."""
    found = re.findall(r'\d+(?:\.\d+)?', sez_area.split('=')[-1]) if sez_area else \
        re.findall(r'^\d+(?:\.\d+)?$', total_land or '')
    area = float(found[0]) if found else 0
    if state == 'ANDHRA PRADESH' and not sez_area and 0 < area < 0.5:
        return area * AP_UNIT_HA
    return area if area > 1 else None


def is_scrap(ha: float, known: float | None, plots: int, of: str | None) -> bool:
    """Whether an outline drawn from plots is only a small part of the place: it has under half the plots, and it does not
    cover half the listed area. A number of plots smaller than what is drawn is no count, so there the area decides."""
    total = int(float(of)) if re.fullmatch(r'\d+(\.\d+)?', of or '') else 0
    if total and total / AREA_WITHIN <= plots <= total:
        return False
    return ha < known / AREA_WITHIN if known else plots < total / AREA_WITHIN


def drop_scraps(con) -> int:
    """Put back the point of a place whose outline is a scrap. A named park known by its plots alone has no other shape."""
    rows = con.execute(f"""SELECT n, ST_Area_Spheroid(geometry) / 1e4, sez_area_ha, total_land, st_name, plots_joined, totalplots
        FROM places WHERE boundary_from = '{FROM_PLOTS}' AND spot IS NOT NULL""").fetchall()
    bad = [n for n, ha, sez, land, st, plots, of in rows if is_scrap(ha, hectares(sez, land, st), plots, of)]
    con.execute(f"""UPDATE places SET geometry = spot, boundary_from = '{POINT}', plots_joined = NULL
        WHERE n IN (SELECT unnest(?::BIGINT[]))""", [bad])
    return len(bad)


def area_fits(ha: float, known: float | None) -> bool:
    return known is None or 1 / AREA_WITHIN <= ha / known <= AREA_WITHIN


def choose(near: list[dict]) -> dict:
    """{point: outline}, the best first. An outline goes to one place of a known area only: the closest to that area."""
    def worse(r):
        off = abs(r['ha'] / r['known'] - 1) if r['known'] else 1
        return r['m'] > 0, off, r['m'], str(r['point']), str(r['outline'])
    out, sized = {}, set()
    for r in sorted((r for r in near if r['m'] <= NEAR_M and area_fits(r['ha'], r['known'])
                     and (r['m'] == 0 or r['ha'] >= SMALLEST_HA) and same_site(r['name'], r['other'], r['m'] == 0)), key=worse):
        if r['point'] in out or (r['known'] and r['outline'] in sized):
            continue
        out[r['point']] = r['outline']
        if r['known']:
            sized.add(r['outline'])
    return out


def borrow_outlines(con) -> int:
    """Give the points of `places` the outline of the same place: another entry's, or one around its own named plots."""
    con.execute(f"""CREATE TABLE points AS SELECT n, park_name, sez_area_ha, total_land, {METRES.format('geometry')} AS m
        FROM places WHERE boundary_from = '{POINT}'""")
    con.execute(f"""CREATE TABLE near_plots AS SELECT p.* FROM plots p SEMI JOIN (SELECT DISTINCT b.pid, b.st FROM boxes b
        JOIN points k ON ST_DWithin(b.m, k.m, {NEAR_M}) WHERE b.nm IS NOT NULL AND b.pid IS NOT NULL) USING (pid, st)""")
    con.execute(f"""CREATE TABLE shapes AS
        SELECT 'e' || n AS k, park_name AS nm, geometry AS g, {METRES.format('geometry')} AS m, '{SAME_ENTRY}' AS src,
            NULL::BIGINT AS plots FROM places WHERE ST_Dimension(geometry) = 2
        UNION ALL SELECT 'p' || pid || st, nm, g, {METRES.format('g')}, '{FROM_PLOTS}', plots FROM ({outlines('near_plots')})""")
    got = con.execute(f"""SELECT p.n, p.park_name, s.k, s.nm, ST_Distance(p.m, s.m), ST_Area(s.m) / 1e4, p.sez_area_ha,
        p.total_land FROM points p JOIN shapes s ON ST_DWithin(p.m, s.m, {NEAR_M})
        WHERE p.park_name IS NOT NULL AND s.nm IS NOT NULL""").fetchall()
    pairs = choose([dict(point=n, name=a, outline=k, other=o, m=d, ha=ha, known=hectares(sa, tl))
                    for n, a, k, o, d, ha, sa, tl in got])
    pipeline.write_json(WORK / 'borrowed.json', [{'n': n, 'k': k} for n, k in pairs.items()])
    con.execute(f"""UPDATE places SET geometry = s.g, boundary_from = s.src, plots_joined = s.plots
        FROM read_json('{WORK / 'borrowed.json'}', format = 'array', columns = {{n: 'BIGINT', k: 'VARCHAR'}}) b
        JOIN shapes s USING (k) WHERE places.n = b.n""")
    return len(pairs)


ON_MAP = 'the map (PM GatiShakti)'
SAME_ENTRY = 'another entry for the same place'
FROM_PLOTS = 'its plots (India Industrial Land Bank, October 2026)'
POINT = 'none: a point only'
PLACED, MISPLACED = 'in or near its state', 'far from its state: the source has the place or the state wrong'


def bake() -> dict:
    con = pipeline.make_con(temp_dir=WORK / 'tmp', memory_limit='8GB')
    read_plots(con)
    shapes = bake_formats.fetch_layer_file(pipeline.CATALOG_PATH, 'lgd_states', 'parquet', RAW / 'lgd_states.parquet')
    con.execute(f"""CREATE TABLE states AS SELECT STNAME AS state_name, ST_SetCRS(geometry, 'OGC:CRS84') AS state_shape
        FROM '{shapes}'""")
    con.create_function('kind_of', kind, ['VARCHAR', 'VARCHAR'], 'VARCHAR', null_handling='special')
    on_map = {g: (n, p, d, st) for g, n, p, d, st in con.execute(
        f"SELECT gid, name, location, date, state_code FROM '{SEZ}'").fetchall()}
    by_hand = {r['gid']: WORDS[r['status']] for r in sl.read_csv(ZONES_REVIEWED)}
    said = [{'gid': g, 'sez_status': v} for g, v in ZoneLists(sl.read_csv(ZONES)).statuses(on_map, by_hand).items()]
    pipeline.write_json(WORK / 'zones.json', said)
    keep = [c for c in sl.columns_of(con, f"(SELECT * FROM '{PARKS}')") if not LEFT_OUT.search(c)]
    con.execute(f"""CREATE TABLE places AS
        SELECT kind_of(k.park_type, k.park_name) AS kind, {', '.join(f'k."{c}"' for c in keep if c != 'project_ur')},
               CASE WHEN NOT regexp_matches(k.project_ur, '{sl.EMAIL}') THEN k.project_ur END AS project_ur,
               NULL::VARCHAR AS sez_status,
               CASE WHEN f.g IS NOT NULL THEN '{FROM_PLOTS}' WHEN ST_Dimension(k.geometry) = 0 THEN '{POINT}'
                    ELSE '{ON_MAP}' END AS boundary_from, f.plots AS plots_joined,
               'India Industrial Land Bank, on PM GatiShakti' AS listed_by,
               coalesce(f.g, CASE WHEN ST_Dimension(k.geometry) = 2
                   THEN ST_CollectionExtract(ST_MakeValid(k.geometry), 3) ELSE k.geometry END) AS geometry,
               CASE WHEN ST_Dimension(k.geometry) = 0 THEN k.geometry END AS spot
        FROM '{PARKS}' k LEFT JOIN filled f ON f.pid = k.objectid AND f.st = k.st_name AND ST_Dimension(k.geometry) = 0
        UNION ALL BY NAME
        SELECT kind_of(NULL, nm) AS kind, pid AS objectid, st AS st_name, nm AS park_name, '{FROM_PLOTS}' AS boundary_from,
               plots AS plots_joined, 'India Industrial Land Bank, plots only' AS listed_by, g AS geometry FROM found
        UNION ALL BY NAME
        SELECT 'Special economic zone' AS kind, z.id, upper(z.state) AS st_name, z.dname AS dist_name, z.name AS park_name,
               'Special Economic Zones' AS park_type, z.type_sez AS sector, z.location, z.area_h AS sez_area_ha,
               z.date AS sez_notified, z.category AS sez_owner_type, s.sez_status, '{POINT}' AS boundary_from,
               'Ministry of Commerce, on PM GatiShakti' AS listed_by, z.geometry, z.geometry AS spot
        FROM '{SEZ}' z JOIN read_json('{WORK / 'zones.json'}', format = 'array',
             columns = {{gid: 'VARCHAR', sez_status: 'VARCHAR'}}) s USING (gid)""")
    con.execute('CREATE SEQUENCE nth')
    con.execute("ALTER TABLE places ADD COLUMN n BIGINT DEFAULT nextval('nth')")
    scraps = drop_scraps(con)
    borrowed = borrow_outlines(con)
    log(f'{scraps} outlines cover only a part of their place, and {drop_scraps(con)} of the borrowed ones: points again')
    con.execute(f"""CREATE TABLE areas AS SELECT * EXCLUDE (geometry, n, spot), CASE {far_from_state('st_name', 'geometry')}
        WHEN true THEN '{MISPLACED}' WHEN false THEN '{PLACED}' END AS place_check, geometry FROM places""")
    con.execute(f"""DELETE FROM areas WHERE place_check = '{MISPLACED}'
        AND listed_by = 'India Industrial Land Bank, plots only'""")      # a park we add must at least be in its state

    def tally(column: str, where: str = 'true') -> dict:
        return dict(con.execute(f'SELECT {column}, count(*) FROM areas WHERE {where} GROUP BY 1 ORDER BY 2 DESC').fetchall())

    return sl.publish(con, 'areas', SPEC, TILE_FIELDS, {
        'pulled_at': sl.CHECKED, 'kinds': tally('kind'), 'listed_by': tally('listed_by'), 'boundary': tally('boundary_from'),
        'borrowed': borrowed,
        'zones': tally('sez_status', 'sez_status IS NOT NULL'),
        'misplaced': tally('place_check').get(MISPLACED, 0),
        'parks_2025': sum(int(r['parks']) for r in sl.read_csv(PIB)),
        'same_shape': con.execute(f"""SELECT coalesce(sum(n - 1), 0)::INT FROM (SELECT count(*) AS n FROM areas
            WHERE ST_Dimension(geometry) = 2 AND boundary_from <> '{SAME_ENTRY}'
            GROUP BY ST_AsWKB(geometry))""").fetchone()[0]}, WORK, max_zoom=13)


# ── register ─────────────────────────────────────────────────────────────────

SPEC = pipeline.LayerSpec(
    LAYER_ID, 'Industrial areas and SEZs', 'areas',
    "India's industrial areas, parks and estates, and its special economic zones, with boundaries where there are any.",
    'economy', 'PM GatiShakti (DPIIT) and India Industrial Land Bank', 'CC0-1.0',
    {'name': 'DPIIT, India Industrial Land Bank and PM GatiShakti', 'url': 'https://iis.ncog.gov.in/parks'},
    'Industrial_Areas', 'economy/industrial-areas',
    ['industrial area', 'industrial areas', 'industrial park', 'industrial estate', 'SEZ', 'special economic zone',
     'GIDC', 'MIDC', 'APIIC', 'SIDCUL', 'RIICO', 'KIADB', 'SIPCOT', 'UPSIDA', 'IILB', 'industrial land',
     'factory', 'factories', 'industry', 'textile park', 'IT park', 'GatiShakti'],
    source_url=f'{RELEASE}{PARKS.name}', source_org='DPIIT (India Industrial Land Bank) and Ministry of Commerce',
    as_built=True)
TILE_FIELDS = ['park_name', 'kind', 'st_name', 'dist_name', 'sector', 'park_type', 'total_land', 'totalplots', 'sez_area_ha',
               'sez_notified', 'sez_status', 'boundary_from', 'place_check', 'listed_by']
COLOURS = {'column': 'kind', 'label': 'Kind', 'classes': [
    {'value': 'Industrial area', 'color': '#F28C28'}, {'value': 'Industrial park', 'color': '#12804A'},
    {'value': 'Industrial estate', 'color': '#2B6CB0'}, {'value': 'Special economic zone', 'color': '#B0479E'},
    {'value': OTHER, 'color': '#6B7280'}]}


def notes(s: dict) -> str:
    z, parks, zoned, found = s['zones'], *(s['listed_by'][k] for k in (
        'India Industrial Land Bank, on PM GatiShakti', 'Ministry of Commerce, on PM GatiShakti',
        'India Industrial Land Bank, plots only'))
    return (f"{parks:,} industrial areas, parks and estates from the India Industrial Land Bank and {zoned:,} special economic "
            'zones, as shown on PM GatiShakti and collected by ramSeraph (DataMeet) in March 2026. '
            f"We checked them with newer papers. The government counted {s['parks_2025']:,} parks on 23 December 2025, so this "
            f"layer still lacks some. {s['boundary'].get(FROM_PLOTS, 0):,} outlines are drawn by us around the plots the Land "
            f"Bank showed in October 2026: {found:,} of these are named parks that were not on the map, and the rest were only "
            f"points. {s['boundary'].get(SAME_ENTRY, 0):,} more points took the outline that another entry "
            f"has for the same place: "
            'the name had to agree, and the area too where it is listed. '
            f"{s['boundary'].get(POINT, 0):,} places are still points with no boundary (boundary_from). "
            "Zones were looked up in the Commerce Ministry's "
            f"lists of notified zones (31 December 2025) and operational zones (31 March 2026): "
            f"{z.get(RUNNING, 0):,} are operational, "
            f"{z.get(NOTIFIED, 0):,} are notified but not in the operational list, and {z.get(NOT_FOUND, 0):,} were not found "
            'in either (sez_status). Some zones notified since 2024 are not on the map. '
            'A zone can also be here as a park of the Land Bank. '
            f"{s['misplaced']:,} places are far from the state they are listed in, so the source has the place or the "
            'state wrong (place_check). '
            f"{s['same_shape']:,} parks repeat the shape of another park, as the source has them. total_land is as the states "
            'filled it in: mostly hectares, and 0 where nothing was filled in. For Andhra Pradesh the values under 0.5 fit the '
            'shapes only as tens of thousands of acres (0.01 is about 40 hectares). Where the plots cover under half of a '
            'place, we left it as a point. Officers\' names, phone numbers and emails in '
            'the source are left out.')


if __name__ == '__main__':
    pipeline.run_cli(SPEC, {
        'fetch': lambda a: [pipeline.download(RELEASE + p.name, p) for p in (PARKS, SEZ)], 'zones': lambda a: zones(),
        'bake': lambda a: bake(),
        'register': lambda a: sl.register(SPEC, notes, COLOURS,
                                          'March 2026; plots October 2026; SEZ lists December 2025, March 2026')}, doc=__doc__)
