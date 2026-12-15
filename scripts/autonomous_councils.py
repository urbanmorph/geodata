"""Autonomous councils outside the Sixth Schedule: one row per council village or area, matched to LGD.

Councils: Assam's statutory councils (state Acts); Manipur's six hill district councils (1971 Act,
Article 371C), drawn by their districts; the Gorkhaland Territorial Administration (2011 Act), drawn by
its hill sub-divisions and the Siliguri mouzas the Act names; the Sinlung Hills Council (Mizoram), listed
by village (Mizoram has no village polygons in LGD's layer). Sixth Schedule councils are in
scheduled_areas_sixth, not here.

Assam's statutory councils (state Acts) are notified as lists of revenue villages, often only the part
of a village where the community lives. Each listed village is matched to an LGD village inside its
listed district (and the district it was carved from), never guessed:

  exact            the name (less generic words such as 'Gaon') matches one LGD village
  exact_in_circle  it matches several, and exactly one lies in the revenue circle the list names
  fuzzy            one clearly closest spelling (the shared matcher's threshold)
  close_in_circle  a close spelling (>= CLOSE) that is the only such candidate in the listed circle

Any match short of exact must also be plausible: the same village numbers ('No.2' is never 'No.3')
and the same first letter ('Outala' is never 'Choutala').
  ambiguous | review | none    not drawn; the row stays in the layer without geometry

LGD's Assam villages are the 2011 Census villages under the 2011 circles, and many listed villages were
notified or renamed later, so a share of rows stay unmapped; why_unmapped says why.

Run: python3 -u scripts/autonomous_councils.py   (writes data/autonomous_councils/features.csv)
"""
from __future__ import annotations

import csv
import re
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import council_lists as cl  # noqa: E402
import match_scheduled_areas as m  # noqa: E402

ROOT = HERE.parent
OUT = ROOT / 'data' / 'autonomous_councils'
CLOSE = 0.87
COLS = ['feature', 'state', 'council', 'legal_basis', 'district', 'circle', 'constituency', 'name', 'part',
        'match', 'matched_in', 'lgd_layer', 'lgd_code', 'census_2011', 'source_ref', 'mapped', 'why_unmapped']

# A listed district -> the LGD districts its villages can lie in (renamed districts, and the districts
# newer ones were carved from, since LGD's villages carry 2011-era district assignments in places).
DISTRICTS = {
    'barpeta& bajali': ['Barpeta', 'Bajali'], 'bajali': ['Bajali', 'Barpeta'],
    'sribhumi': ['Karimganj'], 'hilakandi': ['Hailakandi'], 'morigaon': ['Marigaon'],
    'kamrup(metro)': ['Kamrup Metro', 'Kamrup'], 'kamrup': ['Kamrup', 'Kamrup Metro'],
    'charaideo': ['Charaideo', 'Sivasagar'], 'sivasagar': ['Sivasagar', 'Charaideo'],
    'sivasagar/charaideo': ['Sivasagar', 'Charaideo'], 'biswanath': ['Biswanath', 'Sonitpur'],
    'majuli': ['Majuli', 'Jorhat'], 'hojai': ['Hojai', 'Nagaon'], 'tamulpur': ['Tamulpur', 'Baksa'],
}
WHY = {'ambiguous': 'two or more LGD villages share the name and the circle does not settle it',
       'review': 'only a near spelling found; not drawn without a check',
       'none': 'no LGD village of this name in the district (newer, renamed or urban village)'}


def pool_districts(listed: str) -> list[str]:
    return DISTRICTS.get(listed.strip().lower(), [listed.strip().title() if listed.islower() else listed.strip()])


def name_forms(name: str) -> list[str]:
    """The forms a listed name is tried under: each '/' alternative, run-together words split, generic
    words dropped."""
    out = []
    for alt in name.split('/'):
        alt = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', alt).strip()
        if alt:
            out.append(cl.match_name_form(alt))
    return out or [name]


def _circle_key(name: str) -> str:
    s = re.sub(r'\b(dbr)\b', 'dibrugarh', name or '', flags=re.I)
    s = re.sub(r'\(?\bpt\b[^)]*\)?|\bcircle\b|\brevenue\b', ' ', s, flags=re.I)
    return m.name_key(s)


def same_circle(listed: str, lgd: str) -> bool:
    a, b = _circle_key(listed), _circle_key(lgd)
    return bool(a and b) and (a == b or SequenceMatcher(None, a, b).ratio() >= 0.85)


plausible = m.plausible


def _main_key(name: str) -> str:
    return m.name_key(m.BRACKET.sub(' ', cl.match_name_form(name)))


def match_village(name: str, circle: str, pool: list[dict]) -> dict:
    by_id = {v['id']: v for v in pool}                       # a village with two polygons is one candidate
    keyed = [{**v, 'name': cl.match_name_form(v['name'])} for v in by_id.values()]
    in_circle = (lambda i: bool(circle) and same_circle(circle, by_id[i]['sub']))
    worst = None
    for form in name_forms(name):
        r = m.match_name(form, keyed)
        # an exact match only needs the same numbers; a spelling match also the same first letter
        ok = (lambda i: m.place_numbers(form) == m.place_numbers(by_id[i]['name']) if r.score == 1.0
              else plausible(form, by_id[i]['name']))
        if r.status in ('exact', 'fuzzy') and ok(r.ids[0]):
            alias = r.status == 'exact' and _main_key(form) != _main_key(by_id[r.ids[0]]['name'])
            return {'match': 'exact_alias' if alias else r.status, 'lgd_id': r.ids[0]}
        if r.status == 'ambiguous':
            hits = [i for i in r.ids if in_circle(i) and ok(i)]
            if len(hits) == 1:
                return {'match': 'exact_in_circle' if r.score == 1.0 else 'close_in_circle', 'lgd_id': hits[0]}
        close = sorted({i for i, _, s in r.candidates if s >= CLOSE and in_circle(i) and ok(i)})
        if r.status in ('review', 'none', 'fuzzy') and len(close) == 1:
            return {'match': 'close_in_circle', 'lgd_id': close[0]}
        status = 'review' if r.status in ('exact', 'fuzzy') else r.status   # a match the guards refused
        rank = {'ambiguous': 0, 'review': 1, 'none': 2}
        worst = status if worst is None or rank[status] < rank[worst] else worst
    return {'match': worst or 'none', 'lgd_id': None}


def village_feature(listed: dict, directory_for, boundaries_for, drawn: set) -> dict:
    """One output row for a listed village. directory_for(district) -> LGD's current villages (today's names
    and circles, id = LGD code); boundaries_for(district) -> the boundary layer's villages (2011 names, id =
    LGD code); drawn: the LGD codes that have a boundary. A village is found in the current list first and
    drawn by its code; failing that, by its 2011 boundary name."""
    districts = pool_districts(listed['district'])
    current = [v for d in districts for v in directory_for(d)]
    found = match_village(listed['name'], listed['circle'], current)
    v, matched_in, match = None, '', found['match']
    if found['lgd_id'] is not None and found['lgd_id'] in drawn:
        v = next(p for p in current if p['id'] == found['lgd_id'])
        matched_in = 'LGD village list (2026)'
    else:
        old = [p for d in districts for p in boundaries_for(d)]
        r = match_village(listed['name'], listed['circle'], old)
        if r['lgd_id'] is not None:
            v, matched_in, match = next(p for p in old if p['id'] == r['lgd_id']), 'LGD boundaries (2011 names)', r['match']
    code = v['id'] if v else found['lgd_id']
    why = '' if v else (f'in LGD\'s village list (code {code}) but LGD has no boundary for it' if code is not None
                        else WHY.get(match, match))
    return {'feature': 'village', 'state': 'Assam', 'council': f"{listed['council']} Autonomous Council",
            'legal_basis': 'Assam state Act', 'district': listed['district'], 'circle': listed['circle'],
            'constituency': listed['constituency'], 'name': listed['village'],
            'part': str(listed['part']) == 'True', 'match': match, 'matched_in': matched_in,
            'lgd_layer': 'lgd_villages' if code is not None else '', 'lgd_code': code if code is not None else '',
            'census_2011': ((v or {}).get('code') or '') if v else
            next((p.get('code') or '' for p in current if p['id'] == code), ''),
            'source_ref': listed['source_ref'], 'mapped': bool(v), 'why_unmapped': why}


# ── councils outside Assam: small official lists, entered as published ────────────────────────────

MANIPUR_ACT = 'Manipur (Hill Areas) District Councils Act, 1971 (Article 371C)'
MANIPUR_SRC = 'Dept. of Tribal Affairs and Hills, Manipur: https://dtahills.mn.gov.in/adc/'
# council -> its district, then the districts carved from it in 2016 (LGD district codes)
MANIPUR = {
    'Chandel Autonomous District Council': [('Chandel', 253), ('Tengnoupal', 716)],
    'Churachandpur Autonomous District Council': [('Churachandpur', 254), ('Pherzawl', 715)],
    'Sadar Hills Autonomous District Council': [('Kangpokpi', 712)],
    'Senapati Autonomous District Council': [('Senapati', 257)],
    'Tamenglong Autonomous District Council': [('Tamenglong', 258), ('Noney', 714)],
    'Ukhrul Autonomous District Council': [('Ukhrul', 260), ('Kamjong', 717)],
}

GTA = 'Gorkhaland Territorial Administration'
GTA_ACT = 'Gorkhaland Territorial Administration Act, 2011 (West Bengal Act 20 of 2011)'
GTA_SRC = 'GTA Act 2011, section 2 "region": https://indiankanoon.org/doc/149078142/'
# The three hill sub-divisions (Darjeeling, Kurseong with Mirik, Kalimpong, now a district) by their
# LGD sub-districts (CD blocks), and the 18 Siliguri mouzas the Act names, in its order.
GTA_SUBS = [('Darjeeling Pulbazar', 2154, 'Darjeeling'), ('Rangli Rangliot', 2155, 'Darjeeling'),
            ('Jorebunglow Sukiapokhri', 2159, 'Darjeeling'), ('Kurseong', 2161, 'Darjeeling'),
            ('Mirik', 2160, 'Darjeeling'), ('Kalimpong -I', 2156, 'Kalimpong'),
            ('Kalimpong - II', 2157, 'Kalimpong'), ('Gorubathan', 2158, 'Kalimpong')]
GTA_MOUZAS = ['Lohagarh Tea Garden', 'Lohagarh Forest', 'Rangmohan', 'Barachenga', 'Panighata',
              'Chota Adalpur', 'Paharu', 'Sukna Forest', 'Sukna Part I', 'Pantapati Forest I', 'Mahanadi Forest',
              'Champasari Forest', 'Salbari Chhat Part II', 'Sitong Forest', 'Sivoke Hill Forest', 'Sivoke Forest',
              'Chhota Chenga', 'Nipania']

SINLUNG = 'Sinlung Hills Council'
SINLUNG_BASIS = 'Mizoram Government, 2018 Memorandum of Settlement with the HPC(D)'
SINLUNG_SRC = 'GAD Mizoram: https://gad.mizoram.gov.in/page/list-of-villages-covered-by-shc'
# (village, village council, RD block, district), as listed
SINLUNG_VILLAGES = [
    ('Daido', 'Daido', 'Phullen', 'Saitual'), ('East Damdiai', 'East Damdiai', 'Darlawn', 'Aizawl'),
    ('Khawlian', 'Khawlian', 'Phullen', 'Saitual'), ('Khawpuar', 'Khawpuar', 'Darlawn', 'Aizawl'),
    ('Lamherh', 'Lamherh', 'Phullen', 'Saitual'), ('Lungsum', 'Lungsum', 'Darlawn', 'Aizawl'),
    ('Mauchar', 'Mauchar', 'Darlawn', 'Aizawl'), ('N.Khawdungsei', 'N.Khawdungsei', 'Darlawn', 'Aizawl'),
    ('N.Khawlek', 'N.Khawlek', 'Phullen', 'Saitual'), ('N.Tinghmun', 'N.Tinghmun', 'Darlawn', 'Aizawl'),
    ('NE.Tlangnuam', 'NE.Tlangnuam', 'Phullen', 'Saitual'), ('New Vervek', 'New Vervek', 'Darlawn', 'Aizawl'),
    ('North Chawnpui', 'North Chawnpui', 'Bilkhawthlir', 'Kolasib'), ('Palsang', 'Palsang', 'Darlawn', 'Aizawl'),
    ('Phainuam', 'Phainuam', 'Bilkhawthlir', 'Kolasib'), ('Phuaibuang', 'Phuaibuang', 'Phullen', 'Saitual'),
    ('Ratu', 'Ratu', 'Darlawn', 'Aizawl'), ('Saihapui V', 'Saihapui V', 'Bilkhawthlir', 'Kolasib'),
    ('Sailutar', 'Sailutar', 'Darlawn', 'Aizawl'), ('Saiphai', 'Saiphai', 'Bilkhawthlir', 'Kolasib'),
    ('Saipum', 'Saipum', 'Bilkhawthlir', 'Kolasib'), ('Sakawrdai', 'Sakawrdai', 'Darlawn', 'Aizawl'),
    ('Suangpuilawn', 'Suangpuilawn', 'Phullen', 'Saitual'), ('Sunhluchhip', 'Sunhluchhip', 'Darlawn', 'Aizawl'),
    ('Thingsat', 'Thingsat', 'Darlawn', 'Aizawl'), ('Upper Sakawrdai', 'Sakawrdai', 'Darlawn', 'Aizawl'),
    ('Vaitin', 'Vaitin', 'Darlawn', 'Aizawl'), ('Vanbawng', 'Vanbawng', 'Phullen', 'Saitual'),
    ('Zawngin', 'Zawngin', 'Phullen', 'Saitual'), ('Zohmun', 'Zohmun', 'Darlawn', 'Aizawl'),
    ('Zokhawthiang', 'Zokhawthiang', 'Darlawn', 'Aizawl'),
]


def _row(**kw) -> dict:
    return {**{c: '' for c in COLS}, 'part': False, 'mapped': False, **kw}


def manipur_features() -> list[dict]:
    out = []
    for council, districts in MANIPUR.items():
        for i, (name, code) in enumerate(districts):
            out.append(_row(feature='district', state='Manipur', council=council, legal_basis=MANIPUR_ACT,
                            district=name, name=name, match='district' if i == 0 else 'district_carved_2016',
                            lgd_layer='lgd_districts', lgd_code=code, source_ref=MANIPUR_SRC, mapped=True))
    return out


def gta_parts() -> tuple[list[tuple], list[str]]:
    return GTA_SUBS, GTA_MOUZAS


def gta_features(pool_for) -> list[dict]:
    out = [_row(feature='subdistrict', state='West Bengal', council=GTA, legal_basis=GTA_ACT, district=d,
                name=name, match='subdistrict', lgd_layer='lgd_subdistricts', lgd_code=code,
                source_ref=GTA_SRC, mapped=True) for name, code, d in GTA_SUBS]
    pool = pool_for('Darjeeling')
    for mouza in GTA_MOUZAS:
        r = match_village(mouza, '', pool)
        v = next((p for p in pool if p['id'] == r['lgd_id']), None)
        out.append(_row(feature='village', state='West Bengal', council=GTA, legal_basis=GTA_ACT,
                        district='Darjeeling', circle='Siliguri', name=mouza, match=r['match'],
                        matched_in='LGD boundaries (2011 names)' if v else '',
                        lgd_layer='lgd_villages' if v else '', lgd_code=v['id'] if v else '',
                        census_2011=(v or {}).get('code', '') or '', source_ref=GTA_SRC, mapped=bool(v),
                        why_unmapped='' if v else WHY.get(r['match'], r['match'])))
    return out


def sinlung_features() -> list[dict]:
    return [_row(feature='village', state='Mizoram', council=SINLUNG, legal_basis=SINLUNG_BASIS, district=district,
                 circle=block, constituency=f'Village Council: {vc}', name=village, match='none',
                 source_ref=SINLUNG_SRC,
                 why_unmapped='Mizoram has no village polygons in the LGD boundary layer')
            for village, vc, block, district in SINLUNG_VILLAGES]


# ── the run ──────────────────────────────────────────────────────────────────

def lgd_villages(*states: str) -> dict[str, list[dict]]:
    """LGD's named villages of the given states, by lower-case district name."""
    import duckdb
    names = ', '.join(f"'{s.lower()}'" for s in states)
    rows = duckdb.connect().execute(
        f"SELECT dtname, sdtname, vilname11, vilcode11, CASE WHEN vil_lgd > 0 THEN vil_lgd ELSE -OBJECTID END "
        f"FROM '{m.CACHE}/lgd_villages.parquet' WHERE lower(stname) IN ({names}) AND trim(vilname11) <> ''").fetchall()
    by = defaultdict(list)
    for d, s, n, code, i in rows:
        by[d.lower()].append({'id': i, 'name': n, 'sub': s, 'dist': d, 'code': code})
    return by


# LGD's village directory as on 2026-12-06 (ramSeraph's LGD release; today's names and sub-districts),
# kept by the lgd_villages status check.
DIRECTORY = ROOT / 'data' / 'work' / 'lgd_status' / 'lgd_villages' / 'lgd' / 'villages.parquet'
DIRECTORY_URL = 'https://github.com/ramSeraph/opendata/releases/download/lgd-parquet-latest/'


def lgd_directory(state: str) -> dict[str, list[dict]]:
    import duckdb
    if not DIRECTORY.exists():
        raise FileNotFoundError(f'{DIRECTORY} is missing: fetch villages.<date>.parquet from {DIRECTORY_URL}')
    rows = duckdb.connect().execute(
        f"SELECT district_name, subdistrict_name, village_name, village_code, village_census_2011_code "
        f"FROM '{DIRECTORY}' WHERE lower(state_name) = '{state.lower()}'").fetchall()
    by = defaultdict(list)
    for d, s, n, code, c11 in rows:
        by[d.lower()].append({'id': int(code), 'name': n, 'sub': s, 'dist': d, 'code': c11 or ''})
    return by


def drawn_codes(state: str) -> set[int]:
    import duckdb
    return {r[0] for r in duckdb.connect().execute(
        f"SELECT DISTINCT vil_lgd FROM '{m.CACHE}/lgd_villages.parquet' WHERE lower(stname) = '{state.lower()}' "
        f"AND vil_lgd > 0").fetchall()}


def all_features() -> list[dict]:
    by = lgd_villages('Assam', 'West Bengal')
    pool_for = (lambda d: by.get(d.lower(), []))
    current = lgd_directory('Assam')
    drawn = drawn_codes('Assam')
    out = []
    for f in sorted(cl.LISTS.glob('*.csv')):
        with f.open() as fh:
            out += [village_feature(r, lambda d: current.get(d.lower(), []), pool_for, drawn)
                    for r in csv.DictReader(fh)]
    return out + manipur_features() + gta_features(pool_for) + sinlung_features()


def write(rows: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / 'features.csv.tmp'
    with tmp.open('w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    tmp.replace(OUT / 'features.csv')


def main() -> None:
    rows = all_features()
    write(rows)
    for council in sorted({r['council'] for r in rows}):
        mine = [r for r in rows if r['council'] == council]
        c = Counter(r['match'] for r in mine)
        print(f"{council}: {len(mine)} listed, {sum(r['mapped'] for r in mine)} mapped  {dict(c)}", flush=True)


if __name__ == '__main__':
    main()
