#!/usr/bin/env python3
"""mining_leases_major: India's mining leases for major minerals, drawn in 2022 and checked with IBM's March 2025 list.

The shapes are from the Geological Survey of India's NGDR (collected by ramSeraph). The Indian Bureau of Mines (IBM)
prints how many leases each district has of each mineral, but no list of the leases themselves, so a lease can only be
compared by district and mineral.

  fetch     the 2022 map
  ibm       read Table 3 of IBM's bulletin (raw/bulletin.txt, `pdftotext -layout`) into scripts/ibm_leases_2025.csv
  bake, upload, register
"""
from __future__ import annotations

import difflib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
import survey_layers as sl  # noqa: E402

LAYER_ID = 'mining_leases_major'
WORK = pipeline.work_dir(LAYER_ID, 'MINING_LEASES_WORK')
RAW = WORK / 'raw'
LEASES_URL = ('https://github.com/ramSeraph/indian_land_features/releases/download/mining/'
              'NGDR_Major_Mining_Leases_2022.parquet')
LEASES = RAW / 'NGDR_Major_Mining_Leases_2022.parquet'
BULLETIN = RAW / 'bulletin.txt'
IBM = HERE / 'ibm_leases_2025.csv'
IBM_LEASES, IBM_HA = 2680, 287016        # IBM's own totals, 31 March 2025
IN_DISTRICT = 'this mineral is leased in this district'
IN_STATE = 'this mineral is leased in this state, in other districts'
NOT_LISTED = 'this mineral has no lease in this state'
PERSONAL = ('mobile', 'email_id', 'address', 'pin_code', 'name_of_le')
CONTINUES = ('Manpur',)                  # 'Mohla Manpur' / 'Ambagarh' is one district over two lines
SAME_DISTRICT = 0.8
# The map's district: the other names IBM's table has it under (renamed, or split since 2022), by state
OTHER_NAMES = {
    'Andhra Pradesh': {'Kurnool': ['Nandyal'], 'Krishna': ['Ntr District'],
                       'Visakhapatnam': ['Anakapalle', 'Alluri Sitaramaraju']},
    'Chhattisgarh': {'Dakshin Bastar Dantewada': ['Dantewada', 'Sukma'], 'Uttar Bastar Kanker': ['Kanker'],
                     'Durg': ['Balod'], 'Rajnandgaon': ['Mohla Manpur Ambagarh'], 'Bastar': ['Sukma', 'Kondagaon']},
    'Gujarat': {'Kachchh': ['Kutchh']},
    'Jharkhand': {'Pashchimi Singhbhum': ['Singhbhum (W)'], 'Purbi Singhbhum': ['Singhbhum (E)']},
    'Karnataka': {'Uttara Kannada': ['North Kanara'], 'Kalaburagi': ['Gulbarga'], 'Ballari': ['Vijayanagara', 'Bellary']},
    'Tamil Nadu': {'Tiruchirappalli': ['Trichy'], 'Thoothukkudi': ['Tuticorin'], 'Vellore': ['Thirupathur']},
}
REGISTERED = re.compile(r'.*?(?:limited|ltd|llp|(?:private|pvt)\.? l[imte]{0,5}$)\b\.?', re.I)
PUBLIC = re.compile(r'\b(sail|nmdc|authority|government|govt)\b', re.I)
DIRECTIONS = ('east', 'west', 'north', 'south')
NOT_A_NAME = frozenset('limestone lime stone mine mines mining mineral minerals bauxite iron manganese graphite magnesite '
                       'village area block company industries cement deposit lease quarry white ore lst lime tif and ext '
                       'extension east west north south old new part near the map'.split())


# ── IBM's table ──────────────────────────────────────────────────────────────

def read_table(text: str) -> list[tuple[str, str, str, int, float]]:
    """Table 3 as (state, district, mineral, leases, hectares). A state's name is on the line of its total, or on the
    line before it; a long mineral name runs over two lines."""
    body = text[text.index('Table- 3: State-wise'):]
    body = body[:re.search(r'Grand Total.*', body).end()]
    out, waiting, district, carry = [], [], None, None
    for line in body.splitlines()[1:]:
        s = line.strip()
        if not s or s.isdigit() or 'Contd' in s or re.match(r'State\b.*District|Lease Area|Leases as on|Mining', s):
            continue
        m = re.match(r'(.*?)\s{2,}([\d,]+)\s+([\d.,]+)$', s)
        if not m:
            deep = len(line) - len(line.lstrip()) > 29
            if deep:
                carry = s
            else:
                district, carry = s, None
            continue
        name, n, ha = m[1].strip(), int(m[2].replace(',', '')), float(m[3].replace(',', ''))
        if name == 'Grand Total':
            break
        if re.search(r'Total\s+Total$', name):     # Jharkhand's districts carry their own names on their totals
            continue
        if name.endswith('Total') and (name != 'Total' or line.startswith('Total')):
            state = name[:-5].strip() or district
            if sum(r[2] for r in waiting) != n:
                raise SystemExit(f'{state}: read {sum(r[2] for r in waiting)} leases, the table says {n}')
            out += [(state, *r) for r in waiting]
            waiting = []
        elif name != 'Total':
            *place, name = re.split(r'\s{2,}', name)      # the rest of a long district name, or a district of its own
            if place:
                district = f'{district} {place[0]}' if district.endswith(CONTINUES) else place[0]
            waiting.append((district, f'{carry} {name}' if carry else name, n, ha))
            carry = None
    return out


def ibm() -> None:
    rows = read_table(BULLETIN.read_text())
    if (n := sum(r[3] for r in rows)) != IBM_LEASES:
        raise SystemExit(f'read {n} leases, IBM counts {IBM_LEASES}')
    sl.write_csv(IBM, ['state', 'district', 'mineral', 'leases', 'area_ha'],
                 [dict(zip(('state', 'district', 'mineral', 'leases', 'area_ha'), r)) for r in rows])


def mineral(name: str) -> str:
    """The first mineral of a lease, in one spelling for both sources."""
    s = re.split(r'\s*(?:/|,|\(|&(?!\s*zinc))\s*', name.lower().strip())[0]
    s = re.sub(r'\b(ore|crude)\b', '', s).replace('lead & zinc', 'lead zinc').replace('lime shell', 'limeshell')
    s = s.replace('rock phosphate', 'phosphorite').replace('fluorspar', 'fluorite')
    return re.sub(r's$', '', ' '.join(s.split()))


def _key(name: str) -> str:
    return re.sub(r'[^a-z]', '', re.sub(r'\b(total|district|ut)\b', '', name.lower()))


def alike(a: str, b: str) -> bool:
    """Two spellings of one district. East and West Khasi Hills are two districts."""
    return a == b or (difflib.SequenceMatcher(None, a, b).ratio() >= SAME_DISTRICT
                      and all((w in a) == (w in b) for w in DIRECTIONS))


class Listed:
    """IBM's table, asked about one lease."""
    def __init__(self, rows: list[dict]):
        self.districts: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
        for r in rows:
            self.districts[_key(r['state'])][r['district']][mineral(r['mineral'])] += int(r['leases'])

    def find(self, state: str, district: str, kind: str) -> tuple[str, int | None]:
        here, kind = self.districts.get(_key(state), {}), mineral(kind)
        other = next((v for k, v in OTHER_NAMES.get(state.title(), {}).items() if _key(k) == _key(district)), [])
        names = {_key(district), *(_key(p) for p in [*re.split(r'[()/]', district), *other] if _key(p))}
        same = [d for d in here if _key(d) in names] if other else [d for d in here if any(alike(_key(d), n) for n in names)]
        n = sum(here[d][kind] for d in same)
        if n:
            return IN_DISTRICT, n
        return (IN_STATE if any(c[kind] for c in here.values()) else NOT_LISTED), None


# ── people ───────────────────────────────────────────────────────────────────

def holder(name: str | None, kind: str | None) -> str | None:
    """The registered company or public body that holds the lease, by its name alone: the column also has addresses,
    phone numbers, partners and earlier owners. A person's or a family firm's name is left out."""
    text = ' '.join((name or '').split())
    parts = [t for p in re.split(r'\bM\s*/\s*s\.?\s*|/(?![A-Z]{4}\b)', text, flags=re.I) if (t := (p or '').strip(' ,.-'))]
    for part in parts:
        if m := REGISTERED.match(part):
            found = m[0]
            if found.count('(') > found.count(')'):        # A Person (The Company Ltd)
                found = found[found.rindex('(') + 1:]
            return found.strip(' ,(.')
    if parts and ('PSU' in (kind or '') or PUBLIC.search(parts[0])):
        return parts[0].split(',')[0].strip()
    return None


def _own(text: str | None) -> set[str]:
    return set(re.findall(r'[a-z]{3,}', (text or '').lower())) - NOT_A_NAME


def mine(name: str | None, held_by: str | None, company: str | None, places: str) -> str | None:
    """The mine's name, unless it can be a person's. Without a registered holder only a name made of the lease's own
    village, taluka and district is kept; with one, a name that repeats the partner or earlier owner beside it is not."""
    name = re.sub(r'\(?\s*\b(tr\.?|transferred)\s+from\b.*', '', name or '', flags=re.I).strip()
    words, near = _own(name), _own(places)
    if not name or re.search(r'\bprop\b|proprietor', name, re.I) or words & (_own(held_by) - _own(company) - near):
        return None
    from_here = bool(words) and all(any(difflib.SequenceMatcher(None, w, p).ratio() >= 0.8 for p in near) for w in words)
    if company:
        return None if re.fullmatch(r'(?:[A-Z][. ]+)+[A-Za-z]{4,}', name) and not from_here else name
    return name if from_here else None


# ── bake ─────────────────────────────────────────────────────────────────────

ADDED = {'kind': 'VARCHAR', 'holder': 'VARCHAR', 'mine': 'VARCHAR', 'ibm_2025': 'VARCHAR', 'ibm_leases_2025': 'BIGINT'}


def state_name(name: str) -> str:
    """A state as both sources can be counted by."""
    s = re.sub(r'\s*\(UT\)$', '', name.strip(), flags=re.I).title()
    return {'Tamilnadu': 'Tamil Nadu'}.get(s, s)


def bake() -> dict:
    con = pipeline.make_con()
    ibm_rows = sl.read_csv(IBM)
    listed = Listed(ibm_rows)
    out, on_map, in_ibm, misnamed = [], Counter(), Counter(), 0
    for gid, state, district, kind, held_by, psu, name, village, taluka in con.execute(
            f"""SELECT gid, state, district, mineral_na, name_of_le, psu_privat, mine_name, village_na, taluka
            FROM '{LEASES}'""").fetchall():
        company = holder(held_by, psu)
        said, n = listed.find(state, district, kind)
        out.append({'gid': gid, 'kind': KINDS.get(mineral(kind), (OTHER,))[0], 'holder': company,
                    'mine': mine(name, held_by, company, f'{village} {taluka} {district}'),
                    'ibm_2025': said, 'ibm_leases_2025': n})
        on_map[state_name(state)] += 1
        misnamed += district.title() == 'Kathua' and state_name(state) == 'Chhattisgarh'
    for r in ibm_rows:
        in_ibm[state_name(r['state'])] += int(r['leases'])
    flat = WORK / 'compared.json'
    pipeline.write_json(flat, out)
    schema = ', '.join(f"{c}: '{t}'" for c, t in {'gid': 'VARCHAR', **ADDED}.items())
    con.execute(f"""CREATE TABLE leases AS SELECT c.mine AS mine_name, c.holder, c.kind,
        l.* EXCLUDE (geometry, bbox, mine_name, {', '.join(PERSONAL)}), c.ibm_2025, c.ibm_leases_2025,
        ST_CollectionExtract(ST_MakeValid(l.geometry), 3) AS geometry
        FROM '{LEASES}' l JOIN read_json('{flat}', format = 'array', columns = {{{schema}}}) c USING (gid)""")
    ha = con.execute('SELECT sum(ST_Area_Spheroid(geometry)) / 1e4 FROM leases').fetchone()[0]
    return sl.publish(con, 'leases', SPEC, TILE_FIELDS, {
        'pulled_at': sl.CHECKED, 'hectares': round(ha), 'said': dict(Counter(r['ibm_2025'] for r in out)),
        'misnamed': misnamed, 'no_holder': sum(r['holder'] is None for r in out),
        'by_state': {s: [on_map[s], in_ibm[s]] for s in sorted(on_map | in_ibm, key=lambda s: -in_ibm[s])}}, WORK, max_zoom=13)


# ── register ─────────────────────────────────────────────────────────────────

SPEC = pipeline.LayerSpec(
    LAYER_ID, 'Mining leases (major minerals)', 'leases',
    'Land leased for mining iron ore, limestone, bauxite and other major minerals, as mapped in 2022. Coal is not here.',
    'economy', 'GSI (NGDR) and IBM', 'CC0-1.0',
    {'name': 'Geological Survey of India (NGDR)', 'url': 'https://geodataindia.gov.in/'},
    'Mining_Leases_Major', 'economy/mining-leases-major',
    ['mining lease', 'mining leases', 'mine', 'mines', 'mining area', 'quarry', 'iron ore', 'limestone', 'bauxite', 'manganese',
     'chromite', 'graphite', 'mineral', 'major minerals', 'IBM', 'NGDR', 'mining block'],
    source_url=LEASES_URL, source_org='Geological Survey of India (NGDR) and Indian Bureau of Mines', as_built=True)
TILE_FIELDS = ['mine_name', 'holder', 'mineral_na', 'kind', 'state', 'district', 'taluka', 'village_na', 'lease_area',
               'mode_of_gr', 'method_of_', 'mine_code', 'ibm_2025', 'ibm_leases_2025']
KINDS = {'limestone': ('Limestone', '#2B6CB0'), 'iron': ('Iron ore', '#B23A48'), 'bauxite': ('Bauxite', '#F28C28'),
         'manganese': ('Manganese ore', '#6B3FA0')}
OTHER = 'Other minerals'
COLOURS = {'column': 'kind', 'label': 'Mineral', 'classes': [
    *({'value': v, 'color': c} for v, c in KINDS.values()), {'value': OTHER, 'color': '#12804A'}]}
IBM_PAGE = 'https://ibm.gov.in/'


def notes(s: dict) -> str:
    said, by = s['said'], s['by_state']
    short = [f'{st} ({a} of {b})' for st, (a, b) in by.items() if b >= 10 and a < 0.85 * b]
    more = [f'{st} ({a} against {b})' for st, (a, b) in by.items() if b >= 10 and a > 1.15 * b]
    none = [st for st, (a, _) in by.items() if not a]
    return (f"{s['rows']:,} leases, about {s['hectares']:,} hectares, from the 2022 map of the Geological Survey of India's "
            'National Geoscience Data Repository, collected by ramSeraph (DataMeet). No newer map is open to all. '
            'An older government map '
            'with no date has some leases that are not here. Nothing shows if they still run, so we left them out. Coal, '
            'atomic minerals and minor minerals such as sand and building stone are not here. '
            f"We compared it with the Indian Bureau of Mines' list of 31 March 2025 ({IBM_PAGE}), which counts {IBM_LEASES:,} "
            f'leases and {IBM_HA:,} hectares. That list gives only the number of leases of each mineral in each district, so '
            f"it cannot say whether one lease is still running. ibm_2025 says what it shows: for {said.get(IN_DISTRICT, 0):,} "
            f"leases the mineral is still leased in that district, for {said.get(IN_STATE, 0):,} only in other districts of "
            f"the state, and for {said.get(NOT_LISTED, 0):,} nowhere in the state. ibm_leases_2025 is the number of leases "
            'it counts there. '
            f"The map has clearly fewer leases than the 2025 list in {', '.join(short)}, and none in {' and '.join(none)}. "
            f"It has more in {', '.join(more)}, where leases have probably ended since. "
            f"{s['misnamed']:,} leases in Chhattisgarh have the district Kathua, which is in Jammu and Kashmir: that is how the "
            'source has them. holder is given only for registered companies and public bodies. Names of people and family '
            "firms, mine names that may be a person's, and all phone numbers, emails and addresses, "
            'are left out. Check with the state mining department before you rely on a boundary.')


if __name__ == '__main__':
    pipeline.run_cli(SPEC, {
        'fetch': lambda a: pipeline.download(LEASES_URL, LEASES), 'ibm': lambda a: ibm(), 'bake': lambda a: bake(),
        'register': lambda a: sl.register(SPEC, notes, COLOURS, 'NGDR 2022; IBM list of 31 March 2025')}, doc=__doc__)
