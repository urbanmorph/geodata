"""Tribal development areas: ITDAs/ITDPs, MADA pockets, MADA clusters and the Sahariya (PVTG) area,
one row per LGD unit they are drawn by.

  - every ITDP/ITDA the Ministry of Tribal Affairs lists (Area Statement as on 1.6.2016), by the
    district(s) it works in; a district since split is drawn as all its successors
  - Odisha's 23 ITDAs by their 121 Tribal Sub-Plan blocks (ST & SC Development Dept., 2024)
  - Himachal Pradesh's 5 ITDPs and Rajasthan's 5 ITDPs by the tehsils the statement names
  - ITDA Eturnagaram (Telangana) by its villages, scheduled and non-scheduled (2016 list)
  - Rajasthan's 44 MADA pockets, 11 MADA clusters and the Sahariya area by their villages, joined on the
    2011 Census village code (Tribal Area Development Department, Rajasthan)
  - Maharashtra's 11 ITDPs with single line administration by their talukas (Tribal Development Dept., 2018-19)
  - Assam's 19 ITDPs, one per district (ARIAS / World Bank plan of 2016, quoting the department)
  - the ITDPs and MADA pockets the Ministry counts in Andaman and Nicobar, Daman and Diu and Bihar but names no
    area for, listed without geometry

Where a finer list exists for an agency, its district rows are left out. Rows whose unit has no LGD
boundary stay in the layer without geometry; why_unmapped says why.

Run: python3 -u scripts/tribal_development_areas.py   (writes data/tribal_development_areas/features.csv)
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import match_scheduled_areas as m  # noqa: E402
import tda_lists as t  # noqa: E402

ROOT = HERE.parent
SRC = ROOT / 'supporting-docs' / 'tribal-development-areas' / 'sources'
OUT = ROOT / 'data' / 'tribal_development_areas'
COLS = ['feature', 'state', 'type', 'unit', 'listed_by', 'district', 'subdistrict', 'name', 'units_listed',
        'scheduled', 'census_2011', 'total_population', 'st_population', 'match', 'lgd_layer', 'lgd_code',
        'source_ref', 'mapped', 'why_unmapped']

STATEMENT = ('MoTA, State wise ITDP / ITDA Area Statement (as on 1.6.2016): '
             'https://stcmis.gov.in/Documents/StatewiseITDPITDAArea.pdf')
ODISHA_SRC = 'ST & SC Development Dept., Odisha, TSP Blocks (121), 2024'
ETURNAGARAM_SRC = 'ITDA Eturnagaram, list of scheduled and non-scheduled villages (2016)'
RAJ_SRC = 'Tribal Area Development Dept., Rajasthan (tad.rajasthan.gov.in)'

MAHARASHTRA_SRC = ('Tribal Development Dept., Maharashtra, Annual Tribal Component Schemes 2018-19, the 11 '
                   'ITDPs with single line administration: https://tribal.maharashtra.gov.in/Site/Upload/Pdf/'
                   'Annual%20Tribal%20Component%20Schemes-2018-19.pdf')
ASSAM_SRC = ('ARIAS Society (World Bank), Tribal Development Plan, Assam CCSD Project (January 2016), quoting the '
             'Dept. of Welfare of Plain Tribes and Backward Classes: https://www.arias.in/download/Archive/'
             'Pub.2-Tribal%20Development%20Plan_Assam%20CCSD%20Project.pdf')
COUNTS_SRC = ('MoTA, ITDP/ITDA, MADA pockets, clusters and States having Scheduled Area and TAC (2017): '
              'https://tribal.nic.in/ResourcesHindi/downloads/CLM/CLM_Reports/4.pdf')

# Maharashtra's 11 ITDPs with taluka jurisdictions, as printed ((p) = part; a line break inside the printed
# cell is written as a comma): (district, ITDP, talukas).
# Statement spelling of the agency (Pandharkawda) is used so its district rows are replaced.
MAHARASHTRA_TALUKAS = [
    ('Palghar', 'Jawhar', 'Jawhar,Mokhada,Wada'),
    ('Palghar', 'Dahanu', 'Dahanu,Talasari,Palghar(p), Vasai(p)'),
    ('Nashik', 'Nashik', 'Peth,Dindori(p),Nashik(p), Igatpuri(p)'),
    ('Nashik', 'Kalwan', 'Surgana,Kalwan,Baglan(p)'),
    ('Nandurbar', 'Taloda', 'Akrani,Akkalkuwa,Taloda, Shahada(p)'),
    ('Nanded', 'Kinwat', 'Kinwat(p)'),
    ('Amravati', 'Dharni', 'Dharni,Chikhaldara'),
    ('Gadchiroli', 'Gadchiroli', 'Dhanora,Kurkheda,Korchi, Armori(p), Vadsa-Desaiganj(p), Gadchiroli'),
    ('Gadchiroli', 'Bhamragad', 'Ettapalli,Bhamragad'),
    ('Gadchiroli', 'Aheri', 'Aheri,Sironcha,Mulchera(p), Chamorshi.'),
    ('Yavatmal', 'Pandharkawda', 'Kelapur(p),Ralegaon,), Ghatanji(p), Zari-Jamani(p).'),
]
# Assam's 19 ITDPs, one per district (2016 districts; a district split since is drawn as its successors).
ASSAM_ITDP_DISTRICTS = ['Goalpara', 'Barpeta', 'Morigaon', 'Nagaon', 'Sonitpur', 'Lakhimpur', 'Dhemaji', 'Tinsukia',
                        'Dibrugarh', 'Sivasagar', 'Jorhat', 'Golaghat', 'Cachar', 'Karimganj', 'Hailakandi',
                        'Bongaigaon', 'Kamrup', 'Kamrup Metro', 'Nalbari']
# Agencies the Ministry counts but names no area for: (state, type, count).
COUNTED_ONLY = [('Andaman and Nicobar Islands', 'ITDP', '1'), ('Daman and Diu', 'ITDP', '1'),
                ('Bihar', 'MADA pocket', '7')]

# Agencies drawn finer by another list: their district rows are left out.
FINER_STATES = {'Odisha', 'Himachal Pradesh', 'Rajasthan'}
FINER_AGENCIES = {('Telangana', 'Eturunagaram')} | {('Maharashtra', a) for _, a, _ in MAHARASHTRA_TALUKAS}

# Statement districts that are neither today's name nor in the shared successor table, each checked
# against the agency's headquarters.
BY_HAND = {
    # Assam's ITDP districts as listed in 2016, and the districts carved from them since
    ('Assam', 'Morigaon'): ['Marigaon'], ('Assam', 'Sonitpur'): ['Sonitpur', 'Biswanath'],
    ('Assam', 'Sivasagar'): ['Sivasagar', 'Charaideo'], ('Assam', 'Nagaon'): ['Nagaon', 'Hojai'],
    ('Assam', 'Jorhat'): ['Jorhat', 'Majuli'], ('Assam', 'Barpeta'): ['Barpeta', 'Bajali'],
    ('Andhra Pradesh', 'West Godavari (Eluru)'): ['Eluru'],                  # ITDA K.R. Puram
    ('Andhra Pradesh', 'East Godavari (Kakinada)'): ['Alluri Sitharama Raju'],  # Rampachodavaram, Chinthur
    ('Andhra Pradesh', 'SPSR Nellore'): ['Spsr Nellore'],
    ('Chhattisgarh', 'Koriya'): ['Korea', 'Manendragarh Chirimiri Bharatpur'],  # split 2022
    ('Gujarat', 'Dahod'): ['Dohad'],
    ('Gujarat', 'Surat-I'): ['Tapi'],          # ITDP Songadh
    ('Gujarat', 'Surat-II'): ['Surat'],        # ITDP Mandvi
    ('Himachal Pradesh', 'Lahaul & Spiti'): ['Lahul And Spiti'],
    ('Jharkhand', 'Pashchimi Singhbhum'): ['West Singhbhum'],
    ('Jharkhand', 'Purbi Singhbhum'): ['East Singhbum'],
    ('Karnataka', 'Mysore'): ['Mysuru'],
    ('Madhya Pradesh', 'Khandwa'): ['East Nimar'],
    ('Maharashtra', 'Mumbai Sub-urban'): ['Mumbai Suburban'],
    ('Sikkim', 'East District'): ['Gangtok', 'Pakyong'],                 # split 2021
    ('Sikkim', 'North District'): ['Mangan'],
    ('Sikkim', 'South District'): ['Namchi'],
    ('Sikkim', 'West District'): ['Gyalshing', 'Soreng'],                # split 2021
    ('West Bengal', 'Barddhaman'): ['Purba Bardhaman', 'Paschim Bardhaman'],   # split 2017
    ('West Bengal', 'Paschim Medinipur'): ['Medinipur West', 'Jhargram'],      # split 2017
    ('West Bengal', 'North 24 Parganas'): ['24 Paraganas North'],
    ('West Bengal', 'South 24 Parganas'): ['24 Paraganas South'],
    ('West Bengal', 'Uttar Dinajpur'): ['Dinajpur Uttar'],
    ('West Bengal', 'Dakshin Dinajpur'): ['Dinajpur Dakshin'],
    ('West Bengal', 'Darjeeling -Gorkhaland Teritorial'): ['Darjeeling', 'Kalimpong'],
    ('West Bengal', 'Siliguri'): ['Darjeeling'],
}
# Blocks and tehsils whose listed spelling differs from LGD's, each checked: (state, listed) -> LGD name.
UNIT_BY_HAND = {
    ('Odisha', 'Betanati'): 'BETNOTI', ('Odisha', 'Muruda'): 'MORADA', ('Odisha', 'Jashipur'): 'JOSHIPUR',
    ('Odisha', 'Bijatola'): 'BIJATALA', ('Odisha', 'Keonjhar'): 'KENDUJHAR SADAR', ('Odisha', 'Kochinda'): 'KUCHINDA',
    ('Odisha', 'Teleibani'): 'TILEIBANI', ('Odisha', 'Th. Rampur'): 'THUAMUL RAM PUR',
    ('Odisha', 'Bishamakatak'): 'BISSAMCUTTACK', ('Odisha', 'Korkunda'): 'KORUKONDA',
    ('Odisha', 'Kudumulguma'): 'CHITRAKONDA',       # Kudumulugumma block, headquarters Chitrakonda
    ('Odisha', 'Nowrangpur'): 'NABARANGPUR', ('Odisha', 'Jharigaon'): 'JHARIGAM', ('Odisha', 'Dabugaon'): 'DABUGAM',
    ('Himachal Pradesh', 'Pooh'): 'Poo', ('Himachal Pradesh', 'Lahaul'): 'Lahul',
    ('Maharashtra', 'Vadsa-Desaiganj (partly)'): 'Desaiganj (Vadasa)',
    ('Rajasthan', 'Salumber'): 'Salumbar',
    ('Rajasthan', 'Dhariyawad'): 'Dhariawad',       # tehsil now in Pratapgarh district
}
WHY = {'none': 'district name not found among current LGD districts',
       'no_polygon': 'no LGD boundary for this unit',
       'review': 'name not matched with confidence', 'ambiguous': 'two or more LGD units share the name'}


def district_ids(state: str, name: str, districts: list[dict], successors: dict) -> tuple[list[int], str]:
    pool = [d for d in districts if d['state'].upper() == state.upper()]

    def by_names(names):
        ids = []
        for n in names:
            ids += [d['id'] for d in pool if m.name_key(d['name']) == m.name_key(n)]
        return ids

    if (state, name) in BY_HAND:
        names = BY_HAND[(state, name)]
        return by_names(names), 'successor_districts' if len(names) > 1 else 'district_by_hand'
    if name in successors.get(state, {}) and len(successors[state][name]) > 1:
        return by_names(successors[state][name]), 'successor_districts'
    r = m.match_name(name, [{'id': d['id'], 'name': d['name']} for d in pool])
    if r.status in ('exact', 'fuzzy'):
        return r.ids, 'district'
    if name in successors.get(state, {}):
        return by_names(successors[state][name]), 'successor_districts'
    return [], 'none'


def keep_district_row(r: dict) -> bool:
    return r['state'] not in FINER_STATES and (r['state'], r['agency']) not in FINER_AGENCIES


def unit_names(units: str) -> list[str]:
    if not units or units.strip().isdigit():
        return []
    return [u.strip() for u in units.split(',') if u.strip()]


def taluka_names(units: str) -> list[str]:
    """Talukas as a Maharashtra list prints them; 'Palghar(p)' is part of Palghar taluka."""
    out = []
    for u in units.split(','):
        u = u.strip(' .')
        if u.strip(')'):                                   # a stray ')' between commas is not a taluka
            out.append(re.sub(r'\s*\(p\)$', ' (partly)', u))
    return out


def _row(**kw) -> dict:
    return {**{c: '' for c in COLS}, 'mapped': False, **kw}


def _type(state: str) -> str:
    return 'ITDA' if state in ('Andhra Pradesh', 'Telangana', 'Odisha') else 'ITDP'


# ── the run ──────────────────────────────────────────────────────────────────

class Lgd:
    def __init__(self):
        import duckdb
        con, c = duckdb.connect(), m.CACHE

        def rows(sql):
            cur = con.execute(sql)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        self.districts = rows(f"SELECT stname AS state, dtname AS name, dist_lgd AS id FROM '{c}/lgd_districts.parquet'")
        self.subdistricts = rows(f"SELECT stname AS state, dist_lgd AS dist, dtname, sdtname AS name, subdt_lgd AS id "
                                 f"FROM '{c}/lgd_subdistricts.parquet' WHERE subdt_lgd > 0")
        self.blocks = rows(f"SELECT d.stname AS state, b.dist_lgd AS dist, d.dtname, b.block_name AS name, "
                           f"b.block_lgd AS id FROM '{c}/lgd_blocks.parquet' b JOIN '{c}/lgd_districts.parquet' d "
                           f"USING (dist_lgd)")
        self.villages = rows(f"SELECT stname AS state, dtname, sdtname AS sub, vilname11 AS name, vilcode11 AS code, "
                             f"CASE WHEN vil_lgd > 0 THEN vil_lgd ELSE -OBJECTID END AS id "
                             f"FROM '{c}/lgd_villages.parquet' WHERE lower(stname) IN ('rajasthan', 'telangana')")
        self.successors = json.loads((HERE / 'scheduled_areas_successors.json').read_text())

    def district_name(self, i):
        return next((d['name'] for d in self.districts if d['id'] == i), '')


def statement_rows() -> list[dict]:
    return t.parse_statement((SRC / 'mota_itdp_area_2016.txt').read_text())


def district_features(lgd: Lgd, rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        if not keep_district_row(r):
            continue
        ids, how = district_ids(r['state'], r['district'], lgd.districts, lgd.successors)
        base = dict(feature='district', state=r['state'], type=_type(r['state']), unit=r['agency'],
                    listed_by=r['listed_by'], units_listed=r['units'], source_ref=STATEMENT)
        if not ids:
            out.append(_row(**base, district=r['district'], name=r['district'], match='none',
                            why_unmapped=WHY['none']))
        for i in ids:
            out.append(_row(**base, district=r['district'], name=lgd.district_name(i), match=how,
                            lgd_layer='lgd_districts', lgd_code=i, mapped=True))
    return out


def _unit_match(name, pool, layer, base, extra=None, state_pool=None) -> dict:
    """Match a block, tehsil or village by name in its pool; a hand-checked spelling first (looked up in
    the whole state's pool, since a tehsil can have moved district)."""
    pool = list({u['id']: u for u in pool}.values())        # a unit with two polygons is one candidate
    fixed = UNIT_BY_HAND.get((base['state'], name))
    if fixed:
        hits = [u['id'] for u in (state_pool or pool) if u['name'].lower() == fixed.lower()]
        if len(hits) == 1:
            return _row(**base, **(extra or {}), name=name, match='by_hand', lgd_layer=layer, lgd_code=hits[0],
                        mapped=True)
    r = m.match_name(m.UNIT_WORDS.sub(' ', re.sub(r'\((?:partly|block)\)', ' ', name, flags=re.I)), pool)
    ok = r.status == 'exact' or (r.status == 'fuzzy' and m.plausible(name, next(u['name'] for u in pool
                                                                                if u['id'] == r.ids[0])))
    if r.status == 'fuzzy' and not ok:
        r.status = 'review'                     # a near spelling the guards refused
    return _row(**base, **(extra or {}), name=name, match=r.status, lgd_layer=layer if ok else '',
                lgd_code=r.ids[0] if ok else '', mapped=ok, why_unmapped='' if ok else WHY.get(r.status, r.status))


def tehsil_features(lgd: Lgd, rows: list[dict]) -> list[dict]:
    """Himachal Pradesh and Rajasthan ITDPs, by the tehsils (sub-districts) the statement names."""
    out = []
    for r in rows:
        if r['state'] not in ('Himachal Pradesh', 'Rajasthan'):
            continue
        dist_ids, _ = district_ids(r['state'], re.sub(r'\(.*\)', '', r['district']).strip(), lgd.districts, lgd.successors)
        pool = [s for s in lgd.subdistricts if s['dist'] in dist_ids]
        base = dict(feature='subdistrict', state=r['state'], type='ITDP', unit=r['agency'], listed_by=r['listed_by'],
                    district=r['district'], units_listed=r['units'], source_ref=STATEMENT)
        state_pool = [x for x in lgd.subdistricts if x['state'].upper() == r['state'].upper()]
        for name in unit_names(r['units']):
            out.append(_unit_match(name, pool, 'lgd_subdistricts', base, {'subdistrict': name}, state_pool))
    return out


ODISHA_DISTRICTS = {'Mayurbhanja': 'Mayurbhanj', 'Balasore': 'Baleshwar', 'Keonjhar': 'Kendujhar',
                    'Nowrangpur': 'Nabarangpur', 'Deogarh': 'Deogarh'}


def odisha_features(lgd: Lgd) -> list[dict]:
    rows = t.parse_odisha((SRC / 'odisha.txt').read_text())
    out = []
    for r in rows:
        dname = ODISHA_DISTRICTS.get(r['district'], r['district'])
        ids, _ = district_ids('Odisha', dname, lgd.districts, lgd.successors)
        pool = [b for b in lgd.blocks if b['dist'] in ids]
        base = dict(feature='block', state='Odisha', type='ITDA', unit=r['itda'], listed_by='State',
                    district=r['district'], source_ref=ODISHA_SRC)
        out.append(_unit_match(r['block'], pool, 'lgd_blocks', base))
    return out


def eturnagaram_features(lgd: Lgd) -> list[dict]:
    text = subprocess.run(['pdftotext', '-layout', str(SRC / 'telangana_itda_eturnagaram.pdf'), '-'],
                          check=True, capture_output=True, text=True, timeout=300).stdout
    warangal = {m.name_key(n) for n in lgd.successors['Telangana']['Warangal']}
    tg = [v for v in lgd.villages if v['state'].lower() == 'telangana' and m.name_key(v['dtname']) in warangal]
    by_sub = defaultdict(list)
    for v in tg:
        by_sub[v['sub']].append(v)
    subs = [{'id': s, 'name': s} for s in by_sub]
    out = []
    for r in t.parse_eturnagaram(text):
        found = m.match_name(r['mandal'], subs)
        pool = by_sub[found.ids[0]] if found.status in ('exact', 'fuzzy') else []
        base = dict(feature='village', state='Telangana', type='ITDA', unit='Eturunagaram', listed_by='State',
                    district='Warangal (2016)', subdistrict=r['mandal'], scheduled=r['scheduled'],
                    source_ref=ETURNAGARAM_SRC)
        row = _unit_match(r['village'], pool, 'lgd_villages', base)
        if row['mapped']:
            row['census_2011'] = next((v['code'] for v in pool if v['id'] == row['lgd_code']), '')
        out.append(row)
    return out


def rajasthan_features(lgd: Lgd) -> list[dict]:
    data = json.loads((SRC / 'rajasthan_tad_pages.json').read_text())
    by_code = defaultdict(list)
    for v in lgd.villages:
        if v['state'].lower() == 'rajasthan' and v['code']:
            by_code[str(v['code']).zfill(6)].append(v['id'])
    out = []
    for r in t.parse_rajasthan(data):
        ids = sorted(set(by_code.get(r['census_2011'], [])))
        ok = len(ids) == 1
        how = 'census_code' if ok else ('ambiguous' if ids else 'no_polygon')
        out.append(_row(feature='village', state='Rajasthan', type=r['type'], unit=r['unit'], listed_by='State',
                        district=r['district'], subdistrict=r['tehsil'], name=r['village'],
                        census_2011=r['census_2011'], total_population=r['total_population'],
                        st_population=r['st_population'], match=how, lgd_layer='lgd_villages' if ok else '',
                        lgd_code=ids[0] if ok else '', source_ref=f"{RAJ_SRC}: {r['source_url']}", mapped=ok,
                        why_unmapped='' if ok else ('two LGD villages carry this code' if ids else
                                                    'no LGD village polygon with this 2011 Census code')))
    return out


def maharashtra_features(lgd: Lgd) -> list[dict]:
    """Maharashtra's 11 ITDPs with taluka jurisdictions, by those talukas (sub-districts)."""
    state_pool = [x for x in lgd.subdistricts if x['state'].upper() == 'MAHARASHTRA']
    out = []
    for district, itdp, units in MAHARASHTRA_TALUKAS:
        ids, _ = district_ids('Maharashtra', district, lgd.districts, lgd.successors)
        pool = [x for x in state_pool if x['dist'] in ids]
        base = dict(feature='subdistrict', state='Maharashtra', type='ITDP', unit=itdp, listed_by='State',
                    district=district, units_listed=units, source_ref=MAHARASHTRA_SRC)
        for name in taluka_names(units):
            out.append(_unit_match(name, pool, 'lgd_subdistricts', base, {'subdistrict': name}, state_pool))
    return out


def assam_features(lgd: Lgd) -> list[dict]:
    """Assam's 19 ITDPs, one per district."""
    rows = [{'state': 'Assam', 'agency': f'ITDP {d}', 'district': d, 'units': '', 'listed_by': 'State'}
            for d in ASSAM_ITDP_DISTRICTS]
    return [{**r, 'source_ref': ASSAM_SRC} for r in district_features(lgd, rows)]


def counted_only_rows() -> list[dict]:
    return [_row(feature='state', state=st, type=kind, unit=f'{kind} ({st})', listed_by='MoTA', name=st,
                 units_listed=n, match='none', source_ref=COUNTS_SRC,
                 why_unmapped='the Ministry counts it here but names no area')
            for st, kind, n in COUNTED_ONLY]


def all_features() -> list[dict]:
    lgd = Lgd()
    rows = statement_rows()
    return (district_features(lgd, rows) + tehsil_features(lgd, rows) + odisha_features(lgd)
            + eturnagaram_features(lgd) + rajasthan_features(lgd) + maharashtra_features(lgd)
            + assam_features(lgd) + counted_only_rows())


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
    for key in sorted({(r['state'], r['type'], r['feature']) for r in rows}):
        mine = [r for r in rows if (r['state'], r['type'], r['feature']) == key]
        bad = Counter(r['match'] for r in mine if not r['mapped'])
        print(f"{key[0]:18} {key[1]:22} {key[2]:11} {len(mine):5} rows, {sum(r['mapped'] for r in mine):5} mapped"
              f"{'  unmapped: ' + str(dict(bad)) if bad else ''}", flush=True)


if __name__ == '__main__':
    main()
