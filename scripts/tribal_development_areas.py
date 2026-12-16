"""Tribal development areas: ITDAs/ITDPs, MADA pockets, MADA clusters and the Sahariya (PVTG) area,
one row per LGD unit they are drawn by.

  - every ITDP/ITDA the Ministry of Tribal Affairs lists (Area Statement as on 1.6.2016), by the
    district(s) it works in; a district since split is drawn as all its successors
  - Odisha's 23 ITDAs by their 121 Tribal Sub-Plan blocks (ST & SC Development Dept., 2024)
  - Himachal Pradesh's 5 ITDPs and Rajasthan's 5 ITDPs by the tehsils the statement names
  - ITDA Eturnagaram (Telangana) by its villages, scheduled and non-scheduled (2016 list)
  - Rajasthan's 44 MADA pockets, 11 MADA clusters and the Sahariya area by their villages, joined on the
    2011 Census village code (Tribal Area Development Department, Rajasthan)
  - Maharashtra's 43 MADA pockets and 24 clusters (mini-MADA) by their villages, joined on the 2011 Census
    village code (TRTI Pune)
  - Maharashtra's 11 ITDPs with single line administration by their talukas (Tribal Development Dept., 2018-19)
  - Assam's 19 ITDPs, one per district (ARIAS / World Bank plan of 2016, quoting the department)
  - the block, mandal, taluka and village lists in scripts/tda_units.csv (SOURCES says where each comes from):
    Gujarat, Kerala, Andhra Pradesh, Telangana, Tamil Nadu, parts of Jharkhand, Chhattisgarh, Madhya Pradesh and
    Maharashtra; Odisha's and Himachal Pradesh's MADA pockets and clusters; Madhya Pradesh's and Odisha's PVTG
    agencies. A unit the agency covers only in part is named "(partly)".
  - the ITDPs and MADA pockets and clusters a ministry or state counts but names no area for, listed without geometry

ITDPs are notified by block, so a district is drawn only where an official source makes it the ITDP's area
(district_basis); otherwise the row stays listed without geometry until a block list is found. Where a finer list
exists for an agency, its district rows are left out. Rows whose unit has no LGD boundary stay in the layer without
geometry; why_unmapped says why.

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
TRTI_MH_SRC = ('Tribal Research & Training Institute, Pune, Villages & Towns of Maharashtra State, MADA pockets and '
               'clusters (mini-MADA) with their villages (data as per Census 2011)')
TRTI_MH_URL = 'https://trti.maharashtra.gov.in/homepage/images/statisticalreports/'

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
MOTA_AR_SRC = ('MoTA, Annual Report 2024-25, para 5.38 (ITDPs, MADA pockets and clusters by state): '
               'https://tribal.nic.in/downloads/Statistics/AnnualReport/AREnglish2425.pdf')
GJ_SA_SRC = 'Govt. of Gujarat, Annual Report on the Administration of Scheduled Areas 2018-19 (tribal.gujarat.gov.in)'
# Agencies counted but with no area named: (state, type, count, source).
COUNTED_ONLY = [('Andaman and Nicobar Islands', 'ITDP', '1', COUNTS_SRC), ('Daman and Diu', 'ITDP', '1', COUNTS_SRC),
                ('Bihar', 'MADA pocket', '7', COUNTS_SRC),
                ('Andhra Pradesh', 'MADA pocket', '41', MOTA_AR_SRC), ('Andhra Pradesh', 'MADA cluster', '17', MOTA_AR_SRC),
                ('Chhattisgarh', 'MADA pocket', '9', MOTA_AR_SRC), ('Chhattisgarh', 'MADA cluster', '2', MOTA_AR_SRC),
                ('Jharkhand', 'MADA pocket', '34', MOTA_AR_SRC), ('Jharkhand', 'MADA cluster', '7', MOTA_AR_SRC),
                ('Madhya Pradesh', 'MADA pocket', '30', MOTA_AR_SRC), ('Madhya Pradesh', 'MADA cluster', '6', MOTA_AR_SRC),
                ('Gujarat', 'MADA pocket', '15', GJ_SA_SRC), ('Gujarat', 'MADA cluster', '4', GJ_SA_SRC),
                ('Uttar Pradesh', 'MADA pocket', '1', MOTA_AR_SRC), ('West Bengal', 'MADA cluster', '1', MOTA_AR_SRC)]

# Where each list in tda_units.csv comes from.
SOURCES = {
    'gujarat_requester': ('Tribal Development Dept., Gujarat, tribal talukas by ITDP (the department\'s list, matched '
                          'to LGD blocks by the requester; the department site was offline in December 2026), with '
                          'ITDPs by district from the ' + GJ_SA_SRC),
    'kerala_rti': 'Scheduled Tribes Development Dept., Kerala, RTI reply listing each ITDP office\'s blocks',
    'jharkhand_co229': ('The Scheduled Areas (State of Jharkhand) Order, 2007 (C.O. 229): '
                        'https://egazette.gov.in/WriteReadData/2007/E_180_2011_010.pdf'),
    'ap_go16': ('Govt. of Andhra Pradesh, G.O.Ms.No.16 (26 November 2019), Annexure-I, the 77 Scheduled and Tribal '
                'Sub-Plan mandals of 7 ITDAs: https://static.vikaspedia.in/mediastorage/document/2019WCDW_MS16.PDF'),
    'tg_go89': ('Govt. of Telangana, G.O.Ms.No.89 Finance (12 June 2015), mandals in Scheduled Areas: '
                'https://treasury.telangana.gov.in/docs_old/gos/splpays/2015FIN_MS89.PDF'),
    'tg_mannanur': 'ITDA (PTG) Mannanur, Chenchu mandals: https://nagarkurnool.telangana.gov.in/?p=29114',
    'mh_nandurbar': STATEMENT + '; ' + MAHARASHTRA_SRC,
    'cg_gariaband': 'Gariaband district, Tribal Development: https://gariaband.gov.in/en/departments/tribal/',
    'cg_co192': ('The Scheduled Areas (States of Chhattisgarh, Jharkhand and Madhya Pradesh) Order, 2003 (C.O. 192): '
                 'https://egazette.gov.in/WriteReadData/2003/E_79_2011_033.pdf'),
    'mp_blocks': ('Tribal Affairs Dept., Madhya Pradesh, 89 tribal development blocks: '
                  'https://www.tribal.mp.gov.in/CMS/?page=smih00isXDuS3lZf2pkMzw%3D%3D'),
    'odisha_mada': ('ST & SC Development Dept., Odisha, Annual Activity Report 2015-16, Annexures VI and VIII (MADA '
                    'pockets and clusters by block; the 2024-25 report counts 44 pockets and 14 clusters without '
                    'naming them)'),
    'hp_mada': ('Tribal Development Dept., Himachal Pradesh, Tribal Sub-Plan Chapterisation 2022-23: '
                'https://tribal.hp.gov.in/pdf/Chapterisation_2022-23.pdf'),
    'mp_pvtg': ('Tribal Affairs Dept., Madhya Pradesh, Administrative Report 2025-26, p.4: https://www.tribal.mp.gov.in/'
                'CMS/Uploaded%20Document/Administrative-Report/JanjatiyaAnnualReport2026_Final.pdf'),
    'odisha_mpa': ('IFAD, OPELIP Final Design Report (August 2014), Appendix 1, Table 1 (micro project agencies by '
                   'block), with agency names from CAG Report No. 8 of 2025 (Odisha)'),
    'odisha_mpa_new': ('CAG Report No. 8 of 2025 (Odisha): micro project agencies set up in 2020-21, areas not '
                       'published: https://cag.gov.in/webroot/uploads/download_audit_report/2025/'
                       'Report-8-of-2025-English-version-069cbab30942897.72780755.pdf'),
    'tn_tsp': ('Adi Dravidar and Tribal Welfare Dept., Tamil Nadu, Tribal Sub Plan 2015-16, Tables 40-48: '
               'https://cms.tn.gov.in/cms_migrated/document/docfiles/tribal_sub_plan_2015_16.PDF'),
}
UNITS = HERE / 'tda_units.csv'

# Districts drawn as an ITDP's area, each with an official basis; any other district row is listed without
# geometry. Jharkhand: twelve districts wholly Scheduled (C.O. 229; Khunti from Ranchi). Maharashtra: ITDPs whose
# tehsil counts are their districts' and whose offices work district-wide (Governor's report 2018-19). Manipur,
# Sikkim, Karnataka: ITDPs named after and run as their districts. Chhattisgarh and Madhya Pradesh: ITDPs whose
# block count is the whole district's.
WHOLE_DISTRICT_STATES = {'Jharkhand', 'Manipur', 'Sikkim', 'Karnataka'}
WHOLE_DISTRICT_AGENCIES = {('Maharashtra', a) for a in (
    'Ghodegaon', 'Akola', 'Aurangabad', 'Borivali', 'Pen', 'Solapur', 'Nagpur', 'Kalamnuri', 'Yawal', 'Rajur',
    'Shahapur', 'Deori', 'Dhule', 'Bhandara')} | {('Madhya Pradesh', 'Alirajpur'), ('Madhya Pradesh', 'Jhabua')} | {
    ('Chhattisgarh', a) for a in ('Jagdalpur', 'Kondagaon', 'Bijapur', 'Dantewada', 'Sukma', 'Surajpur', 'Baikunthpur')}
WHOLE_DISTRICT_ROWS = {('Chhattisgarh', 'Ambikapur', 'Surguja'), ('Chhattisgarh', 'Korba', 'Korba'),
                       ('Chhattisgarh', 'Narayanpur', 'Narayanpur')}
# Districts an ITDP shares with another, or covers but for a block or two: drawn, named "(partly)".
PART_DISTRICT_ROWS = {('Jharkhand', 'Chaibaasa', 'Pashchimi Singhbhum'), ('Jharkhand', 'Chakradharpur', 'Pashchimi Singhbhum'),
                      ('Chhattisgarh', 'Jashpur', 'Jashpur'), ('Chhattisgarh', 'Ramanujganj (Pal)', 'Balarampur'),
                      ('Chhattisgarh', 'Ambikapur', 'Balrampur'), ('Chhattisgarh', 'Bhanupratappur', 'Kanker')}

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
    # Manipur's hill districts and the districts carved from them in 2016
    ('Manipur', 'Senapati'): ['Senapati', 'Kangpokpi'], ('Manipur', 'Chandel'): ['Chandel', 'Tengnoupal'],
    ('Manipur', 'Churachandpur'): ['Churachandpur', 'Pherzawl'], ('Manipur', 'Tamenglong'): ['Tamenglong', 'Noney'],
    ('Manipur', 'Ukhrul'): ['Ukhrul', 'Kamjong'],
    # Tamil Nadu's 2015 districts (Tribal Sub Plan 2015-16) and the districts carved from them since
    ('Tamil Nadu', 'Villupuram'): ['Villupuram', 'Kallakurichi'],                 # Kallakurichi 2019
    ('Tamil Nadu', 'Vellore'): ['Vellore', 'Tirupathur', 'Ranipet'],              # split 2019
    ('Tamil Nadu', 'Trichy'): ['Tiruchirappalli'], ('Tamil Nadu', 'Thiruvannamalai'): ['Tiruvannamalai'],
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
    ('Andhra Pradesh', 'G.K.VEEDHI'): 'Gudem Kotha Veedhi', ('Andhra Pradesh', 'ROWTHALPUDI'): 'ROWTHULAPUDI',
    ('Andhra Pradesh', 'VILERPADU'): 'VELAIRPADU',
    ('Telangana', 'Penubelli'): 'PENUBALLI', ('Telangana', 'Sirpur (U)'): 'Sirpur U', ('Telangana', 'Kerimeri'): 'Kerameri',
    ('Telangana', 'Jainad'): 'JAINATH', ('Telangana', 'Rebbana'): 'Rebbena',
    ('Telangana', 'Thirumalagiri'): 'Tirumalagiri Sagar',   # the Nalgonda mandal (Nagarjuna Sagar), not Suryapet's
    ('Odisha', 'Pallahara'): 'PALALAHADA', ('Odisha', 'Jujumura'): 'JUJOMURA', ('Odisha', 'M.Rampur'): 'MADANPUR RAMPUR',
    ('Odisha', 'Barchana'): 'BADCHANA', ('Odisha', 'Belpada'): 'BELPARA', ('Odisha', 'Dhenkanal'): 'DHENKANAL SADAR',
    ('Odisha', 'Moroda'): 'MORADA',
}
WHY = {'none': 'district name not found among current LGD districts',
       'district_only': 'ITDPs are notified by block; only the district is published, so it is listed until a block '
                        'list is found',
       'no_list': 'its villages are not published',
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


def unit_rows() -> list[dict]:
    with UNITS.open() as fh:
        return [{**r, 'partly': r['partly'] == 'yes'} for r in csv.DictReader(fh)]


def _replaced() -> set:
    """Statement rows a unit list replaces: (state, agency, district), or (state, '*', '*') for a whole state."""
    out = set()
    for u in unit_rows():
        if u['replaces'] == '*':
            out.add((u['state'], '*', '*'))
        elif u['replaces']:
            out.add((u['state'], *u['replaces'].split('|')))
    return out


REPLACED = _replaced()


def keep_district_row(r: dict) -> bool:
    return (r['state'] not in FINER_STATES and (r['state'], r['agency']) not in FINER_AGENCIES
            and (r['state'], '*', '*') not in REPLACED and (r['state'], r['agency'], r.get('district')) not in REPLACED)


def district_basis(state: str, agency: str, district: str) -> str:
    """'whole' or 'partly' where an official source makes the district the ITDP's area, else ''."""
    if (state, agency, district) in PART_DISTRICT_ROWS:
        return 'partly'
    if (state in WHOLE_DISTRICT_STATES or (state, agency) in WHOLE_DISTRICT_AGENCIES
            or (state, agency, district) in WHOLE_DISTRICT_ROWS):
        return 'whole'
    return ''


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
                             f"FROM '{c}/lgd_villages.parquet' "
                             f"WHERE lower(stname) IN ('rajasthan', 'telangana', 'tamil nadu', 'maharashtra')")
        self.successors = json.loads((HERE / 'scheduled_areas_successors.json').read_text())

    def district_name(self, i):
        return next((d['name'] for d in self.districts if d['id'] == i), '')


def statement_rows() -> list[dict]:
    return t.parse_statement((SRC / 'mota_itdp_area_2016.txt').read_text())


def district_features(lgd: Lgd, rows: list[dict], basis=district_basis) -> list[dict]:
    out = []
    for r in rows:
        if not keep_district_row(r):
            continue
        ids, how = district_ids(r['state'], r['district'], lgd.districts, lgd.successors)
        base = dict(feature='district', state=r['state'], type=_type(r['state']), unit=r['agency'],
                    listed_by=r['listed_by'], units_listed=r['units'], source_ref=STATEMENT, district=r['district'])
        drawn = basis(r['state'], r['agency'], r['district'])
        if not ids:
            out.append(_row(**base, name=r['district'], match='none', why_unmapped=WHY['none']))
        for i in ids:
            name = lgd.district_name(i)
            if not drawn:
                out.append(_row(**base, name=name, match='district_only', why_unmapped=WHY['district_only']))
            else:
                out.append(_row(**base, name=f'{name} (partly)' if drawn == 'partly' else name, match=how,
                                lgd_layer='lgd_districts', lgd_code=i, mapped=True))
    return out


def _unit_match(name, pool, layer, base, extra=None, state_pool=None) -> dict:
    """Match a block, tehsil or village by name in its pool; a hand-checked spelling first (looked up in
    the whole state's pool, since a tehsil can have moved district)."""
    pool = list({u['id']: u for u in pool}.values())        # a unit with two polygons is one candidate
    if '#' in name:                                         # given with its LGD code (the requester's Gujarat file)
        name, code = name.split('#')
        name, hits = name.title(), [u['id'] for u in (state_pool or pool) if str(u['id']) == code]
        if len(hits) == 1:
            return _row(**base, **(extra or {}), name=name, match='lgd_code', lgd_layer=layer, lgd_code=hits[0],
                        mapped=True)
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


def pdf_text(path: Path) -> str:
    return subprocess.run(['pdftotext', '-layout', str(path), '-'], check=True, capture_output=True, timeout=300,
                          text=True).stdout


def eturnagaram_features(lgd: Lgd) -> list[dict]:
    text = pdf_text(SRC / 'telangana_itda_eturnagaram.pdf')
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


def census_village_rows(lgd: Lgd, state: str, rows: list[dict], source: str) -> list[dict]:
    """Villages listed with their 2011 Census code, each joined on that code to its LGD village polygon."""
    by_code = defaultdict(list)
    for v in lgd.villages:
        if m.name_key(v['state']) == m.name_key(state) and v['code']:
            by_code[str(v['code']).zfill(6)].append(v)
    out = []
    for r in rows:
        found = by_code.get(r['census_2011'], [])
        ids = sorted({v['id'] for v in found})
        ok = len(ids) == 1
        how = 'census_code' if ok else ('ambiguous' if ids else 'no_polygon')
        out.append(_row(feature='village', state=state, type=r['type'], unit=r['unit'], listed_by='State',
                        district=r['district'], subdistrict=r.get('tehsil') or (found[0]['sub'] if ok else ''),
                        name=r['village'], census_2011=r['census_2011'], total_population=r['total_population'],
                        st_population=r['st_population'], match=how, lgd_layer='lgd_villages' if ok else '',
                        lgd_code=ids[0] if ok else '', source_ref=source.format(**r), mapped=ok,
                        why_unmapped='' if ok else ('two LGD villages carry this code' if ids else
                                                    'no LGD village polygon with this 2011 Census code')))
    return out


def rajasthan_features(lgd: Lgd) -> list[dict]:
    data = json.loads((SRC / 'rajasthan_tad_pages.json').read_text())
    return census_village_rows(lgd, 'Rajasthan', t.parse_rajasthan(data), RAJ_SRC + ': {source_url}')


def trti_maharashtra_rows() -> list[dict]:
    """TRTI Pune's district statements of MADA pockets and clusters (the PDFs, read with pdftotext)."""
    rows = []
    for pdf in sorted(SRC.glob('mh_trti_*.pdf')):
        if 'abstract' in pdf.stem:
            continue
        name = '_'.join(w.capitalize() for w in pdf.stem.removeprefix('mh_trti_').split('_'))
        rows += t.parse_trti_maharashtra(pdf_text(pdf), f'{TRTI_MH_URL}{name}.pdf')
    return rows


def maharashtra_mada_features(lgd: Lgd) -> list[dict]:
    return census_village_rows(lgd, 'Maharashtra', trti_maharashtra_rows(),
                               TRTI_MH_SRC + ', ITDP {itdp}: {source_url}')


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
    return [_row(feature='state', state=st, type=kind, unit=f'{kind}s ({st})', listed_by='MoTA', name=st,
                 units_listed=n, match='none', source_ref=src,
                 why_unmapped='counted, but no list of its areas is published')
            for st, kind, n, src in COUNTED_ONLY]


LEVEL_LAYER = {'block': 'lgd_blocks', 'subdistrict': 'lgd_subdistricts', 'village': 'lgd_villages'}


def unit_features(lgd: Lgd) -> list[dict]:
    """The rows of tda_units.csv, each matched among its district's units (a district since split: its successors)."""
    out = []
    for u in unit_rows():
        ids, _ = district_ids(u['state'], u['district'], lgd.districts, lgd.successors)
        src = SOURCES[u['source']] + (f" ({u['note']})" if u['note'] else '')
        base = dict(feature=u['level'] if u['level'] != 'gp' else 'village', state=u['state'], type=u['type'],
                    unit=u['unit'], listed_by='State', district=u['district'], subdistrict=u['within'], source_ref=src)
        label = f"{u['name']} (partly)" if u['partly'] else u['name']
        if u['level'] == 'gp':
            out.append(_row(**base, name=label, match='none', why_unmapped=WHY['no_list']))
            continue
        if u['level'] == 'district':
            out += [_row(**base, name=lgd.district_name(i), match='district', lgd_layer='lgd_districts', lgd_code=i,
                         mapped=True) for i in ids]
            continue
        everything = {'block': lgd.blocks, 'subdistrict': lgd.subdistricts, 'village': lgd.villages}[u['level']]
        state_pool = [x for x in everything if m.name_key(x['state']) == m.name_key(u['state'])]
        pool = [x for x in state_pool if x.get('dist') in ids or m.name_key(x.get('dtname', '')) in
                {m.name_key(lgd.district_name(i)) for i in ids}] or state_pool
        taluk = [x for x in pool if u['within'] and m.name_key(x.get('sub', '')) == m.name_key(u['within'])]
        row = _unit_match(u['name'], taluk or pool, LEVEL_LAYER[u['level']], base, None, state_pool)
        if taluk and not row['mapped']:                     # the village is now in a taluk carved since the list
            row = _unit_match(u['name'], pool, LEVEL_LAYER[u['level']], base, None, state_pool)
        if row['match'] == 'none' and u['level'] != 'village' and pool is not state_pool:
            again = _unit_match(u['name'], state_pool, LEVEL_LAYER[u['level']], base, None, state_pool)
            if again['match'] == 'exact':                   # a unit since moved to a district the list doesn't name
                row = again
        if u['partly'] and row['name'] == u['name']:
            row['name'] = label
        out.append(row)
    return out


def all_features() -> list[dict]:
    lgd = Lgd()
    rows = statement_rows()
    return (district_features(lgd, rows) + tehsil_features(lgd, rows) + odisha_features(lgd)
            + eturnagaram_features(lgd) + rajasthan_features(lgd) + maharashtra_features(lgd) + maharashtra_mada_features(lgd)
            + assam_features(lgd) + unit_features(lgd) + counted_only_rows())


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
