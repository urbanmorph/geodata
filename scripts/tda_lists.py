"""Read the tribal development area lists into rows, as published.

1. The Ministry of Tribal Affairs "State wise ITDP / ITDA Area Statement (As on 1.6.2016)"
   (https://stcmis.gov.in/Documents/StatewiseITDPITDAArea.pdf): every ITDP/ITDA with its district(s) and
   the number (or, for Himachal Pradesh and Rajasthan, the names) of blocks, tehsils or mandals it covers.
   'A' rows are the Ministry's record, 'B' rows further agencies reported by the state (listed_by).

Each parser returns plain rows; checks compare them with the totals the source prints.
"""
from __future__ import annotations

import re

GAP = re.compile(r'\s{2,}')
STATE = re.compile(r'^\s*(\d+)\s+([A-Z][A-Z &]+[A-Z])\s*$')
AGENCY = re.compile(r'^\s*(?:(?P<ab>[AB])\s+)?(?P<sl>\d+)\s+(?P<rest>\S.*)$')
TOTAL = re.compile(r'^\s*Total\b', re.I)
# A line where the agency's name runs into its district with one space (the source's layout).
JOINED = {'Jawadhu Hills, Jamunamarathur HQ Tiruvannamalai': ['Jawadhu Hills, Jamunamarathur HQ', 'Tiruvannamalai']}
UNIT_COLUMN = 60     # continuation text starting this far right is a unit name, not a district
# A district printed between two agencies that belongs to the later one (checked: Dharamjaigarh is in
# Raigarh district, Daundi Lohara in Balod): (state, district) -> agency.
BELONGS_TO = {('Chhattisgarh', 'Raigarh'): 'Dharamjaigarh'}


def _title(state: str) -> str:
    return ' '.join(w.capitalize() for w in state.split())


def parse_statement(text: str) -> list[dict]:
    rows: list[dict] = []
    state, listed_by = '', 'MoTA'
    pending: list[dict] = []          # agencies printed without a district (it follows on its own line)
    shared = ''                       # a district printed alone, between agencies that share it
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('TRIBAL MAJORITY'):         # states listed by area only, no agencies
            break
        if not s or s.startswith(('Page ', 'Sl. No.', 'Administrative')) or re.fullmatch(r'[\d\s]+', s):
            continue
        st = STATE.match(line)
        if st:
            state, listed_by, pending, shared = _title(st.group(2)), 'MoTA', [], ''
            continue
        if TOTAL.match(line) or s.startswith(('NORTH EASTERN', 'TRIBAL MAJORITY', 'Grand Total', 'Note')):
            pending = []
            continue
        if not state:
            continue
        a = AGENCY.match(line)
        if a:
            if a.group('ab'):
                listed_by = 'MoTA' if a.group('ab') == 'A' else 'State'
            rest = a.group('rest').strip()
            fields = GAP.split(rest)
            fields = JOINED.get(fields[0], [fields[0]]) + fields[1:]
            name, district = fields[0], fields[1] if len(fields) > 1 else ''
            units = fields[2] if len(fields) > 2 else ''
            row = {'state': state, 'listed_by': listed_by, 'sl': a.group('sl'), 'agency': name,
                   'district': district, 'units': units}
            if not district and shared and rows and rows[-1]['district'] == shared:
                row['district'] = shared            # printed between two agencies: it is both's
            elif not district:
                pending.append(row)
            else:
                pending, shared = [], ''
            rows.append(row)
            continue
        fields = GAP.split(s)
        indent = len(line) - len(line.lstrip())
        if pending and len(fields) == 1 and indent < UNIT_COLUMN:
            for p in pending:
                p['district'] = fields[0]
            pending, shared = [], fields[0]
            continue
        if not rows or rows[-1]['state'] != state:
            continue
        last = rows[-1]
        if indent >= UNIT_COLUMN:                       # a further unit name of the last agency
            if not fields[0].lower().startswith('sub total'):
                last['units'] = f"{last['units']} {fields[0]}".strip() if last['units'].endswith(',') \
                    else f"{last['units']}, {fields[0]}".strip(', ')
        else:                                           # a further district of the last agency
            rows.append({**last, 'district': fields[0], 'units': fields[1] if len(fields) > 1 else ''})
    for r in rows:
        owner = BELONGS_TO.get((r['state'], r['district']))
        if owner and r['agency'] != owner:
            first = next(x for x in rows if x['state'] == r['state'] and x['agency'] == owner)
            r.update(agency=owner, sl=first['sl'], listed_by=first['listed_by'])
    return rows


def statement_totals(text: str) -> dict[str, int]:
    """{state: number of ITDPs the 'Total' line prints} (0 where it says there is none)."""
    out, state = {}, ''
    for line in text.splitlines():
        st = STATE.match(line)
        if st:
            state = _title(st.group(2))
            continue
        if state and TOTAL.match(line):
            n = re.search(r'(\d+)\s*(?:ITD[PA]s?|1TD[PA]s?|S?ITDPs)', line)
            out[state] = 0 if 'no ITDP' in line else (int(n.group(1)) if n else None)
    return out


def agency_counts(rows: list[dict]) -> dict[str, int]:
    out: dict[str, set] = {}
    for r in rows:
        out.setdefault(r['state'], set()).add((r['listed_by'], r['sl'], r['agency']))
    return {k: len(v) for k, v in out.items()}


# ── Odisha: TSP blocks by district and ITDA (ST & SC Development Dept., 2024) ─────────────────────

NUMBERED = re.compile(r'(\d+)\.\s*([A-Za-z][^0-9]*?)\s*(?=\d+\.|$)')


def parse_odisha(text: str) -> list[dict]:
    """Up to three numbered cells a line, left to right: district, ITDA, block. A line with two is
    (ITDA, block); with one, a block."""
    rows, district, itda = [], '', ''
    for line in text.splitlines():
        cells = [name.strip() for _, name in NUMBERED.findall(line)]
        if not cells:
            continue
        if len(cells) == 3:
            district, itda = cells[0], cells[1]
        elif len(cells) == 2:
            itda = cells[0]
        if district and itda:
            rows.append({'district': district, 'itda': itda, 'block': cells[-1]})
    return rows


# ── Telangana: ITDA Eturnagaram scheduled and non-scheduled villages (2016) ───────────────────────

MANDAL = re.compile(r'^\s*(?:\(\d+\)\s*)?([A-Z][A-Z .]+?)\s+MANDAL\s*\((NON-)?SCHEDULED VILLAGES\)', re.I)


def parse_eturnagaram(text: str) -> list[dict]:
    rows, mandal, scheduled = [], '', True
    for line in text.splitlines():
        m = MANDAL.match(line)
        if m:
            mandal, scheduled = m.group(1).strip().title(), not m.group(2)
            continue
        fields = GAP.split(line.strip())
        if not (mandal and len(fields) >= 3 and fields[0].isdigit() and re.search('[A-Z]', fields[2])):
            continue
        code, remark = '', ''
        for f in fields[3:]:
            if re.fullmatch(r'[\s"()]+', f):          # a ditto mark repeating the remark above
                continue
            if f.isdigit():
                code = f
            elif not re.fullmatch(r'-+', f):
                remark = f
            break
        village = re.sub(r'[\s(]*"[\s")]*$', '', fields[2]).strip()     # a trailing ditto mark
        rows.append({'mandal': mandal, 'gram_panchayat': fields[1], 'village': village,
                     'mandal_code': code, 'scheduled': scheduled, 'remark': remark})
    return rows


# ── Rajasthan: MADA pockets, MADA clusters and the Sahariya area, village by village ──────────────

RAJ_TYPE = {'mada_pocket': 'MADA pocket', 'mada_cluster': 'MADA cluster', 'pvtg_area': 'PVTG area'}


def parse_rajasthan(data: dict) -> list[dict]:
    """The Tribal Area Development Department's unit pages (tad.rajasthan.gov.in): each lists its
    villages with the 2011 Census code; a 'Total (tehsil)' row closes each tehsil's villages."""
    out = []
    for u in data['units']:
        table = data['rows'][u['href'].rstrip('/').split('/')[-1]]
        district, unit, tehsil, block = '', '', '', []
        for row in table:
            head = ' '.join(row)
            if row and row[0].startswith('District'):
                district = (row[1] if len(row) > 1 and row[0] == 'District' else row[0][8:]).strip()
                named = re.search(r'Name\s*:\s*(.+)$', head)
                unit = named.group(1).strip() if named else ''
            elif row and row[0] == 'Tehsil':
                tehsil = row[1].strip()
                unit = unit or tehsil
            elif len(row) >= 6 and row[0].isdigit() and re.fullmatch(r'\d{5,6}', row[2]):
                block.append({'type': RAJ_TYPE[u['type']], 'unit': unit, 'district': district, 'tehsil': tehsil,
                              'village': row[1], 'census_2011': row[2].zfill(6), 'total_population': row[3],
                              'st_population': row[4], 'source_url': u['href']})
            else:
                sub = re.match(r'Total\s*\((.+)\)', head.strip())
                for v in block:
                    if sub:
                        v['tehsil'] = sub.group(1).strip()
                out += block
                block = []
        out += block
    return out


# ── Maharashtra: MADA pockets and clusters (mini-MADA), village by village (TRTI Pune) ────────────

TRTI_HEAD = re.compile(r'^\s*(Mada Pocket|Cluster) Name\s*:\s*(.+?)\s{2,}ITDP Name\s*:\s*(.+?)\s*$')
TRTI_ROW = re.compile(r'^\s*\d+\s+(.+?)\s+(\d{6})\s+(\d+)\s+(\d+)\s+[\d.]+\s*$')


def parse_trti_maharashtra(text: str, source_url: str) -> list[dict]:
    """TRTI Pune's statement of a district's MADA pockets or clusters: each unit's heading names it and its
    ITDP, then its villages with the 2011 Census code; '**' marks a village also in the ATSP area."""
    out, district, unit = [], '', None
    for line in text.splitlines():
        if d := re.search(r'District\s*:\s*(.+?)\s*\(\d+\)', line):
            district = d.group(1).strip()
        elif h := TRTI_HEAD.match(line):
            unit = {'type': 'MADA pocket' if h.group(1) == 'Mada Pocket' else 'MADA cluster',
                    'unit': h.group(2).strip(), 'itdp': h.group(3).strip(), 'district': district}
        elif unit and (r := TRTI_ROW.match(line)):
            name = r.group(1).strip()
            out.append({**unit, 'village': name.rstrip('*').strip(), 'atsp': name.endswith('**'),
                        'census_2011': r.group(2), 'total_population': r.group(3), 'st_population': r.group(4),
                        'source_url': source_url})
    return out
