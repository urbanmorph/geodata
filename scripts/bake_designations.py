#!/usr/bin/env python3
"""
Bake layers from official lists that name places (districts, villages, cities) rather than draw them:
the government's own list, matched to LGD and ULB boundaries we already have. Like the Scheduled Areas
layers, each listed place is a row; a place with no boundary found is kept as a row without geometry
(mapped = false, why_unmapped says why), so the layer holds the whole list.

    aspirational_districts  NITI Aayog's 112 Aspirational Districts (2018)            data.gov.in, GODL
    bbbp_districts          Beti Bachao Beti Padhao districts, phases 1 to 3 (405)    data.gov.in, GODL
    smart_cities            The 100 Smart Cities, with central funds and projects       data.gov.in, GODL
    hriday_cities           The 12 HRIDAY heritage cities, with funds                   data.gov.in, GODL
    lwe_districts           Left Wing Extremism affected districts, April 2025 (18)    PIB, Ministry of Home Affairs
    ncr_districts           National Capital Region constituent districts (2018)       NCR Planning Board
    vibrant_village_blocks  Vibrant Villages Programme, phase 1: the blocks of its 583 villages  JJM report

A district is drawn as it stood when the list was made: today's LGD district when it is unchanged, or,
where it has been split since (designations_draw.json), the tehsils it held. Rows say what they are
drawn as (drawn_as).

Usage:
    python3 -u scripts/bake_designations.py fetch      # each source, cached in data/raw/designations/
    python3 -u scripts/bake_designations.py bake       # local files in data/designations/out/
    python3 -u scripts/bake_designations.py upload     # every format to R2 (new keys; md5-skipped)
    python3 -u scripts/bake_designations.py register   # patch catalog.json + manifest from the summary
"""
from __future__ import annotations

import csv
import html
import http.cookiejar
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
MANIFEST = HERE / 'external-ingested.json'
RAW = ROOT / 'data' / 'raw' / 'designations'
OUT = ROOT / 'data' / 'designations' / 'out'
LISTS = HERE / 'designations'                 # the two short lists read from a statement or a web page
DRAW = HERE / 'designations_draw.json'        # how a changed or renamed place is drawn
EXT = {'parquet': 'parquet', 'geojson': 'geojson', 'kml': 'kml', 'shapefile': 'shp.zip', 'pmtiles': 'pmtiles'}
R2_PREFIX = 'boundaries/designations'

DATAGOV = {'aspirational_districts': ['6a5f780a-2b94-43ac-bbb6-a684eaa15b74'],
           'bbbp_districts': ['6fcd952f-b5dc-409a-8d0b-2bf422e2dfd8', '7938ec47-e3dd-4cc0-a08b-b8527098631a',
                              'd8e34a10-4334-44ce-b0c1-69de5cd92f08'],
           'smart_cities': ['8da830f7-de69-4fe5-8265-d7a4651a3763'],
           'hriday_cities': ['21b7ad57-ec17-45c4-b8f6-8defbc3faf45']}
PDFS = {'filariasis_districts': ('lf_2024', 'https://ncvbdc.mohfw.gov.in/Doc/LF-endemic-districts-July-2024.pdf'),
        'je_districts': ('je_nppcja', 'https://ncvbdc.mohfw.gov.in/Doc/JE-AES-Prevention-Control(NPPCJA).pdf'),
        # DPIIT's V32 list (19 Aug 2025), as an Indian mission republishes it; Invest India's copy refuses scripts.
        'odop_districts': ('odop_2025', 'https://www.indianembassyalgiers.gov.in/content/odop_product_list-Aug-2025.pdf')}
JJM_VVP = 'https://ejalshakti.gov.in/JJM/JJMReports/pr_area/rpt_pr_area_vibrant_village.aspx'
JJM_BUTTON = 'ctl00$CPHPage$btnDownload'
# Cities are points from Wikidata: SBM has no boundary for about 40 of them (Pune, Kochi, Varanasi, Guwahati).
CITY_LAYERS = ('smart_cities', 'hriday_cities')
GEO_LAYERS = ('lgd_districts', 'lgd_blocks', 'sbm_ulbs', 'soi_districts')
# The district boundaries a list is drawn on: lists from 2015 to 2018 on Survey of India's districts of about
# 2020 (before the 2021 to 2023 splits in Andhra Pradesh, Sikkim, Rajasthan, Chhattisgarh and Assam), falling
# back to today's LGD districts; a current list on today's LGD districts.
ERA = {'aspirational_districts': 'soi', 'bbbp_districts': 'soi', 'ncr_districts': 'soi', 'lwe_districts': 'lgd',
       'odop_districts': 'lgd', 'filariasis_districts': 'soi', 'je_districts': 'soi'}
SOI_DRAWN = ' (Survey of India district, about 2020)'


# ── names ────────────────────────────────────────────────────────────────────

def name_key(name: str) -> str:
    """A place name compared loosely: case, spaces, dots, hyphens and a trailing '(5)' count ignored."""
    s = unicodedata.normalize('NFKD', re.sub(r'\(\s*\d+\s*\)', '', str(name or '')))
    s = ''.join(c for c in s if not unicodedata.combining(c)).lower().replace('&', 'and')
    return re.sub(r'[^a-z0-9]', '', s)


def state_of(listed: str) -> str:
    """The state as the list names it, without the '(7)' count some tables add."""
    return re.sub(r'\s*\(\s*\d+\s*\)\s*$', '', str(listed or '')).strip()


STATE_ALIASES = {'telengana': 'telangana', 'andamanandnicobar': 'andamanandnicobarislands',
                 'delhi': 'nctofdelhi', 'nctdelhi': 'nctofdelhi',
                 'jandk': 'jammuandkashmir', 'orissa': 'odisha', 'pondicherry': 'puducherry',
                 'dadraandnagarhaveli': 'dadraandnagarhavelianddamananddiu',
                 'damananddiu': 'dadraandnagarhavelianddamananddiu',
                 'dadraandnagarhavelidamananddiu': 'dadraandnagarhavelianddamananddiu',
                 'thedadraandnagarhavelianddamananddiu': 'dadraandnagarhavelianddamananddiu',
                 'dadranagarhavelidamananddiu': 'dadraandnagarhavelianddamananddiu'}


def state_key(name: str) -> str:
    k = re.sub(r'^(utof|the)', '', name_key(state_of(name))).replace('maharastra', 'maharashtra')
    return STATE_ALIASES.get(k, k)


# ── fetch ────────────────────────────────────────────────────────────────────

def fetch_datagov(layer_id: str, refresh: bool = False) -> Path:
    out = RAW / f'{layer_id}.json'
    if out.exists() and not refresh:
        return out
    key = pipeline.datagov_api_key()
    tables = []
    for uid in DATAGOV[layer_id]:
        a = pipeline.datagov_get(uid, key, limit=1000)
        if int(a.get('total') or 0) != len(a.get('records') or []):
            raise ValueError(f'{layer_id}: {uid} has {a.get("total")} rows but {len(a.get("records") or [])} came')
        tables.append({'uuid': uid, 'title': a.get('title'), 'fields': a.get('field'), 'records': a['records']})
    pipeline.write_json(out, tables)
    return out


def fetch_jjm(refresh: bool = False) -> Path:
    """The Jal Jeevan Mission Vibrant Villages report's own 'download' CSV (an ASP.NET postback)."""
    out = RAW / 'vibrant_villages.csv'
    if out.exists() and not refresh:
        return out
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [('User-Agent', 'Mozilla/5.0')]
    page = op.open(JJM_VVP, timeout=90).read().decode('utf8', 'ignore')
    form = {m.group(1): html.unescape(m.group(2)) for m in
            re.finditer(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page)}
    for m in re.finditer(r'<select name="([^"]+)".*?<option[^>]*value="([^"]*)"', page, re.S):
        form[m.group(1)] = m.group(2)
    form.update({'__EVENTTARGET': JJM_BUTTON, '__EVENTARGUMENT': ''})
    body = op.open(JJM_VVP, data=urllib.parse.urlencode(form).encode(), timeout=180).read()
    if not body.lstrip().startswith(b'SerialNo,'):
        raise ValueError('the JJM report did not return its CSV')
    pipeline.write_atomic(out, body)
    return out


def fetch_pdf(layer_id: str, refresh: bool = False) -> Path:
    """A source PDF and its text (pdftotext -layout), cached in RAW."""
    name, url = PDFS[layer_id]
    pdf, txt = RAW / f'{name}.pdf', RAW / f'{name}.txt'
    if refresh or not pdf.exists():
        pipeline.download(url, pdf, headers={'User-Agent': 'Mozilla/5.0'})
    if refresh or not txt.exists():
        pipeline.run(['pdftotext', '-layout', str(pdf), str(txt)], timeout=120)
    return txt


def fetch(refresh: bool = False) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for layer_id in PDFS:
        pipeline.log(f'{layer_id}: {fetch_pdf(layer_id, refresh)}')
    for layer_id in DATAGOV:
        pipeline.log(f'{layer_id}: {fetch_datagov(layer_id, refresh)}')
    pipeline.log(f'vibrant_villages: {fetch_jjm(refresh)}')
    pipeline.log(f'city points: {fetch_city_points(refresh)}')
    import bake_formats
    for layer in GEO_LAYERS:
        dest = RAW / 'geo' / f'{layer}.parquet'
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or refresh:
            bake_formats.fetch_layer_file(CATALOG, layer, 'parquet', dest)


# ── the lists, as rows ───────────────────────────────────────────────────────

def _field(rec: dict, *starts: str) -> str:
    """A data.gov.in record's value by the start of its field key (keys carry the column title)."""
    for k, v in rec.items():
        if any(k.lstrip('_').startswith(s) for s in starts):
            return '' if v is None else str(v).strip()
    raise KeyError(f'no field starting {starts} in {list(rec)}')


def is_total(rec: dict) -> bool:
    return any(re.fullmatch(r'\s*(grand\s+)?total\s*', str(v or ''), re.I) for v in rec.values())


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


BBBP_PHASES = [('1', '2015-16'), ('2', '2016-17'), ('3', '2018-19')]


def listed_rows(layer_id: str, raw: dict) -> list[dict]:
    """The list as published, one dict per listed place (state, name and the list's own columns)."""
    if layer_id == 'aspirational_districts':
        return [{'state': _field(r, 'state'), 'district': _field(r, 'district')}
                for r in raw[0]['records'] if not is_total(r)]
    if layer_id == 'bbbp_districts':
        return [{'state': state_of(_field(r, 'name_of_state')), 'district': _field(r, 'name_of_districts'),
                 'phase': phase, 'year': year}
                for t, (phase, year) in zip(raw, BBBP_PHASES) for r in t['records'] if not is_total(r)]
    if layer_id == 'smart_cities':
        out = []
        for r in raw[0]['records']:
            city = _field(r, 'city_name')
            if is_total(r) or not city or city.startswith('Non-Selected'):
                continue
            num = {k: v for k, v in r.items() if k not in ('sl__no_', 'city_name', 'state_ut')}
            # The table lists Sultanpur Lodhi (Punjab) after the 100 cities, with its state cell left as its name.
            extra = not str(r.get('sl__no_', '')).strip().isdigit()   # its row number cell holds its name too
            out.append({'state': 'Punjab' if extra else _field(r, 'state_ut'), 'city': city,
                        'listed_as': f'{city} (funded outside the 100 cities)' if extra else city, **num})
        return out
    if layer_id == 'hriday_cities':
        out = []
        for r in raw[0]['records']:
            city = re.sub(r'\s*\(.*\)\s*$', '', _field(r, 'name_of_the_city'))
            if is_total(r) or not city:
                continue
            num = {k: v for k, v in r.items() if k.startswith('funds')}
            out.append({'state': _field(r, 'state'), 'city': city, **num})
        return out
    if layer_id in ('lwe_districts', 'ncr_districts'):
        return raw
    raise KeyError(layer_id)


ODOP_COLS = ['sno', 'state', 'district', 'product', 'category', 'sector']
ODOP_CATS = ('Primary', 'Secondary', 'Tertiary', 'Others')
# Districts whose long name runs into the product with a single space in the PDF's text.
ODOP_LONG_DISTRICTS = ('Manendragarh- Chirmiri- Bharatpur', 'Manpur-Mohla- Ambagad Chowki',
                       'Purba Medinipur (East Medinipur)')


def _cells(line: str) -> list[tuple[int, str]]:
    """A text line's cells (runs separated by two or more spaces), with the column each starts at."""
    return [(m.start(), m.group()) for m in re.finditer(r'\S+(?: \S+)*', line)]


def parse_odop(text: str) -> list[dict]:
    """DPIIT's product table: one dict per numbered product. A long state, district or product wraps onto the
    lines above and below its row (as many below as above); each piece goes to the column it sits under. The
    table of districts still awaiting a product, at the end, is left out."""
    lines = text.splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.strip().startswith('S. No.'))
    starts: list[int] = []           # where each of the six columns starts, from the last full row
    rows: list[dict] = []
    above: list[list[tuple[int, str]]] = []
    below = 0                        # continuation lines still owed to the last row

    def column(x: int) -> int:
        return min(range(1, 6), key=lambda c: abs(starts[c] - x))

    def add(row: dict, cells: list[tuple[int, str]]) -> None:
        for x, t in cells:
            k = ODOP_COLS[column(x)]
            row[k] = f'{row[k]} {t}'.strip()

    for ln in lines[head + 1:]:
        if 'Product Awaited For' in ln:
            break
        if not ln.strip() or ln.strip().startswith(('S. No.', 'V32 - ODOP')):
            continue
        cells = _cells(ln)
        m = re.match(r'^(\d+)(?: (.*))?$', cells[0][1])
        if not m:
            if below and rows:
                add(rows[-1], cells)
                below -= 1
            else:
                above.append(cells)
            continue
        if m.group(2):            # the number and the state with one space between
            cells = [(cells[0][0], m.group(1)), (cells[0][0] + len(m.group(1)) + 1, m.group(2))] + cells[1:]
        if len(cells) == 5 and cells[3][1].rsplit(' ', 1)[-1] in ODOP_CATS and cells[3][1] not in ODOP_CATS:
            x, t = cells[3]       # product and category run together
            prod, cat = t.rsplit(' ', 1)
            cells = cells[:3] + [(x, prod), (x + len(prod) + 1, cat)] + cells[4:]
        if len(cells) == 6:
            starts = [x for x, _ in cells]
        row = dict.fromkeys(ODOP_COLS, '')
        row['sno'] = m.group(1)
        if len(cells) == 6:
            row.update(zip(ODOP_COLS[1:], [t for _, t in cells[1:]]))
        else:
            add(row, cells[1:])
        for c in above:
            add(row, c)
        below = len(above)
        above = []
        rows.append(row)
    for r in rows:
        if not r['product']:
            long = next((n for n in ODOP_LONG_DISTRICTS if r['district'].startswith(n + ' ')), None)
            if not long:
                raise ValueError(f"ODOP row {r['sno']}: no product found ({r['district']!r})")
            r['district'], r['product'] = long, r['district'][len(long) + 1:]
        if r['category'] not in ODOP_CATS or not r['state'] or not r['district']:
            raise ValueError(f'ODOP row not understood: {r}')
    return rows


def odop_districts(products: list[dict]) -> list[dict]:
    """One row per district: its products by category (several joined with '; ') and its sectors."""
    out: dict[tuple, dict] = {}
    for p in products:
        r = out.setdefault((p['state'], p['district']), {
            'state': p['state'], 'district': p['district'], 'products': 0,
            **{c.lower(): [] for c in ODOP_CATS}, 'sectors': []})
        r['products'] += 1
        r[p['category'].lower()].append(p['product'])
        if p['sector'] not in r['sectors']:
            r['sectors'].append(p['sector'])
    return [{**r, **{k: '; '.join(r[k]) for k in [c.lower() for c in ODOP_CATS] + ['sectors']}}
            for r in out.values()]


def parse_lf(text: str) -> list[dict]:
    """NCVBDC's filariasis table: 'S.No  State  District' rows (a long state name may follow the number
    after one space)."""
    return [{'state': m.group(1), 'district': m.group(2)}
            for m in (re.match(r'^\s*\d+\s+(.+?)\s{2,}(.+?)\s*$', ln) for ln in text.splitlines()) if m]


def load_listed(layer_id: str) -> list[dict]:
    if layer_id in DATAGOV:
        return listed_rows(layer_id, json.loads((RAW / f'{layer_id}.json').read_text()))
    if layer_id == 'vibrant_village_blocks':
        return vvp_blocks(read_csv(RAW / 'vibrant_villages.csv'))
    if layer_id == 'filariasis_districts':
        return parse_lf((RAW / 'lf_2024.txt').read_text())
    if layer_id == 'odop_districts':
        return odop_districts(parse_odop((RAW / 'odop_2025.txt').read_text()))
    return read_csv(LISTS / f'{layer_id}.csv')


# ── city points (Wikidata, CC0) ──────────────────────────────────────────────

WIKIDATA = 'https://query.wikidata.org/sparql'
WD_CACHE = RAW / 'wikidata_cities.json'      # 'state|name' or 'qid|Q..' -> the items found (raw answers)
WD_UA = 'bharatlas-bake/1.0 (https://bharatlas.com)'
WD_STATES = {'Daman and Diu': 'Dadra and Nagar Haveli and Daman and Diu',
             'Dadra and Nagar Haveli': 'Dadra and Nagar Haveli and Daman and Diu'}
# A settlement (Q486972 or a subclass) in India with coordinates, named so (label or alias), inside the state.
WD_BY_NAME = '''SELECT DISTINCT ?item ?itemLabel ?coord ?pop WHERE {
  { ?item rdfs:label "%(name)s"@en } UNION { ?item skos:altLabel "%(name)s"@en }
  ?item wdt:P17 wd:Q668; wdt:P625 ?coord; wdt:P31/wdt:P279* wd:Q486972; wdt:P131+ ?st.
  ?st rdfs:label "%(state)s"@en .
  OPTIONAL { ?item wdt:P1082 ?pop }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
} LIMIT 50'''
WD_BY_QID = '''SELECT ?item ?itemLabel ?coord ?pop WHERE {
  VALUES ?item { wd:%(qid)s } ?item wdt:P625 ?coord. OPTIONAL { ?item wdt:P1082 ?pop }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}'''
POINT = re.compile(r'Point\(([-0-9.]+) ([-0-9.]+)\)')


def wikidata_state(state: str) -> str:
    return WD_STATES.get(state_of(state), state_of(state))


def wikidata_query(sparql: str) -> list[dict]:
    url = WIKIDATA + '?' + urllib.parse.urlencode({'query': sparql, 'format': 'json'})
    req = urllib.request.Request(url, headers={'User-Agent': WD_UA})
    body = pipeline.with_retries(lambda: urllib.request.urlopen(req, timeout=90).read())
    out = []
    for b in json.loads(body)['results']['bindings']:
        m = POINT.match(b['coord']['value'])
        if m:
            pop = b.get('pop', {}).get('value')
            out.append({'qid': b['item']['value'].rsplit('/', 1)[1], 'label': b['itemLabel']['value'],
                        'lon': float(m.group(1)), 'lat': float(m.group(2)), 'pop': float(pop) if pop else None})
    return out


def city_lookups(listed: list[dict], rules: dict, layer_id: str) -> list[tuple[str, str]]:
    """The (cache key, SPARQL) each listed city needs: its rule's item or other name, else its own name."""
    out = []
    for r in listed:
        rule = rule_for(rules, layer_id, r['state'], r['city']) or {}
        if 'ulb_point' in rule:   # Wikidata's point is wrong: a point inside the city's SBM boundary
            out.append((f"ulb|{rule['ulb_point']}", None))
        elif 'qid' in rule:
            out.append((f"qid|{rule['qid']}", WD_BY_QID % {'qid': rule['qid']}))
        elif 'unmapped' not in rule:
            name = rule.get('search', r['city'])
            out.append((f"{state_of(r['state'])}|{name}",
                        WD_BY_NAME % {'name': name.replace('"', ''), 'state': wikidata_state(r['state'])}))
    return out


def fetch_city_points(refresh: bool = False) -> Path:
    """Each city's Wikidata items, saved after every answer (a stopped run continues; a rerun asks nothing)."""
    cache = json.loads(WD_CACHE.read_text()) if WD_CACHE.exists() and not refresh else {}
    rules = json.loads(DRAW.read_text())
    for layer_id in CITY_LAYERS:
        for key, sparql in city_lookups(load_listed(layer_id), rules, layer_id):
            if key not in cache:
                cache[key] = ulb_point(key.split('|', 1)[1]) if sparql is None else wikidata_query(sparql)
                pipeline.write_json(WD_CACHE, cache)
                pipeline.log(f'  {key}: {len(cache[key])} found')
    return WD_CACHE


def ulb_point(name: str) -> list[dict]:
    """A point inside the one SBM urban local body of this exact name."""
    con = pipeline.make_con()
    con.execute('LOAD spatial')
    hits = con.execute(f"SELECT objectid, ST_X(p), ST_Y(p) FROM (SELECT objectid, ST_PointOnSurface(geometry) p "
                       f"FROM '{RAW}/geo/sbm_ulbs.parquet' WHERE ulbnm = ?)", [name]).fetchall()
    if len(hits) != 1:
        raise ValueError(f'designations_draw.json: ULB {name!r} matches {len(hits)}')
    oid, lon, lat = hits[0]
    return [{'qid': f'ulb{oid}', 'label': name.title(), 'lon': lon, 'lat': lat, 'pop': None}]


def choose_point(found: list[dict]) -> dict | None:
    """One point for a city: its single item, or the most populous of several (of says how many)."""
    if not found:
        return None
    items: dict[str, dict] = {}
    for f in found:
        items.setdefault(f['qid'], f)
    best = max(items.values(), key=lambda f: (f['pop'] or 0, -int(re.sub(r'\D', '', f['qid']) or 0)))
    return {**best, 'of': len(items)}


def draw_city(row: dict, cache: dict, rules: dict, layer_id: str) -> dict:
    rule = rule_for(rules, layer_id, row['state'], row['city']) or {}
    if 'unmapped' in rule:
        return {'why': rule['unmapped']}
    key = (f"ulb|{rule['ulb_point']}" if 'ulb_point' in rule else f"qid|{rule['qid']}" if 'qid' in rule
           else f"{state_of(row['state'])}|{rule.get('search', row['city'])}")
    p = choose_point(cache.get(key, []))
    if not p:
        return {'why': 'no Wikidata settlement of this name found in its state'}
    shared = f"{p['of']} Wikidata places share the name; the most populous is used" if p['of'] > 1 else ''
    note = rule.get('note', '') or shared
    where = f"Wikidata {p['qid']}" if p['qid'].startswith('Q') else 'inside its Swachh Bharat Mission boundary'
    return {'parts': [('wikidata_points', p['qid'])], 'drawn_as': f"{p['label']} ({where})", 'note': note}


def write_city_points(cache: dict) -> Path:
    """Every chosen point, as the shape table write_layer joins (code = the Wikidata id)."""
    pts = {p['qid']: p for p in (choose_point(v) for v in cache.values()) if p}
    out = RAW / 'geo' / 'wikidata_points.parquet'
    rows = RAW / 'geo' / 'wikidata_points.json'
    rows.write_text(json.dumps([{'qid': q, 'lon': p['lon'], 'lat': p['lat']} for q, p in sorted(pts.items())]))
    con = pipeline.make_con()
    con.execute('LOAD spatial')
    con.execute(f"COPY (SELECT qid, ST_Point(lon, lat) AS geometry FROM read_json_auto('{rows}')) "
                f"TO '{out}' (FORMAT PARQUET)")
    return out


# ── matching ─────────────────────────────────────────────────────────────────

class Geo:
    """The district and block names a list is matched to: today's LGD districts and blocks, and Survey of India's
    districts of about 2020."""

    def __init__(self, districts: list[dict], blocks: list[dict] = (), soi: list[dict] = ()):
        self.districts, self.blocks, self.soi = districts, list(blocks), list(soi)

    @classmethod
    def load(cls, con) -> 'Geo':
        g = RAW / 'geo'

        def rows(q: str) -> list[dict]:
            cur = con.execute(q)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        return cls(
            rows(f"SELECT stname, dtname, dist_lgd FROM '{g}/lgd_districts.parquet'"),
            rows(f"SELECT state AS stname, district AS dtname, block_name, block_lgd "
                 f"FROM '{g}/lgd_blocks.parquet' WHERE block_lgd > 0"),
            rows(f"SELECT STATE AS stname, District AS dtname, {KEY_SQL['soi_districts']} AS code "
                 f"FROM '{g}/soi_districts.parquet'"))

    def district(self, state: str, name: str) -> list[dict]:
        return [d for d in self.districts if state_key(d['stname']) == state_key(state)
                and name_key(d['dtname']) == name_key(name)]

    def state_districts(self, state: str) -> list[dict]:
        return [d for d in self.districts if state_key(d['stname']) == state_key(state)]


SPELLING = 0.8   # a name differing only in spelling (Sonepat / Sonipat): best match at least this close


def by_spelling(name: str, pool: list[dict], key, label) -> tuple[dict | None, str]:
    """The one place in pool whose name is spelled closest to name, if it is close and clearly closest."""
    from difflib import SequenceMatcher
    k = name_key(name)
    scored = sorted(((SequenceMatcher(None, k, key(p)).ratio(), i) for i, p in enumerate(pool)), reverse=True)
    if scored and scored[0][0] >= SPELLING and (len(scored) == 1 or scored[1][0] < scored[0][0] - 0.1) \
            and key(pool[scored[0][1]])[:1] == k[:1]:   # Warangal is not Amangal
        p = pool[scored[0][1]]
        return p, f'listed as {name}; matched by spelling to {label(p)}'
    return None, ''


def name_forms(name: str) -> list[str]:
    """The names a list cell may give a place: as written, without its brackets, the bracketed name, and each
    side of a slash ('Ananthpuram (Anantapur)', 'Kalaburagi/Gulbarga')."""
    forms = [name, re.sub(r'\s*\([^)]*\)', '', name)] + re.findall(r'\(([^)]*)\)', name)
    forms += [re.sub(r'\s*\([^)]*\)', '', part) for part in name.split('/')]
    out: list[str] = []
    for f in (x.strip(' ,') for x in forms):
        if f and f not in out:
            out.append(f)
    return out


def match_district(name: str, pool: list[dict], key, label) -> tuple[dict | None, str]:
    """The one place in pool a listed name means: by any of its forms exactly, else by spelling.
    Returns (place, note) or (None, why)."""
    forms = name_forms(name)
    for f in forms:
        hits = [p for p in pool if key(p) == name_key(f)]
        if len(hits) == 1:
            return hits[0], ''
        if hits:
            return None, 'two or more districts share the name; not guessed'
    for f in forms:
        p, note = by_spelling(f, pool, key, label)
        if p:
            return p, f'listed as {name}; matched by spelling to {label(p)}'
    return None, 'name not matched to a district in its state'


def draw_place(layer_id: str, row: dict, geo: Geo, rules: dict) -> dict:
    """How a listed district is drawn: {'parts': [(layer, code), ...], 'drawn_as', 'note'} or {'why': str}."""
    state, name = row['state'], row['district']
    rule = rule_for(rules, layer_id, state, name)
    if rule is not None:
        return resolve_rule(rule, state, geo)
    if ERA.get(layer_id) == 'soi':
        pool = [d for d in geo.soi if state_key(d['stname']) == state_key(state)]
        p, note = match_district(name, pool, lambda d: name_key(d['dtname']), lambda d: d['dtname'])
        if p:
            return {'parts': [('soi_districts', p['code'])], 'drawn_as': p['dtname'] + SOI_DRAWN, 'note': note}
    p, note = match_district(name, geo.state_districts(state), lambda d: name_key(d['dtname']), lambda d: d['dtname'])
    if p:
        return {'parts': [('lgd_districts', str(p['dist_lgd']))], 'drawn_as': p['dtname'], 'note': note}
    return {'why': note}


def vvp_blocks(villages: list[dict]) -> list[dict]:
    """The Vibrant Villages list grouped by block: the villages, their count and their households."""
    out: dict[tuple, dict] = {}
    for v in villages:
        b = out.setdefault((name_key(v['State']), name_key(v['District']), name_key(v['Block'])), {
            'state': v['State'], 'district': v['District'], 'block': v['Block'], 'villages': 0, 'village_names': [],
            'lgd_village_codes': [], 'households': 0, 'house_connections': 0})
        b['villages'] += 1
        b['village_names'].append(v['Village'])
        b['lgd_village_codes'].append(str(v['LGD_village_code']))
        b['households'] += int(v.get('Households') or 0)
        b['house_connections'] += int(v.get('Houseconnection') or 0)
    return [{**b, 'village_names': '; '.join(b['village_names']),
             'lgd_village_codes': '; '.join(b['lgd_village_codes'])} for b in out.values()]


def draw_block(row: dict, geo: Geo) -> dict:
    in_state = [b for b in geo.blocks if state_key(b['stname']) == state_key(row['state'])]
    pool = [b for b in in_state if name_key(b['dtname']) == name_key(row['district'])]
    if not pool:   # the district spelled differently (Lahaul / Lahul and Spiti)
        p, _ = by_spelling(row['district'], [{'dtname': n} for n in {b['dtname'] for b in in_state}],
                           lambda x: name_key(x['dtname']), lambda x: x['dtname'])
        pool = [b for b in in_state if p and b['dtname'] == p['dtname']]
    hits = [b for b in pool if name_key(b['block_name']) == name_key(row['block'])]
    if len(hits) == 1:
        return {'parts': [('lgd_blocks', str(hits[0]['block_lgd']))], 'drawn_as': hits[0]['block_name']}
    p, note = (None, '') if hits else by_spelling(row['block'], pool, lambda b: name_key(b['block_name']),
                                                  lambda b: b['block_name'])
    if p:
        return {'parts': [('lgd_blocks', str(p['block_lgd']))], 'drawn_as': p['block_name'], 'note': note}
    return {'why': 'two or more LGD blocks share the name; not guessed' if hits else
            'block not matched to an LGD block in its district'}


def rule_for(rules: dict, layer_id: str, state: str, name: str) -> dict | None:
    """The drawing rule for a listed place: the layer's own, else the cities' (for a city list), else one
    shared by every district list ('*')."""
    key = f'{state_of(state)}|{name}'
    shared = rules.get('cities', {}) if layer_id in CITY_LAYERS else rules.get('*', {})
    return rules.get(layer_id, {}).get(key) or shared.get(key)


def resolve_rule(rule: dict, state: str, geo: Geo) -> dict:
    """A rule from designations_draw.json: draw as named districts, as a Census 2011 district's tehsils,
    as named ULBs, or leave unmapped with a reason."""
    if 'unmapped' in rule:
        return {'why': rule['unmapped']}
    parts, names = [], []
    soi_state = rule.get('state', state)
    soi = [d for d in geo.soi if state_key(d['stname']) == state_key(soi_state)]
    for d in (soi if rule.get('soi') == '*' else [x for n in rule.get('soi', []) for x in soi if x['dtname'] == n]):
        parts.append(('soi_districts', d['code']))
        names.append(d['dtname'] + SOI_DRAWN)
    if isinstance(rule.get('soi'), list) and len(names) != len(rule['soi']):
        raise ValueError(f'designations_draw.json: Survey of India districts {rule["soi"]} in {soi_state} '
                         f'match {len(names)}')
    for b in rule.get('blocks', []):
        hit = [x for x in geo.blocks if state_key(x['stname']) == state_key(state) and x['block_name'] == b]
        if len(hit) != 1:
            raise ValueError(f'designations_draw.json: block {b!r} in {state} matches {len(hit)}')
        parts.append(('lgd_blocks', str(hit[0]['block_lgd'])))
        names.append(hit[0]['block_name'])
    for d in rule.get('districts', []):
        hit = geo.district(rule.get('state', state), d)
        if len(hit) != 1:
            raise ValueError(f'designations_draw.json: district {d!r} in {state} matches {len(hit)}')
        parts.append(('lgd_districts', str(hit[0]['dist_lgd'])))
        names.append(hit[0]['dtname'])
    if not parts:
        raise ValueError(f'designations_draw.json: a rule for {state} draws nothing: {rule}')
    return {'parts': parts, 'drawn_as': '; '.join(names), 'note': rule.get('note', '')}


def place_rows(layer_id: str, listed: list[dict], geo: Geo, rules: dict,
               cities: dict | None = None) -> tuple[list[dict], dict[int, list]]:
    """The layer's rows (list columns + drawn_as, mapped, why_unmapped, note) and each row's parts."""
    rows, parts = [], {}
    for i, r in enumerate(listed):
        rule = rule_for(rules, layer_id, r['state'], r.get('block') or r.get('district') or r.get('city'))
        if layer_id in CITY_LAYERS:
            d = draw_city(r, cities or {}, rules, layer_id)
        elif rule is not None:
            d = resolve_rule(rule, r['state'], geo)
        else:
            d = draw_block(r, geo) if layer_id == 'vibrant_village_blocks' else draw_place(layer_id, r, geo, {})
        ok = bool(d.get('parts'))
        rows.append({**r, 'drawn_as': d.get('drawn_as', ''), 'mapped': ok, 'note': d.get('note', ''),
                     'why_unmapped': '' if ok else d['why']})
        parts[i] = d.get('parts', [])
    return rows, parts


# ── bake ─────────────────────────────────────────────────────────────────────

LAYERS = ['aspirational_districts', 'bbbp_districts', 'lwe_districts', 'ncr_districts', 'vibrant_village_blocks',
          'smart_cities', 'hriday_cities', 'odop_districts', 'filariasis_districts', 'je_districts']
KEY_SQL = {'lgd_districts': 'dist_lgd', 'lgd_blocks': 'block_lgd', 'soi_districts': "STATE || '|' || District",
           'wikidata_points': 'qid'}
TILE_FIELDS = {'aspirational_districts': ['district', 'state'], 'bbbp_districts': ['district', 'state', 'phase'],
               'smart_cities': ['city', 'state'], 'hriday_cities': ['city', 'state'],
               'lwe_districts': ['district', 'state', 'category'], 'ncr_districts': ['district', 'state', 'sub_region'],
               'vibrant_village_blocks': ['block', 'district', 'state', 'villages'],
               'odop_districts': ['district', 'state', 'primary'], 'filariasis_districts': ['district', 'state'],
               'je_districts': ['district', 'state', 'list']}


def write_layer(con, layer_id: str, rows: list[dict], parts: dict[int, list]) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    cols = list(rows[0])
    attrs = OUT / f'{layer_id}.attrs.json'
    attrs.write_text(json.dumps([{'_row': i, **r} for i, r in enumerate(rows)]))
    links = OUT / f'{layer_id}.parts.json'
    links.write_text(json.dumps([{'_row': i, 'layer': lyr, 'code': code}
                                 for i, ps in parts.items() for lyr, code in ps] or [{'_row': -1, 'layer': '', 'code': ''}]))
    geo = RAW / 'geo'
    shapes = ' UNION ALL '.join(f"SELECT '{lyr}' AS layer, CAST({k} AS VARCHAR) AS code, geometry "
                                f"FROM read_parquet('{geo}/{lyr}.parquet')" for lyr, k in KEY_SQL.items())
    sel = ', '.join(f'a."{c}"' for c in cols)
    joined = OUT / f'{layer_id}.joined.parquet'
    con.execute(f"""COPY (
        WITH p AS (SELECT l._row, ST_Union_Agg(s.geometry) AS geometry
                   FROM read_json_auto('{links}') l JOIN ({shapes}) s
                     ON s.layer = l.layer AND s.code = CAST(l.code AS VARCHAR)
                   GROUP BY l._row)
        SELECT {sel}, p.geometry FROM read_json_auto('{attrs}', maximum_object_size=1000000000) a
        LEFT JOIN p ON p._row = a._row ORDER BY a._row) TO '{joined}' (FORMAT PARQUET)""")
    n, drawn, flagged = con.execute(f"SELECT count(*), count(geometry), count(*) FILTER (WHERE mapped) "
                                    f"FROM '{joined}'").fetchone()
    if n != len(rows) or drawn != flagged:
        raise ValueError(f'{layer_id}: {n} rows, {flagged} marked mapped but {drawn} drawn')
    path = {fmt: OUT / f'{layer_id}.{ext}' for fmt, ext in EXT.items()}
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'])
    import bake_formats
    files = bake_formats.write_all_formats(con, path, layer_id, prop_cols, TILE_FIELDS[layer_id])
    return {'rows': n, 'mapped': drawn, **files}


def bake(only: list[str] | None = None) -> dict:
    con = pipeline.make_con()
    con.execute('INSTALL spatial; LOAD spatial;')
    geo = Geo.load(con)
    rules = json.loads(DRAW.read_text())
    summary_path = OUT / 'summary.json'
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    cities = json.loads(WD_CACHE.read_text()) if WD_CACHE.exists() else {}
    if cities:
        write_city_points(cities)
    for layer_id in only or LAYERS:
        rows, parts = place_rows(layer_id, load_listed(layer_id), geo, rules, cities)
        unmapped = [f"{r['state']}|{r.get('district') or r.get('city') or r.get('village')}: {r['why_unmapped']}"
                    for r in rows if not r['mapped']]
        pipeline.log('\n  '.join([f'{layer_id}: {len(rows)} rows, {len(unmapped)} unmapped', *unmapped]))
        summary[layer_id] = write_layer(con, layer_id, rows, parts)
    OUT.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, default=str))
    return summary


# ── catalog ──────────────────────────────────────────────────────────────────

SOURCES = {
    'aspirational_districts': ('NITI Aayog, via data.gov.in', 'https://www.data.gov.in/', 'GODL-India'),
    'bbbp_districts': ('Ministry of Women and Child Development, via data.gov.in', 'https://www.data.gov.in/', 'GODL-India'),
    'smart_cities': ('Ministry of Housing and Urban Affairs, via data.gov.in', 'https://www.data.gov.in/', 'GODL-India'),
    'hriday_cities': ('Ministry of Housing and Urban Affairs, via data.gov.in', 'https://www.data.gov.in/', 'GODL-India'),
    'lwe_districts': ('Ministry of Home Affairs (PIB backgrounder, April 2025)',
                      'https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/apr/doc2025410538201.pdf',
                      'CC0-1.0'),
    'ncr_districts': ('National Capital Region Planning Board', 'https://ncrpb.nic.in/ncrconstituent.html', 'CC0-1.0'),
    'vibrant_village_blocks': ('Ministry of Home Affairs list, via the Jal Jeevan Mission priority-areas report',
                               JJM_VVP, 'CC0-1.0'),
    'odop_districts': ('Department for Promotion of Industry and Internal Trade (One District One Product list, V32)',
                       PDFS['odop_districts'][1], 'CC0-1.0'),
    'filariasis_districts': ('National Centre for Vector Borne Diseases Control (Ministry of Health)',
                             PDFS['filariasis_districts'][1], 'CC0-1.0'),
    'je_districts': ('National Centre for Vector Borne Diseases Control (Ministry of Health)',
                     PDFS['je_districts'][1], 'CC0-1.0'),
}
LABEL = {'aspirational_districts': 'Aspirational Districts', 'bbbp_districts': 'Beti Bachao Beti Padhao districts',
         'smart_cities': 'Smart Cities', 'hriday_cities': 'HRIDAY heritage cities',
         'lwe_districts': 'Left Wing Extremism affected districts', 'ncr_districts': 'National Capital Region',
         'vibrant_village_blocks': 'Vibrant Villages Programme blocks', 'odop_districts': 'One District One Product',
         'filariasis_districts': 'Lymphatic filariasis endemic districts',
         'je_districts': 'Japanese Encephalitis endemic districts'}
UNIT = {'aspirational_districts': 'districts', 'bbbp_districts': 'districts', 'smart_cities': 'cities',
        'hriday_cities': 'cities', 'lwe_districts': 'districts', 'ncr_districts': 'districts',
        'vibrant_village_blocks': 'blocks', 'odop_districts': 'districts', 'filariasis_districts': 'districts',
        'je_districts': 'districts'}
TAGS = {'aspirational_districts': ['Aspirational Districts', 'NITI Aayog', 'development', 'districts', 'scheme'],
        'bbbp_districts': ['Beti Bachao Beti Padhao', 'BBBP', 'child sex ratio', 'girls', 'districts', 'scheme'],
        'smart_cities': ['Smart Cities Mission', 'cities', 'urban', 'scheme', 'funds'],
        'hriday_cities': ['HRIDAY', 'heritage cities', 'urban', 'scheme'],
        'lwe_districts': ['Left Wing Extremism', 'LWE', 'Naxal', 'Maoist', 'red corridor', 'districts'],
        'ncr_districts': ['National Capital Region', 'NCR', 'Delhi', 'districts', 'region'],
        'vibrant_village_blocks': ['Vibrant Villages Programme', 'VVP', 'border villages', 'villages', 'scheme'],
        'odop_districts': ['One District One Product', 'ODOP', 'products', 'crafts', 'handloom', 'districts', 'scheme'],
        'filariasis_districts': ['lymphatic filariasis', 'elephantiasis', 'mass drug administration', 'health',
                                 'endemic', 'districts'],
        'je_districts': ['Japanese Encephalitis', 'JE', 'AES', 'encephalitis', 'vaccination', 'health', 'endemic',
                         'districts']}

DRAWN = ('Each district is drawn as it stood when the list was made, from Survey of India district boundaries of '
         'about 2020 (before the 2021 to 2023 splits in Andhra Pradesh, Sikkim, Rajasthan, Chhattisgarh and Assam), '
         'or from today\'s LGD district where Survey of India names it differently; drawn_as says which, and note '
         'records a rename, a later split or a name matched by spelling.')


def notes(layer_id: str, s: dict) -> str:
    left = s['rows'] - s['mapped']
    tail = (f' {left} listed places with no boundary found are rows without geometry; why_unmapped says why.'
            if left else '')
    text = {
        'aspirational_districts': (
            'The 112 Aspirational Districts NITI Aayog chose in 2018 for faster progress on '
            'health, education, agriculture, basic infrastructure and financial inclusion, as listed in a Rajya '
            f'Sabha answer on data.gov.in. {DRAWN}'),
        'bbbp_districts': (
            'Districts chosen for multi-sectoral action under Beti Bachao Beti Padhao, by phase: 100 '
            'in 2015-16, 61 in 2016-17 and 244 in 2018-19 (the scheme has covered every district since 2018), as '
            f'listed in a Rajya Sabha answer on data.gov.in. {DRAWN}'),
        'smart_cities': (
            'The cities of the Smart Cities Mission with central funds claimed and used and their '
            'projects (total, completed, under way; Rs crore), as on 1 March 2026, from a Rajya Sabha answer on '
            'data.gov.in; the table also lists Sultanpur Lodhi, funded outside the 100 cities. Each city is a '
            'point from Wikidata (CC0), found by its name in its state; drawn_as names the Wikidata item and note '
            'records a name looked up another way. A mission area can be smaller than the city (an area-based '
            'development zone) or a new town.'),
        'hriday_cities': (
            'The 12 heritage cities of the National Heritage City Development and Augmentation Yojana '
            '(HRIDAY, 2015 to 2019), with funds allocated, released and used (Rs crore), from a Rajya Sabha '
            'answer on data.gov.in. Each city is a point from Wikidata (CC0), found by its name in its state.'),
        'lwe_districts': (
            'The Left Wing Extremism affected districts the Ministry of Home Affairs named in April '
            '2025: 6 most affected, 6 districts of concern and 6 other affected districts (PIB backgrounder, 10 '
            'April 2025). The same note gives the earlier totals: 126 districts, 90 (April 2018), 70 (July 2021) '
            'and 38 (April 2024); the other 20 of the 38 are not named there. Earlier lists are to be added as '
            'versions.'),
        'ncr_districts': (
            'The constituent areas of the National Capital Region as the NCR Planning Board lists them '
            '(as on April 2018): the whole of NCT Delhi, 14 districts of Haryana, 8 of Uttar Pradesh and 2 of '
            f'Rajasthan, about 55,083 sq km, with each sub-region. {DRAWN}'),
        'vibrant_village_blocks': (
            'The blocks holding the villages of the Vibrant Villages Programme (phase 1, '
            'northern land border), as the Jal Jeevan Mission priority-areas report lists them: each block with its '
            'listed villages, their LGD village codes, and the report\'s household and tap connection counts. Drawn '
            'by block because LGD has no village boundaries for most of these villages (Arunachal Pradesh, Himachal '
            'Pradesh, Sikkim, Ladakh). The Ministry of Home Affairs gives 662 villages for phase 1; this report '
            'carries 583.'),
        'odop_districts': (
            'The One District One Product list of the Department for Promotion of Industry and Internal Trade '
            '(version 32, 19 August 2025): 1,243 products in about 775 districts. Each row is a district with its '
            'product in each category (primary, secondary, tertiary, others; several joined with a semicolon) '
            'and their sectors (agriculture, handloom, handicraft, food processing and others). Drawn on '
            'today\'s LGD districts; the list names a district as DPIIT writes it.'),
        'filariasis_districts': (
            'The 345 districts endemic for lymphatic filariasis (elephantiasis), as the National Centre for Vector '
            'Borne Diseases Control lists them (July 2024): the districts of the mass drug administration '
            'programme. A few are health districts (for example Diamond Harbour in West Bengal) with no '
            f'boundary of their own. {DRAWN}'),
        'je_districts': (
            'Districts reporting Japanese Encephalitis and Acute Encephalitis Syndrome in the National Programme '
            'for Prevention and Control of JE/AES guidelines (2014): 60 priority districts (Annexure 1a) and 171 '
            'reporting districts in 19 states (Annexure 1b); a district in both lists is a row in each. The list '
            'predates later district changes (Telangana appears under Andhra Pradesh); later counts give 200 or '
            f'more endemic districts. {DRAWN}'),
    }[layer_id]
    return text + tail + ' A compilation for reference: the government\'s own list prevails.'


def short(text: str, limit: int = 300) -> str:
    """The notes' opening sentences, whole, within limit (the About panel's summary)."""
    cut = text[:limit]
    end = cut.rfind('. ')
    return cut[:end + 1] if end > 0 and len(text) > limit else cut


def catalog_entry(layer_id: str, s: dict, fetched_at: str) -> dict:
    org, url, licence = SOURCES[layer_id]
    return {'id': layer_id, 'level': layer_id, 'source': org, 'rows': s['rows'],
            **pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}'),
            'licence': licence, 'attribution': {'primary': {'name': org, 'url': url}, 'publisher': None},
            'category': 'boundaries', 'provenance': 'curated', 'fetched_at': fetched_at,
            'notes': notes(layer_id, s), 'tags': TAGS[layer_id]}


def upload(only: list[str] | None = None) -> None:
    for layer_id in only or LAYERS:
        pipeline.upload_layer(OUT, layer_id, EXT, R2_PREFIX)


def register(only: list[str] | None = None) -> None:
    summary = json.loads((OUT / 'summary.json').read_text())
    for layer_id in only or LAYERS:
        s = summary[layer_id]
        org, url, licence = SOURCES[layer_id]
        meta = {'label': LABEL[layer_id], 'unit': UNIT[layer_id], 'description': short(notes(layer_id, s))}
        row = {'id': layer_id, 'name': LABEL[layer_id], 'level': layer_id, 'category': 'boundaries', 'source': org,
               'description': meta['description'], 'unit': UNIT[layer_id], 'features': s['rows'], 'license': licence,
               'r2_prefix': R2_PREFIX, **pipeline.manifest_files(s['names'], s['sizes']), 'source_url': url,
               'source_org': org, 'notes': notes(layer_id, s), 'tags': TAGS[layer_id]}
        pipeline.register_layer(CATALOG, MANIFEST, catalog_entry(layer_id, s, pipeline.now_iso()), row, meta,
                                attribution=(org, {'name': org, 'url': url}), category=('boundaries', 'Boundaries'))


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    only = [a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--layers=')]
    only = only[0].split(',') if only else None
    steps = {'fetch': lambda: fetch('--refresh' in sys.argv), 'bake': lambda: bake(only),
             'upload': lambda: upload(only), 'register': lambda: register(only)}
    if len(args) != 1 or args[0] not in steps:
        sys.exit(__doc__)
    steps[args[0]]()
