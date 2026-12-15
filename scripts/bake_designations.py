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

DATAGOV = {'bbbp_districts': ['6fcd952f-b5dc-409a-8d0b-2bf422e2dfd8', '7938ec47-e3dd-4cc0-a08b-b8527098631a',
                              'd8e34a10-4334-44ce-b0c1-69de5cd92f08'],
           'smart_cities': ['8da830f7-de69-4fe5-8265-d7a4651a3763'],
           'hriday_cities': ['21b7ad57-ec17-45c4-b8f6-8defbc3faf45'],
           'minority_blocks': ['3cefebae-4311-4edd-a95e-5c6b952acd21']}
PDFS = {'aspirational_districts': (
            'aspirational_2023',
            'https://www.niti.gov.in/sites/default/files/2023-07/List-of-112-Aspirational-Districts%20%281%29.pdf'),
        'filariasis_districts': ('lf_2024', 'https://ncvbdc.mohfw.gov.in/Doc/LF-endemic-districts-July-2024.pdf'),
        'je_districts': ('je_nppcja', 'https://ncvbdc.mohfw.gov.in/Doc/JE-AES-Prevention-Control(NPPCJA).pdf'),
        # DPIIT's V32 list (19 Aug 2025), as an Indian mission republishes it; Invest India's copy refuses scripts.
        'odop_districts': ('odop_2025', 'https://www.indianembassyalgiers.gov.in/content/odop_product_list-Aug-2025.pdf'),
        'wgesa_villages': ('wgesa_2022', 'https://moef.gov.in/uploads/2022/07/Western-ghats-draft-notification-1.pdf'),
        'mh_industrial_zones': ('mh_psi_2019', 'https://www.midcindia.org/wp-content/uploads/2021/09/'
                                               'Package-Scheme-of-Incentives-2019.pdf'),
        'landslide_districts': ('landslide_2023', 'https://www.isro.gov.in/media_isro/pdf/LandslideAtlas_2023.pdf'),
        'dajgua_villages': ('dajgua_2025', 'https://tribal.nic.in/downloads/dajgua/Annexure-IListVillagesunderDA-JGUA.pdf')}
JJM_VVP = 'https://ejalshakti.gov.in/JJM/JJMReports/pr_area/rpt_pr_area_vibrant_village.aspx'
JJM_SAGY = 'https://ejalshakti.gov.in/JJM/JJMReports/pr_area/rpt_pr_area_sagypanchayat_progress.aspx'
JJM_REPORTS = {'vibrant_villages': JJM_VVP, 'sagy_panchayats': JJM_SAGY}
JJM_BUTTON = 'ctl00$CPHPage$btnDownload'
# Cities are points from Wikidata: SBM has no boundary for about 40 of them (Pune, Kochi, Varanasi, Guwahati).
CITY_LAYERS = ('smart_cities', 'hriday_cities', 'minority_towns')
GEO_LAYERS = ('lgd_districts', 'lgd_blocks', 'sbm_ulbs', 'soi_districts', 'lgd_panchayats', 'lgd_villages',
              'lgd_subdistricts')
# Lists of units under their district and block, matched down the chain (Chain), and the LGD layer they draw.
CHAIN_LAYERS = {'sagy_panchayats': 'lgd_panchayats', 'minority_blocks': 'lgd_blocks',
                'mh_industrial_zones': 'lgd_subdistricts', 'wgesa_villages': 'lgd_villages',
                'dajgua_villages': 'lgd_villages'}
# The chain a layer's units are matched in, when not its LGD layer's own (villages under taluks or under blocks).
CHAIN_OF = {'wgesa_villages': 'villages_by_taluk', 'dajgua_villages': 'villages_by_block'}
# The district boundaries a list is drawn on: lists from 2015 to 2018 on Survey of India's districts of about
# 2020 (before the 2021 to 2023 splits in Andhra Pradesh, Sikkim, Rajasthan, Chhattisgarh and Assam), falling
# back to today's LGD districts; a current list on today's LGD districts.
ERA = {'aspirational_districts': 'lgd', 'bbbp_districts': 'soi', 'ncr_districts': 'soi', 'lwe_districts': 'lgd',
       'odop_districts': 'lgd', 'filariasis_districts': 'soi', 'je_districts': 'soi', 'landslide_districts': 'soi'}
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


STATE_ALIASES = {'uttaranchal': 'uttarakhand', 'karnatka': 'karnataka', 'telengana': 'telangana',
                 'chattisgarh': 'chhattisgarh', 'uttrakhand': 'uttarakhand',
                 'andamanandnicobar': 'andamanandnicobarislands',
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


def fetch_jjm(name: str = 'vibrant_villages', refresh: bool = False) -> Path:
    """A Jal Jeevan Mission priority-areas report's own 'download' CSV (an ASP.NET postback)."""
    out = RAW / f'{name}.csv'
    if out.exists() and not refresh:
        return out
    url = JJM_REPORTS[name]
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [('User-Agent', 'Mozilla/5.0')]
    page = op.open(url, timeout=90).read().decode('utf8', 'ignore')
    form = {m.group(1): html.unescape(m.group(2)) for m in
            re.finditer(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page)}
    for m in re.finditer(r'<select name="([^"]+)".*?<option[^>]*value="([^"]*)"', page, re.S):
        form[m.group(1)] = m.group(2)
    form.update({'__EVENTTARGET': JJM_BUTTON, '__EVENTARGUMENT': ''})
    body = op.open(url, data=urllib.parse.urlencode(form).encode(), timeout=180).read()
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
    for name in JJM_REPORTS:
        pipeline.log(f'{name}: {fetch_jjm(name, refresh)}')
    pipeline.log(f'monuments: {fetch_monuments(refresh)}')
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


def wrapped_table(lines: list[str], cols: list[str], skip=lambda ln: False, stop=lambda ln: False,
                  fix=lambda cells: cells) -> list[dict]:
    """A PDF table as text, one dict per numbered row. A long cell wraps onto the lines above and below its row
    (as many below as above); each piece goes to the column it sits under, by the column starts of the last
    full row. fix(cells) may repair a row's cells first (two cells run together)."""
    starts: list[int] = []
    rows: list[dict] = []
    above: list[list[tuple[int, str]]] = []
    below = 0                        # continuation lines still owed to the last row

    def add(row: dict, cells: list[tuple[int, str]]) -> None:
        for x, t in cells:
            k = cols[min(range(1, len(cols)), key=lambda c: abs(starts[c] - x))]
            row[k] = f'{row[k]} {t}'.strip()

    for ln in lines:
        if stop(ln):
            break
        if not ln.strip() or skip(ln):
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
        if m.group(2):            # the number and the next cell with one space between
            cells = [(cells[0][0], m.group(1)), (cells[0][0] + len(m.group(1)) + 1, m.group(2))] + cells[1:]
        cells = fix(cells)
        if len(cells) == len(cols):
            starts = [x for x, _ in cells]
        row = dict.fromkeys(cols, '')
        row[cols[0]] = m.group(1)
        if len(cells) == len(cols):
            row.update(zip(cols[1:], [t for _, t in cells[1:]]))
        else:
            add(row, cells[1:])
        for c in above:
            add(row, c)
        below, above = len(above), []
        rows.append(row)
    return rows


def parse_odop(text: str) -> list[dict]:
    """DPIIT's product table: one dict per numbered product; the table of districts still awaiting a product,
    at the end, is left out."""
    lines = text.splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.strip().startswith('S. No.'))

    def fix(cells):
        if len(cells) == 5 and cells[3][1].rsplit(' ', 1)[-1] in ODOP_CATS and cells[3][1] not in ODOP_CATS:
            x, t = cells[3]       # product and category run together
            prod, cat = t.rsplit(' ', 1)
            cells = cells[:3] + [(x, prod), (x + len(prod) + 1, cat)] + cells[4:]
        return cells
    rows = wrapped_table(lines[head + 1:], ODOP_COLS, skip=lambda ln: ln.strip().startswith(('S. No.', 'V32 - ODOP')),
                         stop=lambda ln: 'Product Awaited For' in ln, fix=fix)
    for r in rows:
        if not r['product']:
            long = next((n for n in ODOP_LONG_DISTRICTS if r['district'].startswith(n + ' ')), None)
            if not long:
                raise ValueError(f"ODOP row {r['sno']}: no product found ({r['district']!r})")
            r['district'], r['product'] = long, r['district'][len(long) + 1:]
        if r['category'] not in ODOP_CATS or not r['state'] or not r['district']:
            raise ValueError(f'ODOP row not understood: {r}')
    return rows


LANDSLIDE_ROW = re.compile(r'(?:^|\s{2,})(\d{1,3})\s{2,}(\S.*?)\s{2,}(\S.*?)(?=\s{2,}\d{1,3}\s{2,}|\s*$)')


def parse_landslide(text: str) -> list[dict]:
    """Table 3 of NRSC's Landslide Atlas of India (2023): districts ranked 1 to 147 by their exposure to
    landslides, printed in two columns of rank, district and state."""
    lines = text.splitlines()
    out = {}
    start = next((i for i, x in enumerate(lines) if 'rank of all 147 districts' in x), 0)
    for ln in lines[start:]:
        if 'Remote Sensing Centre' in ln or 'Table 3' in ln:
            continue
        for m in LANDSLIDE_ROW.finditer(ln):
            rank = int(m.group(1))
            if 1 <= rank <= 147 and not m.group(2).startswith(('District', 'Rank')):
                out.setdefault(rank, {'rank': rank, 'district': m.group(2).strip(), 'state': m.group(3).strip()})
        if len(out) == 147:
            break
    return [out[k] for k in sorted(out)]


MH_HEAD = re.compile(r'District|Group (?:D\+|[ABCD])')
MH_MARK = re.compile(r'\s*([@$#])\s*$')


def parse_mh_zones(text: str) -> list[dict]:
    """Annexure I of Maharashtra's Package Scheme of Incentives 2019: each division's talukas under groups A, B,
    C, D and D+ (cells placed by the column they sit under), a whole 'No Industry District', and the marks a
    taluka split between two groups carries (@ within a metropolitan region, $ outside: each division's own
    legend)."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if re.search(r'Annexure\s*-\s*I\s*$', ln))
    rows: list[dict] = []
    legend: dict[tuple, str] = {}
    division, district, cols = '', '', []
    for ln in lines[start + 1:]:
        if re.search(r'Annexure\s*-\s*II', ln):
            break
        if m := re.match(r'^\s*\d+\.\s+([A-Z ]+?)\s+DIVISION', ln):
            division, district = m.group(1).title(), ''
            continue
        if 'Group A' in ln:
            cols = [(m.start(), m.group().replace('Group ', '')) for m in MH_HEAD.finditer(ln)]
            continue
        if m := re.match(r'^\s*([@$#])\s*:\s*(.+?),?\s*$', ln):
            legend[(division, m.group(1))] = m.group(2)
            continue
        if not ln.strip() or not cols or re.search(r'Page \d+ of|Government Resolution|Classification of', ln):
            continue
        cells = _cells(ln)
        if 'NO INDUSTRY DISTRICT' in ln:
            rows.append({'division': division, 'district': cells[0][1], 'taluka': '', 'group': 'No Industry District',
                         'area': ''})
            continue
        for x, t in cells:
            col = min(cols, key=lambda c: abs(c[0] - x))[1]
            if col == 'District':
                district = f'{district} {t}' if district == 'Greater' else t   # 'Greater' / 'Mumbai' on two lines
                continue
            m = MH_MARK.search(t)
            rows.append({'division': division, 'district': district, 'taluka': MH_MARK.sub('', t).strip(),
                         'group': col, 'area': m.group(1) if m else ''})
    for r in rows:
        r['area'] = legend.get((r['division'], r['area']), r['area'])
    # 'Greater' then 'Mumbai' in the group A column too: one taluka
    out = []
    for r in rows:
        if out and r['taluka'] == 'Mumbai' and out[-1]['taluka'] == 'Greater' and r['group'] == out[-1]['group']:
            out[-1]['taluka'] = 'Greater Mumbai'
            out[-1]['district'] = r['district']
            continue
        out.append(r)
    return out


DAJGUA_COLS = ['sno', 'state', 'district', 'block', 'gp', 'village']


def parse_dajgua(text: str) -> list[dict]:
    """Annexure I of the DA-JGUA guidelines (Ministry of Tribal Affairs, 2025): S.No, state, district, block,
    gram panchayat and village of each of its 63,843 villages."""
    rows = wrapped_table(text.splitlines(), DAJGUA_COLS, skip=lambda ln: ln.strip().startswith('S.No'))
    for r in rows:
        m = re.match(r'^(.*[A-Z)])\s+([A-Z][a-z].*)$', r['gp']) if not r['village'] else None
        if m:   # the panchayat (capitals) and the village (title case) run together with one space
            r['gp'], r['village'] = m.groups()
        if not all(r[c] for c in ('state', 'district', 'village')):
            raise ValueError(f'DA-JGUA row not understood: {r}')
    return rows


WG_STATES = ('Goa', 'Gujarat', 'Karnataka', 'Maharashtra', 'Tamil Nadu')


def parse_wgesa(text: str) -> list[dict]:
    """Annexure C of the Western Ghats ESA draft (S.O. 3072(E), 2022): State, District, Taluk, Village rows.
    A long village name wraps onto the line above its row (and the rest below); pieces go to the row whose
    village column they sit under."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if 'ANNEXURE C' in ln)
    rows: list[dict] = []
    above: list[str] = []
    below = 0
    for ln in lines[start + 1:]:
        cells = _cells(ln)
        if not cells or cells[0][1].startswith(('State', 'List of Villages', '[')) or cells[0][1].isdigit():
            continue
        if cells[0][1] in WG_STATES and len(cells) >= 3:
            if len(cells) == 3:          # the village is wholly on the lines around
                cells.append((cells[2][0] + len(cells[2][1]) + 2, ''))
            state, district, taluk = (c[1] for c in cells[:3])
            village = ' '.join([*above, ' '.join(c[1] for c in cells[3:])]).strip()
            rows.append({'state': state, 'district': district, 'taluk': taluk, 'village': village})
            below, above = len(above), []
            continue
        piece = ' '.join(c[1] for c in cells)
        if below and rows:
            rows[-1]['village'] = f"{rows[-1]['village']} {piece}".strip()
            below -= 1
        else:
            above.append(piece)
    for r in rows:
        r['village'] = re.sub(r'\s+\.$', '', r['village']).strip()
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


TOWN_TAG = re.compile(r'\s*\((?:M|M C[lI]|M Corp\.?|CT|NP|NA|TP|MB|M\.Cl\.?|CB|NPP|NAC|TMC|CMC|CMC & OG)\)\s*$')
TOWN_SUFFIX = re.compile(r'\s+Cantt\.?$')


def minority_rows(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """The 12th Plan MSDP table's blocks and towns, apart (a row may name one of each)."""
    blocks, towns = [], []
    for r in records:
        if not str(r.get('sr_no_', '')).strip().isdigit():
            continue                                   # 'Sub-total' and 'Total' rows
        state, district = state_of(r['states']), (r.get('district') or '').strip()
        b, t = (_field(r, 'name_of_the_blocks_towns___blocks'), _field(r, 'name_of_the_blocks_towns___towns'))
        if b and b.upper() != 'NA':
            blocks.append({'state': state, 'district': district, 'block': b})
        if t and t.upper() != 'NA':
            towns.append({'state': state, 'district': district, 'city': TOWN_SUFFIX.sub('', TOWN_TAG.sub('', t)),
                          'listed_as': t})
    return blocks, towns


def load_listed(layer_id: str) -> list[dict]:
    if layer_id in ('minority_blocks', 'minority_towns'):
        blocks, towns = minority_rows(json.loads((RAW / 'minority_blocks.json').read_text())[0]['records'])
        return blocks if layer_id == 'minority_blocks' else towns
    if layer_id == 'mh_industrial_zones':
        rows = [{'state': 'Maharashtra', **r} for r in parse_mh_zones((RAW / 'mh_psi_2019.txt').read_text())]
        return join_wrapped_names(rows, 'taluka', Geo([]).chain('lgd_subdistricts'))
    if layer_id == 'landslide_districts':
        return [{'state': r['state'], 'district': r['district'], 'rank': r['rank']}
                for r in parse_landslide((RAW / 'landslide_2023.txt').read_text())]
    if layer_id == 'asi_monuments':
        return monument_rows(json.loads(WD_MONUMENTS.read_text()))
    if layer_id == 'dajgua_villages':
        return [{k: v for k, v in r.items() if k != 'sno'} for r in parse_dajgua((RAW / 'dajgua_2025.txt').read_text())]
    if layer_id == 'wgesa_villages':
        return parse_wgesa((RAW / 'wgesa_2022.txt').read_text())
    if layer_id == 'sagy_panchayats':
        return [{'state': r['State'], 'district': r['District'], 'block': r['Block'], 'panchayat': r['Panchayat'],
                 'households': int(r['Households'] or 0), 'house_connections': int(r['Houseconnection'] or 0)}
                for r in read_csv(RAW / 'sagy_panchayats.csv')]
    if layer_id in DATAGOV:
        return listed_rows(layer_id, json.loads((RAW / f'{layer_id}.json').read_text()))
    if layer_id == 'vibrant_village_blocks':
        return vvp_blocks(read_csv(RAW / 'vibrant_villages.csv'))
    if layer_id == 'filariasis_districts':
        return parse_lf((RAW / 'lf_2024.txt').read_text())
    if layer_id == 'aspirational_districts':
        return parse_lf((RAW / 'aspirational_2023.txt').read_text())   # the same S.No, State, District table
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


WD_MONUMENTS = RAW / 'wikidata_asi_monuments.json'
# Monuments of national importance: Wikidata items with an ASI monument ID for a centrally protected monument
# (N-<state>-...), one row per item, with its coordinates where Wikidata has them.
WD_MONUMENT_QUERY = '''SELECT ?item ?itemLabel (GROUP_CONCAT(DISTINCT ?id; separator="; ") AS ?ids)
  (SAMPLE(?coord) AS ?c) (SAMPLE(?locLabel) AS ?loc) WHERE {
  ?item wdt:P1371 ?id . FILTER(STRSTARTS(?id, "N-"))
  OPTIONAL { ?item wdt:P625 ?coord }
  OPTIONAL { ?item wdt:P131 ?locItem . ?locItem rdfs:label ?locLabel . FILTER(LANG(?locLabel) = "en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
} GROUP BY ?item ?itemLabel'''
ASI_STATES = {'AP': 'Andhra Pradesh', 'AR': 'Arunachal Pradesh', 'AS': 'Assam', 'BR': 'Bihar', 'CT': 'Chhattisgarh',
              'DD': 'Dadra and Nagar Haveli and Daman and Diu', 'DL': 'Delhi', 'GA': 'Goa', 'GJ': 'Gujarat',
              'HP': 'Himachal Pradesh', 'HR': 'Haryana', 'JH': 'Jharkhand', 'JK': 'Jammu and Kashmir', 'KA': 'Karnataka',
              'KL': 'Kerala', 'LA': 'Ladakh', 'MH': 'Maharashtra', 'ML': 'Meghalaya', 'MN': 'Manipur', 'MP': 'Madhya Pradesh',
              'MZ': 'Mizoram', 'NL': 'Nagaland', 'OR': 'Odisha', 'PB': 'Punjab', 'PY': 'Puducherry', 'RJ': 'Rajasthan',
              'SK': 'Sikkim', 'TG': 'Telangana', 'TN': 'Tamil Nadu', 'TR': 'Tripura', 'UP': 'Uttar Pradesh',
              'UT': 'Uttarakhand', 'WB': 'West Bengal'}


def fetch_monuments(refresh: bool = False) -> Path:
    """The centrally protected monuments on Wikidata, in one query, cached."""
    if WD_MONUMENTS.exists() and not refresh:
        return WD_MONUMENTS
    url = WIKIDATA + '?' + urllib.parse.urlencode({'query': WD_MONUMENT_QUERY, 'format': 'json'})
    req = urllib.request.Request(url, headers={'User-Agent': WD_UA})
    body = pipeline.with_retries(lambda: urllib.request.urlopen(req, timeout=180).read())
    pipeline.write_json(WD_MONUMENTS, [
        {'qid': b['item']['value'].rsplit('/', 1)[1], 'name': b['itemLabel']['value'], 'asi_id': b['ids']['value'],
         'coord': b.get('c', {}).get('value', ''), 'location': b.get('loc', {}).get('value', '')}
        for b in json.loads(body)['results']['bindings']])
    return WD_MONUMENTS


def monument_rows(items: list[dict]) -> list[dict]:
    """One row per monument: its state from its ASI ID, the ID(s), its name and place as Wikidata gives them."""
    out = []
    for m in sorted(items, key=lambda m: m['asi_id']):
        code = m['asi_id'].split('-')[1] if m['asi_id'].count('-') >= 2 else ''
        pt = POINT.match(m['coord'] or '')
        out.append({'state': ASI_STATES.get(code, code), 'asi_id': m['asi_id'], 'name': m['name'],
                    'location': m['location'], 'wikidata': m['qid'],
                    '_point': (float(pt.group(1)), float(pt.group(2))) if pt else None})
    return out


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
    shared = (f"{p['of']} Wikidata places share the name; the one used is the most populous, else the earliest "
              "entered" if p['of'] > 1 else '')
    note = rule.get('note', '') or shared
    where = f"Wikidata {p['qid']}" if p['qid'].startswith('Q') else 'inside its Swachh Bharat Mission boundary'
    return {'parts': [('wikidata_points', p['qid'])], 'drawn_as': f"{p['label']} ({where})", 'note': note}


def write_city_points(cache: dict) -> Path:
    """Every chosen point, as the shape table write_layer joins (code = the Wikidata id)."""
    pts = {p['qid']: p for p in (choose_point(v) for v in cache.values()) if p}
    if WD_MONUMENTS.exists():
        for m in monument_rows(json.loads(WD_MONUMENTS.read_text())):
            if m['_point']:
                pts[m['wikidata']] = {'qid': m['wikidata'], 'lon': m['_point'][0], 'lat': m['_point'][1]}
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

    _chains: dict = {}
    CHAIN_SQL = {
        'lgd_panchayats': "SELECT DISTINCT stname AS state, dtname AS district, blkname AS mid, gp_name AS unit, "
                          "gp_code AS code FROM '{g}/lgd_panchayats.parquet' WHERE gp_code IS NOT NULL",
        'lgd_subdistricts': "SELECT stname AS state, dtname AS district, '' AS mid, sdtname AS unit, subdt_lgd AS code "
                            "FROM '{g}/lgd_subdistricts.parquet' WHERE subdt_lgd > 0",
        'lgd_blocks': "SELECT state, district, '' AS mid, block_name AS unit, block_lgd AS code "
                      "FROM '{g}/lgd_blocks.parquet' WHERE block_lgd > 0",
        # a village under both its Census 2011 name and its Survey of India name, when they differ
        'villages_by_taluk': "SELECT DISTINCT stname AS state, dtname AS district, sdtname AS mid, unnest(list_distinct("
                             "list_filter([vilname11, vilnam_soi], x -> x IS NOT NULL))) AS unit, vil_lgd AS code "
                             "FROM '{g}/lgd_villages.parquet' WHERE vil_lgd > 0",
        'villages_by_block': "SELECT DISTINCT stname AS state, dtname AS district, block_name AS mid, unnest(list_distinct("
                             "list_filter([vilname11, vilnam_soi], x -> x IS NOT NULL))) AS unit, vil_lgd AS code, "
                             "gp_name AS sub FROM '{g}/lgd_villages.parquet' WHERE vil_lgd > 0"}

    def chain(self, layer: str) -> 'Chain':
        """The units of an LGD layer under their district and block, built once."""
        if layer not in self._chains:
            con = pipeline.make_con()
            cur = con.execute(self.CHAIN_SQL[layer].format(g=RAW / 'geo'))
            cols = [c[0] for c in cur.description]
            self._chains[layer] = Chain([dict(zip(cols, r)) for r in cur.fetchall()],
                                        min_units=100 if layer.startswith('villages') else 0)
        return self._chains[layer]

    _point_states: dict | None = None

    def point_state(self, qid: str, lon: float, lat: float) -> str | None:
        """The state (LGD) a monument's point lies in, or None off LGD's land outline (a fort just offshore).
        Every monument's point is looked up once, in one query."""
        if self._point_states is None:
            pts = [m for m in monument_rows(json.loads(WD_MONUMENTS.read_text())) if m['_point']]
            con = pipeline.make_con()
            con.execute('LOAD spatial')
            con.execute('CREATE TEMP TABLE pts (q VARCHAR, x DOUBLE, y DOUBLE)')
            con.executemany('INSERT INTO pts VALUES (?, ?, ?)', [(m['wikidata'], *m['_point']) for m in pts])
            self._point_states = dict(con.execute(
                f"SELECT q, any_value(d.stname) FROM pts LEFT JOIN '{RAW}/geo/lgd_districts.parquet' d "
                f"ON ST_Contains(d.geometry, ST_Point(x, y)) GROUP BY q").fetchall())
        return self._point_states.get(qid)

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


class Chain:
    """Units (panchayats or villages) under their state, district and block or taluk, for lists that name the
    whole chain. Each step uses the Scheduled Areas name matcher; a unit whose block or taluk is not found is
    looked for in its whole district, and taken only if one unit there has the name."""

    WHY = {'ambiguous': 'two or more units share the name; not guessed',
           'review': 'name not matched with confidence (candidates need a check)',
           'none': 'name not matched in its block or district'}

    def __init__(self, units: list[dict], min_units: int = 0):
        import match_scheduled_areas as m
        self.min_units = min_units        # a state with fewer units has no real coverage
        self.m = m
        self.districts: dict[str, list[str]] = {}
        self.mids: dict[tuple, list[str]] = {}
        self.units: dict[tuple, list[dict]] = {}
        self.names: dict[str, list[str]] = {}   # code -> the unit's LGD name(s)
        self.district_of: dict[str, str] = {}
        self.count: dict[str, int] = {}
        for u in units:
            self.count[state_key(u['state'])] = self.count.get(state_key(u['state']), 0) + 1
            self.names.setdefault(str(u['code']), []).append(u['unit'])
            self.district_of[str(u['code'])] = u['district']
            st = state_key(u['state'])
            if u['district'] not in self.districts.setdefault(st, []):
                self.districts[st].append(u['district'])
            if u['mid'] not in self.mids.setdefault((st, u['district']), []):
                self.mids[(st, u['district'])].append(u['mid'])
            unit = {'id': str(u['code']), 'name': u['unit'], 'sub': u.get('sub') or ''}
            self.units.setdefault((st, u['district'], u['mid']), []).append(unit)
            self.units.setdefault((st, u['district']), []).append(unit)

    def resolve(self, state: str, district: str, mid: str, unit: str,
                district_as: str | None = None, kind: str = 'unit', sub: str = '') -> tuple[str, str, str]:
        """(code, note, why): the unit's code and how it was found, or '' and why not."""
        st = state_key(state)
        if self.count.get(st, 0) <= self.min_units:   # none, or stray rows (a Kamrup village filed under Meghalaya)
            return '', '', f'LGD has no {kind} boundaries for this state'
        names = [{'dtname': n} for n in self.districts[st]]
        if district_as:
            hit = [x for x in names if x['dtname'] == district_as]
            dist = hit[0] if hit else None
        else:
            dist, _ = match_district(district, names, lambda x: name_key(x['dtname']), lambda x: x['dtname'])
        if not dist:      # a district since split or renamed past matching: look in the whole state
            pool = [u for n in self.districts[st] for u in self.units[(st, n)]]
            um = self.match(unit, pool)
            if um.status in ('exact', 'fuzzy') and len(set(um.ids)) == 1:
                return um.ids[0], 'its district was not matched; found in its state', ''
            return '', '', f'district not matched to LGD, and the {kind} not found once in the state'
        dn = dist['dtname']
        mm = self.m.match_name(mid, [{'id': x, 'name': x} for x in self.mids.get((st, dn), [])]) if mid else None
        note = ''
        if mm and mm.status in ('exact', 'fuzzy'):
            pool = self.units[(st, dn, mm.ids[0])]
        else:
            pool = self.units[(st, dn)]
            note = 'its block or taluk was not matched; found in its district' if mid else ''
        um = self.match(unit, pool)
        if um.status in ('exact', 'fuzzy') and len(set(um.ids)) == 1:
            return um.ids[0], note, ''
        if um.status == 'ambiguous' and sub:   # same-named villages: the one in the listed gram panchayat
            subs = [u for u in pool if u['id'] in set(um.ids)]
            gm = self.m.match_name(sub, [{'id': u['id'], 'name': u['sub']} for u in subs if u['sub']])
            if gm.status in ('exact', 'fuzzy') and len(set(gm.ids)) == 1:
                return gm.ids[0], note or 'told apart from a same-named village by its gram panchayat', ''
        # moved to a district formed since (Kairana: Muzaffarnagar, now Shamli): an exact, unique name in the
        # listed district's successors (SUCCESSORS), never anywhere else in the state
        later = [n for n in SUCCESSORS.get(f'{state_of(state)}|{dn}', []) if (st, n) in self.units]
        if later:
            sm = self.match(unit, [u for n in later for u in self.units[(st, n)]])
            if sm.status == 'exact' and len(set(sm.ids)) == 1:
                return sm.ids[0], f'found in {self.district_of[sm.ids[0]]}, a district formed from {dn}', ''
        return '', '', self.WHY.get(um.status, um.status)

    NUMERAL = re.compile(r'[\s-]*\b(i{1,3}|iv|v|vi{1,3}|\d+|[a-z]\.?)\s*$', re.I)   # II, 14, a letter tag (N.)
    INITIAL = re.compile(r'^\s*([a-z])\s*\.', re.I)

    def match(self, unit: str, pool: list[dict]):
        """match_name among the units that agree on a trailing number (Tufanganj-I is not Tufanganj-II, Grant No 14
        is not Grant No 11) and a leading initial (E. Thandrapadu is not B. Thandrapadu, nor plain Madugula)."""
        def num(n):
            m = self.NUMERAL.search(n or '')
            return m.group(1).lower().rstrip('.') if m else ''

        def initial(n):
            m = self.INITIAL.match(n or '')
            return m.group(1).lower() if m else ''

        def digits(n):
            return set(re.findall(r'\d+', n or ''))
        want_n, want_i, want_d = num(unit), initial(unit), digits(unit)
        if want_n:
            pool = [u for u in pool if num(u['name']) == want_n]
        else:
            pool = [u for u in pool if not num(u['name'])] or pool
        if want_d:            # No.1 Tekeliphota is not Tekeliphuta No.2
            pool = [u for u in pool if not digits(u['name']) or digits(u['name']) == want_d]
        if want_i:
            pool = [u for u in pool if initial(u['name']) == want_i]
        found = self.m.match_name(unit, pool)
        if found.status == 'ambiguous' and len(set(found.ids)) == 1:   # one village under both its names
            found.status = 'exact'
        names = [u['name'] for u in pool if u['id'] in set(found.ids)]
        if found.status in ('exact', 'fuzzy') and not self.same_place(unit, names):
            found.status = 'review'
        return found

    @staticmethod
    def same_place(listed: str, names: list[str]) -> bool:
        """The listed name outside its brackets resembles one of the candidate's names or bracketed aliases;
        a match through brackets alone ('Sarangpur (Ditto)' and 'Parsotimpur (Ditto)', or 'Pipariya Mal.
        (Bijaypur)', a village near Bijaypur, and Bijaypur itself) is not taken."""
        from difflib import SequenceMatcher
        main = name_key(re.sub(r'\([^)]*\)?', '', listed))
        if not main:
            return True
        forms = {name_key(f) for n in names for f in [re.sub(r'\([^)]*\)?', '', n), *re.findall(r'\(([^)]*)', n)]}
        return any(f and SequenceMatcher(None, main, f).ratio() >= 0.75 for f in forms)


# Districts a list names by a newer or older name than the LGD layer it is matched in (state|name -> LGD name).
DISTRICT_NAMES = json.loads(DRAW.read_text()).get('district_names', {}) if DRAW.exists() else {}
# Districts formed from a listed one since the list (state|LGD name -> LGD names), where a unit may now be.
SUCCESSORS = json.loads(DRAW.read_text()).get('successors', {}) if DRAW.exists() else {}
CHAIN_SUB = {'dajgua_villages': 'gp'}     # a field that tells same-named units apart
CHAIN_FIELDS = {'sagy_panchayats': ('block', 'panchayat'), 'minority_blocks': (None, 'block'),
                'mh_industrial_zones': (None, 'taluka'),
                'wgesa_villages': ('taluk', 'village'), 'dajgua_villages': ('block', 'village')}


def draw_in_chain(layer_id: str, row: dict, geo: Geo, rule: dict) -> dict:
    if 'unmapped' in rule:
        return {'why': rule['unmapped']}
    mid, unit = CHAIN_FIELDS[layer_id]
    if not row[unit]:                     # a whole district (Maharashtra's 'No Industry District')
        return draw_place(layer_id, row, geo, {})
    if 'districts' in rule:               # drawn as whole districts (Greater Mumbai has no taluka code in LGD)
        return resolve_rule(rule, row['state'], geo)
    if 'code' in rule:                    # a unit pinned by its LGD code
        chain = geo.chain(CHAIN_OF.get(layer_id, CHAIN_LAYERS[layer_id]))
        if rule['code'] not in chain.names:
            raise ValueError(f"designations_draw.json: no LGD unit {rule['code']} for {row[unit]}")
        return {'parts': [(CHAIN_LAYERS[layer_id], rule['code'])],
                'drawn_as': f"{chain.names[rule['code']][0]} (LGD {rule['code']})", 'note': rule.get('note', '')}
    district_as = rule.get('district_as') or DISTRICT_NAMES.get(f"{state_of(row['state'])}|{row['district']}")
    chain = geo.chain(CHAIN_OF.get(layer_id, CHAIN_LAYERS[layer_id]))
    code, note, why = chain.resolve(
        row['state'], row['district'], row[mid] if mid else '', rule.get('name', row[unit]), district_as, unit,
        row.get(CHAIN_SUB.get(layer_id, ''), ''))
    if not code:
        return {'why': why}
    from difflib import SequenceMatcher
    listed = name_key(row[unit])
    shown = max(chain.names[code], key=lambda n: SequenceMatcher(None, listed, name_key(n)).ratio())
    return {'parts': [(CHAIN_LAYERS[layer_id], code)], 'drawn_as': f'{shown} (LGD {code})',
            'note': rule.get('note') or note}


def draw_monument(row: dict, geo: Geo) -> dict:
    """A monument's Wikidata point, unless there is none or it lies in another state than its ASI ID says (the
    item's coordinates or ID are wrong there; Ladakh's monuments keep their Jammu and Kashmir IDs)."""
    pt = row.pop('_point')
    if not pt:
        return {'why': 'Wikidata has no coordinates for this monument'}
    found = geo.point_state(row['wikidata'], *pt)
    if found and state_key(found) != state_key(row['state']) and \
            {state_key(found), state_key(row['state'])} != {'ladakh', 'jammuandkashmir'}:
        return {'why': f"Wikidata's point lies in {found.title()}, not in the state of its ASI ID; not used"}
    return {'parts': [('wikidata_points', row['wikidata'])], 'drawn_as': f"Wikidata {row['wikidata']}"}


def join_wrapped_names(rows: list[dict], field: str, chain: 'Chain') -> list[dict]:
    """Join a name the PDF wraps onto two lines (Nandgaon / Khandeshwar): two consecutive rows of the same district
    and group whose names, together, are a unit of that district and neither of which is one alone."""
    from difflib import SequenceMatcher
    names = {}
    for (st, dist), units in ((k, v) for k, v in chain.units.items() if len(k) == 2):
        names.setdefault(st, {}).setdefault(name_key(dist), {name_key(u['name']) for u in units})

    def known(r, n):
        pool = next((v for k, v in names.get(state_key(r['state']), {}).items()
                     if SequenceMatcher(None, k, name_key(r['district'])).ratio() >= 0.8), set())
        return pool, name_key(n) in pool
    out: list[dict] = []
    for r in rows:
        prev = out[-1] if out else None
        same = prev and prev['district'] == r['district'] and prev.get('group') == r.get('group')
        if same and r[field] and prev[field]:
            pool, a_ok = known(prev, prev[field])
            _, b_ok = known(r, r[field])
            joined = name_key(prev[field] + r[field])
            if not a_ok and not b_ok and any(SequenceMatcher(None, joined, k).ratio() >= 0.85 for k in pool):
                prev[field] = f'{prev[field]} {r[field]}'
                continue
        out.append(r)
    return out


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
    # the shared district rules draw on Survey of India's 2020 districts: for the older lists only
    shared = (rules.get('cities', {}) if layer_id in CITY_LAYERS else
              rules.get('*', {}) if ERA.get(layer_id) == 'soi' else {})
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
        name = r[CHAIN_FIELDS[layer_id][1]] if layer_id in CHAIN_FIELDS else (
            r.get('block') or r.get('district') or r.get('city'))
        rule = rule_for(rules, layer_id, r['state'], name)
        if layer_id == 'asi_monuments':
            d = draw_monument(r, geo)
        elif layer_id in CITY_LAYERS:
            d = draw_city(r, cities or {}, rules, layer_id)
        elif layer_id in CHAIN_LAYERS:
            d = draw_in_chain(layer_id, r, geo, rule or {})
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
          'smart_cities', 'hriday_cities', 'odop_districts', 'filariasis_districts', 'je_districts', 'sagy_panchayats',
          'minority_blocks', 'minority_towns', 'wgesa_villages', 'dajgua_villages', 'asi_monuments',
          'landslide_districts', 'mh_industrial_zones']
KEY_SQL = {'lgd_districts': 'dist_lgd', 'lgd_blocks': 'block_lgd', 'lgd_subdistricts': 'subdt_lgd',
           'soi_districts': "STATE || '|' || District",
           'lgd_panchayats': 'gp_code', 'lgd_villages': 'vil_lgd',
           'wikidata_points': 'qid'}
TILE_FIELDS = {'aspirational_districts': ['district', 'state'], 'bbbp_districts': ['district', 'state', 'phase'],
               'smart_cities': ['city', 'state'], 'hriday_cities': ['city', 'state'],
               'lwe_districts': ['district', 'state', 'category'], 'ncr_districts': ['district', 'state', 'sub_region'],
               'vibrant_village_blocks': ['block', 'district', 'state', 'villages'],
               'odop_districts': ['district', 'state', 'primary'], 'filariasis_districts': ['district', 'state'],
               'je_districts': ['district', 'state', 'list'], 'sagy_panchayats': ['panchayat', 'block', 'district', 'state'],
               'minority_blocks': ['block', 'district', 'state'], 'minority_towns': ['city', 'district', 'state'],
               'wgesa_villages': ['village', 'taluk', 'district', 'state'],
               'dajgua_villages': ['village', 'gp', 'block', 'district', 'state'],
               'asi_monuments': ['name', 'asi_id', 'location', 'state'], 'landslide_districts': ['district', 'state', 'rank'],
               'mh_industrial_zones': ['taluka', 'district', 'group', 'area']}


def write_layer(con, layer_id: str, rows: list[dict], parts: dict[int, list]) -> dict:
    return write_lgd_layer(con, OUT, RAW / 'geo', layer_id, rows, parts, TILE_FIELDS[layer_id])


def write_lgd_layer(con, out: Path, geo: Path, layer_id: str, rows: list[dict], parts: dict[int, list],
                    tile_fields: list[str]) -> dict:
    """Every download format of a list layer: row i drawn by the LGD units parts[i] names, [(layer, code)]
    (none: a row without geometry). geo holds each LGD layer's parquet (<layer>.parquet)."""
    out.mkdir(parents=True, exist_ok=True)
    cols = list(rows[0])
    attrs = out / f'{layer_id}.attrs.json'
    attrs.write_text(json.dumps([{'_row': i, **r} for i, r in enumerate(rows)]))
    links = out / f'{layer_id}.parts.json'
    links.write_text(json.dumps([{'_row': i, 'layer': lyr, 'code': code}
                                 for i, ps in parts.items() for lyr, code in ps] or [{'_row': -1, 'layer': '', 'code': ''}]))
    used = sorted({lyr for ps in parts.values() for lyr, _ in ps} or {'lgd_districts'})
    # only the layers this list uses, and in them only its codes (a village list would otherwise read every
    # boundary file whole); a row of one shape takes it as it is, a row of several is their union
    shapes = ' UNION ALL '.join(
        f"SELECT '{lyr}' AS layer, CAST({KEY_SQL[lyr]} AS VARCHAR) AS code, geometry "
        f"FROM read_parquet('{geo}/{lyr}.parquet') WHERE CAST({KEY_SQL[lyr]} AS VARCHAR) IN "
        f"(SELECT CAST(code AS VARCHAR) FROM read_json_auto('{links}') WHERE layer = '{lyr}')" for lyr in used)
    # A village with two polygons is kept as both (ST_Collect): dissolving some LGD village shapes crashes
    # GEOS. Districts and blocks are dissolved, so a district drawn from several shows no inner lines.
    merge = 'ST_Collect(list(s.geometry))' if 'lgd_villages' in used else 'ST_Union_Agg(s.geometry)'
    sel = ', '.join(f'a."{c}"' for c in cols)
    joined = out / f'{layer_id}.joined.parquet'
    con.execute(f"""COPY (
        WITH s AS ({shapes}),
        p AS (SELECT l._row, CASE WHEN count(*) = 1 THEN any_value(s.geometry) ELSE {merge} END AS geometry
              FROM read_json_auto('{links}') l JOIN s ON s.layer = l.layer AND s.code = CAST(l.code AS VARCHAR)
              GROUP BY l._row)
        SELECT {sel}, p.geometry FROM read_json_auto('{attrs}', maximum_object_size=1000000000) a
        LEFT JOIN p ON p._row = a._row ORDER BY a._row) TO '{joined}' (FORMAT PARQUET)""")
    n, drawn, flagged = con.execute(f"SELECT count(*), count(geometry), count(*) FILTER (WHERE mapped) "
                                    f"FROM '{joined}'").fetchone()
    if n != len(rows) or drawn != flagged:
        raise ValueError(f'{layer_id}: {n} rows, {flagged} marked mapped but {drawn} drawn')
    path = {fmt: out / f'{layer_id}.{ext}' for fmt, ext in EXT.items()}
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'])
    import bake_formats
    files = bake_formats.write_all_formats(con, path, layer_id, prop_cols, tile_fields)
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
    'aspirational_districts': ('NITI Aayog (list of 112 Aspirational Districts, July 2023)',
                               PDFS['aspirational_districts'][1], 'CC0-1.0'),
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
    'sagy_panchayats': ('Ministry of Rural Development list, via the Jal Jeevan Mission priority-areas report',
                        JJM_SAGY, 'CC0-1.0'),
    'minority_blocks': ('Ministry of Minority Affairs, via data.gov.in', 'https://www.data.gov.in/', 'GODL-India'),
    'minority_towns': ('Ministry of Minority Affairs, via data.gov.in', 'https://www.data.gov.in/', 'GODL-India'),
    'wgesa_villages': ('Ministry of Environment, Forest and Climate Change (draft notification S.O. 3072(E), 2022)',
                       PDFS['wgesa_villages'][1], 'CC0-1.0'),
    'dajgua_villages': ('Ministry of Tribal Affairs (DA-JGUA, Annexure I)', PDFS['dajgua_villages'][1], 'CC0-1.0'),
    'landslide_districts': ('NRSC, ISRO (Landslide Atlas of India, 2023, Table 3)', PDFS['landslide_districts'][1],
                            'NRSC terms'),
    'mh_industrial_zones': ('Government of Maharashtra, Industries Department (Package Scheme of Incentives 2019)',
                            PDFS['mh_industrial_zones'][1], 'CC0-1.0'),
    'asi_monuments': ('Wikidata (ASI monument IDs, property P1371)', 'https://www.wikidata.org/wiki/Property:P1371',
                      'CC0-1.0'),
}
LABEL = {'aspirational_districts': 'Aspirational Districts', 'bbbp_districts': 'Beti Bachao Beti Padhao districts',
         'smart_cities': 'Smart Cities', 'hriday_cities': 'HRIDAY heritage cities',
         'lwe_districts': 'Left Wing Extremism affected districts', 'ncr_districts': 'National Capital Region',
         'vibrant_village_blocks': 'Vibrant Villages Programme blocks', 'odop_districts': 'One District One Product',
         'filariasis_districts': 'Lymphatic filariasis endemic districts',
         'je_districts': 'Japanese Encephalitis endemic districts',
         'sagy_panchayats': 'Sansad Adarsh Gram Yojana panchayats', 'minority_blocks': 'Minority concentration blocks',
         'minority_towns': 'Minority concentration towns',
         'wgesa_villages': 'Western Ghats Ecologically Sensitive Area villages (2022 draft)',
         'dajgua_villages': 'Dharti Aaba Janjatiya Gram Utkarsh Abhiyan villages',
         'asi_monuments': 'Monuments of national importance (ASI)',
         'landslide_districts': 'Districts ranked by landslide exposure',
         'mh_industrial_zones': 'Maharashtra industrial incentive zones'}
UNIT = {'aspirational_districts': 'districts', 'bbbp_districts': 'districts', 'smart_cities': 'cities',
        'hriday_cities': 'cities', 'lwe_districts': 'districts', 'ncr_districts': 'districts',
        'vibrant_village_blocks': 'blocks', 'odop_districts': 'districts', 'filariasis_districts': 'districts',
        'je_districts': 'districts', 'sagy_panchayats': 'panchayats', 'minority_blocks': 'blocks',
        'minority_towns': 'towns', 'wgesa_villages': 'villages', 'dajgua_villages': 'villages',
        'asi_monuments': 'monuments', 'landslide_districts': 'districts', 'mh_industrial_zones': 'talukas'}
TAGS = {'aspirational_districts': ['Aspirational Districts', 'NITI Aayog', 'development', 'districts', 'scheme',
                                   '112 districts', 'adp', 'aspirational districts programme', 'backward districts'],
        'bbbp_districts': ['Beti Bachao Beti Padhao', 'BBBP', 'child sex ratio', 'girls', 'districts', 'scheme'],
        'smart_cities': ['Smart Cities Mission', 'cities', 'urban', 'scheme', 'funds', 'scm', 'smart city'],
        'hriday_cities': ['HRIDAY', 'heritage cities', 'urban', 'scheme', 'heritage city'],
        'lwe_districts': ['Left Wing Extremism', 'LWE', 'Naxal', 'Maoist', 'red corridor', 'districts', 'naxalism',
                          'naxalite'],
        'ncr_districts': ['National Capital Region', 'NCR', 'Delhi', 'districts', 'region', 'faridabad',
                          'gautam budh nagar', 'ghaziabad', 'gurgaon', 'gurugram', 'meerut', 'ncr planning board', 'ncrpb',
                          'noida'],
        'vibrant_village_blocks': ['Vibrant Villages Programme', 'VVP', 'border villages', 'villages', 'scheme',
                                   'china border'],
        'odop_districts': ['One District One Product', 'ODOP', 'products', 'crafts', 'handloom', 'districts', 'scheme',
                           'handicrafts'],
        'filariasis_districts': ['lymphatic filariasis', 'elephantiasis', 'mass drug administration', 'health',
                                 'endemic', 'districts', 'lf', 'mda'],
        'je_districts': ['Japanese Encephalitis', 'JE', 'AES', 'encephalitis', 'vaccination', 'health', 'endemic',
                         'districts', 'brain fever', 'chamki bukhar'],
        'sagy_panchayats': ['Sansad Adarsh Gram Yojana', 'SAGY', 'MP adopted villages', 'gram panchayat', 'scheme',
                            'model village'],
        'minority_blocks': ['minority concentration', 'MsDP', 'PMJVK', 'blocks', 'scheme', 'minority concentration areas',
                            'pradhan mantri jan vikas karyakram'],
        'minority_towns': ['minority concentration', 'MsDP', 'PMJVK', 'towns', 'scheme', 'minority concentration areas'],
        'wgesa_villages': ['Western Ghats', 'Ecologically Sensitive Area', 'ESA', 'Kasturirangan', 'eco-sensitive',
                           'villages', 'environment'],
        'dajgua_villages': ['DA-JGUA', 'Dharti Aaba', 'PM-JUGA', 'tribal villages', 'Adivasi', 'villages', 'scheme'],
        'mh_industrial_zones': ['Maharashtra', 'industrial incentives', 'Package Scheme of Incentives', 'PSI', 'MIDC',
                                'talukas', 'industry', 'industrial subsidy', 'psi 2019'],
        'landslide_districts': ['landslide', 'Landslide Atlas', 'NRSC', 'hazard', 'exposure', 'districts', 'landslide risk',
                                'landslip'],
        'asi_monuments': ['Archaeological Survey of India', 'ASI', 'protected monuments', 'heritage', 'monuments',
                          'archaeology', 'ancient monuments', 'archaeological sites', 'caves', 'forts', 'heritage sites',
                          'historical monuments', 'stupas', 'temples']}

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
            'The 112 Aspirational Districts NITI Aayog chose in 2018 for faster progress on health, education, '
            'agriculture, basic infrastructure and financial inclusion. This is NITI\'s list of July 2023, on '
            'today\'s districts (Alluri Sitharamaraju and Parvathipuram Manyam in Andhra Pradesh, Soreng in '
            'Sikkim, where the 2018 list named the districts they came from). Drawn on today\'s LGD districts.'),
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
        'sagy_panchayats': (
            'Gram panchayats adopted by Members of Parliament under the Sansad Adarsh Gram Yojana, as the Jal Jeevan '
            'Mission priority-areas report lists them (marked 29 November 2023), with its household and tap '
            'connection counts. The report does not name the MP. Each panchayat is drawn as its LGD villages, '
            'matched by its district, block and name.'),
        'minority_blocks': (
            'Blocks covered by the Multi-sectoral Development Programme for minority concentration areas in the '
            '12th Five Year Plan (2013), from a Rajya Sabha answer (9 August 2016) on data.gov.in. Each block is '
            'matched to today\'s LGD block in its district, or in a district formed from it since. The towns of the '
            'same list are a separate layer.'),
        'minority_towns': (
            'Towns covered by the Multi-sectoral Development Programme for minority concentration areas in the 12th '
            'Five Year Plan (2013), from a Rajya Sabha answer (9 August 2016) on data.gov.in. Each town is a point '
            'from Wikidata (CC0), found by its name in its state.'),
        'wgesa_villages': (
            'Villages in the Western Ghats Ecologically Sensitive Area of the Ministry of Environment\'s draft '
            'notification S.O. 3072(E) of 6 July 2022 (Annexure C): 3,964 villages in Goa, Gujarat, Karnataka, '
            'Maharashtra and Tamil Nadu. Kerala\'s 123 villages are set out by coordinates and are not in this list. '
            'A draft, not a final notification; later drafts (2024, 2026) may change the villages. Each village is '
            'matched to its LGD village in its taluk.'),
        'dajgua_villages': (
            'The 63,843 villages of the Dharti Aaba Janjatiya Gram Utkarsh Abhiyan (Ministry of Tribal Affairs, '
            'Annexure I, July 2025), with their state, district, block and gram panchayat as listed. Each village '
            'is matched to its LGD village in its block (its gram panchayat telling same-named villages apart); '
            'LGD has no village boundaries for most of the North East.'),
        'mh_industrial_zones': (
            'Maharashtra\'s classification of talukas for industrial incentives (Package Scheme of Incentives 2019, '
            'Annexure I): groups A (most developed) to D+ (least), and No Industry Districts, where incentives are '
            'highest. A taluka split between two groups is a row in each, with the part named (within or outside '
            'the Mumbai or Pune metropolitan region); both rows are drawn as the whole taluka. Drawn on today\'s '
            'LGD talukas.'),
        'landslide_districts': (
            'The 147 districts of 17 states and 2 union territories ranked by their exposure to landslides (1 is '
            'the most exposed), from Table 3 of the Landslide Atlas of India (NRSC, ISRO, 2023). The rank weighs '
            'landslide density with population, households and other socio-economic exposure: it is not a '
            f'hazard map. Districts are as the atlas names them, from the 2011 Census. {DRAWN}'),
        'asi_monuments': (
            'Centrally protected monuments (monuments of national importance under the Archaeological Survey of '
            'India), as Wikidata records them with their ASI monument ID (N-<state>-...): each item with its ID, '
            'name, place and coordinates. ASI\'s own list has about 3,700 monuments; Wikidata\'s IDs include a few '
            'since dropped or merged. A point where Wikidata has coordinates; the protected and regulated zones '
            '(100 m and 300 m) are not drawn.'),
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
