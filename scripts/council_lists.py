"""Read the Assam autonomous council notifications into village rows (one CSV per council).

Each list is read as published: the village name exactly as notified, its constituency, district and
(where given) revenue circle. Whether the notification gives only part of a village ("(Moran Part)",
"(Bodo part)") is read from the name; the name itself is kept whole.

Sources (supporting-docs/autonomous-councils/sources, gitignored):
  moran_2026.pdf     Social Justice & Empowerment, eCF No.246773/770 (2026): 30 constituencies, 411 villages
  matak_2026.pdf     Social Justice & Empowerment, eCF No.246718/458 (2026): 30 constituencies, 358 villages
  bkwac_2025.pdf     Tribal Affairs (Plain), ECF No.513453/302 of 22 May 2025: villages by district
  deori_2022_report.pdf             SEC Assam report; notification TAD/BC/615/2018/171 of 22 June 2022
  thengal_kachari_2022_report.pdf   SEC Assam report; notification TAD/BC/16/09/40 of 21 April 2010

Run: python3 -u scripts/council_lists.py   (writes supporting-docs/autonomous-councils/lists/*.csv;
     a list whose rows are unchanged is not rewritten)
"""
from __future__ import annotations

import csv
import io
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'supporting-docs' / 'autonomous-councils' / 'sources'
LISTS = ROOT / 'supporting-docs' / 'autonomous-councils' / 'lists'
COLS = ['council', 'source_ref', 'constituency', 'district', 'circle', 'sl', 'village', 'name', 'part']

PART = re.compile(r'\s*\((?:[^()]*?part\b[^()]*|part[\s-]*[ivx\d]+)\)', re.I)
GAP = re.compile(r'\s{2,}')
# Lines that are never part of a village name: the signing officer's block, and column headers that the
# PDF splits over several lines ('Sl.' / 'Name of Village' / 'No.').
NOT_A_NAME = re.compile(r'^(\(?shri\b.*|.*\bIAS\b\s*|secretary to the govt.*|department of .*|dispur\b.*|'
                        r'guwahati\b.*|sl\.?|no\.?|name of (the )?(revenue )?village.*|revenue\s*circle|'
                        r'circle( office)?)$', re.I)


def split_part(village: str) -> tuple[str, bool]:
    """('Gelapukhuri', True) for 'Gelapukhuri (Moran Part)', the marker wherever it stands ('(Bodopart)'
    too); other brackets stay in the name."""
    m = PART.search(village)
    if not m:
        return village.strip(), False
    return f'{village[:m.start()].rstrip()} {village[m.end():].lstrip()}'.strip(), True


def _join(*parts: str) -> str:
    return re.sub(r'\s+', ' ', ' '.join(p for p in parts if p)).strip()


def _table(text: str, header: re.Pattern, row: re.Pattern, fields, stop: re.Pattern) -> list[dict]:
    """A layout table whose village cell may wrap onto lines above and below its numbered line.

    Text lines between two numbered lines go to the earlier row, unless the later row's village cell is
    empty (its text was set above and below the number line), in which case they open that row."""
    rows: list[dict] = []
    context: dict = {}
    orphans: list[str] = []
    pending_header = False
    for line in text.splitlines():
        s = line.strip()
        if stop.search(line):
            break
        if not s or re.fullmatch(r'(page \d+ of \d+|\d+|[A-Z0-9/()\-. ]*department[^a-z]*|.*I/\d+/\d{4})', s, re.I):
            continue
        h = header(line, context)
        if h:
            pending_header = h == 'open'
            orphans = []
            continue
        if re.match(r'^\s*sl\.?\s*no|^\s*circle\s*$|^\s*\.\s*$', s, re.I) or NOT_A_NAME.match(s):
            pending_header = False      # the column header closes a constituency name
            continue
        if pending_header and not row.match(line):
            context['constituency'] = _join(context['constituency'], s)
            continue
        m = row.match(line)
        if m:
            cells = fields(GAP.split(m.group('rest').strip()))
            if cells['village']:
                if rows and orphans:
                    rows[-1]['village'] = _join(rows[-1]['village'], *orphans)
                orphans = []
            else:
                cells['village'] = _join(*orphans)
                orphans = []
            rows.append({**context, 'sl': m.group('sl'), **cells})
        elif rows or orphans:
            orphans.append(s)
    if rows and orphans:
        rows[-1]['village'] = _join(rows[-1]['village'], *orphans)
    return rows


def parse_moran(text: str) -> list[dict]:
    def header(line, ctx):
        m = re.search(r'Name of the Constituency:\s*(.+)$', line)
        if m:
            ctx['constituency'] = m.group(1).strip()
            return 'open'

    def fields(cells):
        if len(cells) == 2:
            return {'village': '', 'circle': cells[0], 'district': cells[1]}
        return {'village': ' '.join(cells[:-2]), 'circle': cells[-2], 'district': cells[-1]}

    return _table(text, header, re.compile(r'^\s{10,}(?P<sl>\d+)\s{3,}(?P<rest>\S.*)$'), fields,
                  re.compile(r'^\s*\d+\.\s+The\s|^\s*Copy to|^\s*Memo', re.I))


def parse_matak(text: str) -> list[dict]:
    def header(line, ctx):
        m = re.search(r'Constituency Name\s*:\s*(.+)$', line)
        if m:
            ctx['constituency'] = m.group(1).strip()
            return 'open'

    def fields(cells):
        if len(cells) == 2:
            return {'district': cells[0], 'village': '', 'circle': cells[1]}
        return {'district': cells[0], 'village': ' '.join(cells[1:-1]), 'circle': cells[-1]}

    return _table(text, header, re.compile(r'^\s{5,}(?P<sl>\d+)\s{3,}(?P<rest>\S.*)$'), fields,
                  re.compile(r'^\s*\d+\.\s+The\s|^\s*Copy to|^\s*Memo', re.I))


def parse_bkwac(text: str) -> list[dict]:
    def header(line, ctx):
        m = re.match(r'^\s*\d+\s*[-–]\s*(.+?)\s+District\s*$', line)
        if m:
            ctx['district'] = re.sub(r'\s+', ' ', m.group(1)).strip()
            ctx['constituency'] = ''
            return 'district'

    def fields(cells):
        if len(cells) == 1:
            return {'village': '', 'circle': cells[0]}
        return {'village': ' '.join(cells[:-1]), 'circle': cells[-1]}

    rows = _table(text, header, re.compile(r'^\s{5,}(?P<sl>\d+)(?:\.\s+|\s{2,})(?P<rest>\S.*)$'), fields,
                  re.compile(r'^\s*Memo\b|Copy to', re.I))
    return rows


NUMBERED = re.compile(r'(?:^|\s)(\d+)\.\s+(.+?)(?=\s+\d+\.\s|$)')


def parse_deori(text: str) -> list[dict]:
    start = text.find('notified as follows')
    end = text.find('Sd/-', start)
    rows, ctx = [], {}
    for line in text[start:end].splitlines()[1:]:
        s = line.strip()
        con = re.match(r'^\d+\.?\s+(.*constitu\w*.*)$', s, re.I)
        if con:
            ctx = {'constituency': con.group(1).strip(), 'district': ''}
            continue
        if ctx and re.search(r'\bDistrict$', s):
            ctx['district'] = re.sub(r'\s*District\b', '', s).replace(' / ', '/').strip()
            continue
        if not ctx or not re.match(r'^\d+\.', s):
            continue
        for sl, name in NUMBERED.findall(s):
            rows.append({**ctx, 'circle': '', 'sl': sl, 'village': name.strip().rstrip(',').strip()})
    return rows


def parse_tkac(text: str) -> list[dict]:
    """Constituencies at the left margin, numbered villages in a right column. A constituency name may
    wrap ("(Women)" on the next line), and its first village may be printed just above its name."""
    start = text.find('notified as follows')
    end = text.find('PHANGCHO', start)
    rows, district, constituency = [], '', ''
    con_row = re.compile(r'^\s{0,5}\d+\s+(?P<con>\S.*?)\s{2,}(?P<sl>\d+)\s+(?P<v>\S.*)$')
    con_wrap = re.compile(r'^\s{3,}(?P<more>\([^)]*\))\s{2,}(?P<sl>\d+)\s+(?P<v>\S.*)$')
    vil_row = re.compile(r'^\s{4,}(?P<sl>\d+)\s+(?P<v>\D.*)$')
    for line in text[start:end].splitlines():
        d = re.match(r'^\s*NAME OF DISTRICT\s*:\s*(.+)$', line)
        if d:
            district = d.group(1).strip().title()
            continue
        m = con_row.match(line)
        if m:
            constituency = m.group('con').strip()
            first = int(m.group('sl'))
            # villages 1..first-1 printed above the name belong to this constituency
            k = first - 1
            if k and len(rows) >= k and [int(r['sl']) for r in rows[-k:]] == list(range(1, first)):
                for r in rows[-k:]:
                    r['constituency'] = constituency
        else:
            w = con_wrap.match(line)
            if w and rows:
                old = constituency
                constituency = f"{constituency} {w.group('more')}"
                for r in rows:
                    if r['constituency'] == old and r['district'] == district:
                        r['constituency'] = constituency
                m = w
            else:
                m = vil_row.match(line)
        if m and district and constituency:
            rows.append({'district': district, 'constituency': constituency, 'circle': '', 'sl': m.group('sl'),
                         'village': m.group('v').strip()})
    return rows


# ── lists transcribed by hand from scanned gazettes (transcribed/*.csv, read as printed) ─────────────

# The 2005 Rabha Hasong gazette names revenue circles only; each lies in one district.
RABHA_HASONG_DISTRICTS = {'Palashbari': 'Kamrup', 'Chaigaon': 'Kamrup', 'Boko': 'Kamrup', 'Rongjuli': 'Goalpara',
                          'Dudhnoi': 'Goalpara', 'Matia': 'Goalpara', 'Balijana': 'Goalpara', 'Lakhipur': 'Goalpara'}


def parse_rabha_hasong(tables: list[list[dict]]) -> list[dict]:
    return [{'district': RABHA_HASONG_DISTRICTS[r['circle']], 'constituency': '', 'circle': r['circle'],
             'sl': r['sl_no'], 'village': r['name']} for r in tables[0]]


# The 2005 Tiwa gazette names circles only. Lanka circle is in Hojai (carved from Nagaon in 2015); the
# satellite rows printed without a circle are all in Sonapur-area panchayats (Nartap, Tetelia, Kamarkuchi,
# Barkhat, Hahara, Dhupguri, Khetri, Sonapur, Baruabari), Kamrup Metro.
TIWA_DISTRICTS = {'Mayang': 'Morigaon', 'Bhuragaon': 'Morigaon', 'Lahorighat': 'Morigaon', 'Marigaon': 'Morigaon',
                  'Mikirbheta': 'Morigaon', 'Roha': 'Nagaon', 'Raha': 'Nagaon', 'Nagaon Sadar': 'Nagaon',
                  'Kampur': 'Nagaon', 'Samuguri': 'Nagaon', 'Lanka': 'Hojai', 'Sonapur': 'Kamrup(Metro)',
                  '': 'Kamrup(Metro)'}


def parse_tiwa(tables: list[list[dict]]) -> list[dict]:
    """The 2005 core and satellite areas, then the villages E.340223/313 (3 August 2024) adds, whole or part."""
    rows = [{'district': TIWA_DISTRICTS[r['circle']], 'constituency': '', 'circle': r['circle'], 'sl': r['sl_no'],
             'village': r['name'], 'area': f"{r['area']} area"} for r in tables[0]]
    added = tables[1] if len(tables) > 1 else []
    return rows + [{'district': r['district'], 'constituency': '', 'circle': r['circle'], 'sl': r['sl_no'],
                    'village': r['name'], 'area': 'added by E.340223/313, 3 August 2024'} for r in added]


def parse_mising(tables: list[list[dict]]) -> list[dict]:
    """The 10 January 2025 list, then each later notification in order: a village deleted, or moved to
    another constituency (named in the amendment, which must name the same village)."""
    rows = {(r['constituency_no'], r['sl_no']): {
        'district': r['district'], 'constituency': f"{int(r['constituency_no']):02d}-{r['constituency']}",
        'circle': r['circle'], 'sl': r['sl_no'], 'village': r['village']} for r in tables[0]}
    for a in tables[1] if len(tables) > 1 else []:
        key = (a['constituency_no'], a['sl_no'])
        if key not in rows or (a['village'] and not rows[key]['village'].startswith(a['village'])):
            raise ValueError(f"Mising amendment {a['ref']}: no village {a['village']!r} at {key}")
        if a['action'] == 'delete':
            del rows[key]
        else:
            rows[key] = {**rows[key], 'constituency': f"{int(a['to_constituency_no']):02d}-{a['to_constituency']}",
                         'circle': a['circle'], 'district': a['district'], 'area': f"as modified by {a['ref']}"}
    return list(rows.values())


def parse_sonowal(tables: list[list[dict]]) -> list[dict]:
    """The 6 Sep 2024 list, as modified by the 27 Dec 2024 order (which marks villages 'Sonowal part' and,
    once, names a different revenue village). A row the gazette printed twice is counted once."""
    sep, dec = tables[0], tables[1]
    later = {(r['constituency_no'], r['sl_no']): r for r in dec}
    seen, rows = set(), []
    for r in sep:
        key = (r['constituency_no'], r['sl_no'], r['revenue_name'], r['local_names'])
        if key in seen:
            continue
        seen.add(key)
        r = later.get(key[:2], r)
        part = bool(PART.search(r['local_names']))
        rows.append({'district': r['district'], 'constituency': f"{r['constituency_no']}-{r['constituency']}",
                     'circle': '', 'sl': r['sl_no'],
                     'village': f"{r['revenue_name']} (Sonowal part)" if part else r['revenue_name']})
    return rows


GENERIC = re.compile(r'\b(gaon|goan|gaun|grant|village|n\.?\s?c\.?)(?=\W|$)|\((?:ct|og)\)', re.I)


def match_name_form(name: str) -> str:
    """The name with the generic words Assam lists add or leave out ('Gaon', 'Grant', 'N.C.', '(CT)'),
    for matching only; the published name is never changed."""
    short = re.sub(r'\s+', ' ', GENERIC.sub(' ', name)).strip(' .,')
    return short if re.search(r'[a-z]', short, re.I) else name


def check_count(council: str, rows: list, expected: int | None) -> None:
    if expected is not None and len(rows) != expected:
        raise ValueError(f'{council}: read {len(rows)} villages, the notification lists {expected}')


# council: (source file, parser, source reference, villages the notification declares)
SOURCES = {
    'Moran': ('moran_2026.pdf', parse_moran, 'Assam SJ&E eCF No.246773/770 (2026)', 411),
    'Matak': ('matak_2026.pdf', parse_matak, 'Assam SJ&E eCF No.246718/458 (2026)', 358),
    'Bodo Kachari Welfare': ('bkwac_2025.pdf', parse_bkwac, 'Assam TA(P) ECF No.513453/302, 22 May 2025', None),
    'Deori': ('deori_2022_report.pdf', parse_deori, 'Assam WPT&BC TAD/BC/615/2018/171, 22 June 2022', None),
    'Thengal Kachari': ('thengal_kachari_2022_report.pdf', parse_tkac,
                        'Assam WPT&BC TAD/BC/16/09/40, 21 April 2010', None),
    # scanned gazettes, transcribed by hand from the page images (transcribed/, gitignored with the sources)
    'Rabha Hasong': (('rabha_hasong.csv',), parse_rabha_hasong,
                     'Assam Gazette No.192, 17 May 2005, TAD/BC/135/2005/10 (core area)', 779),
    # 1,575 villages as notified; the July 2026 amendment deletes two
    'Mising': (('mising_p01-13.csv+mising_p14-26.csv+mising_p27-39.csv+mising_p40-52.csv', 'mising_amendments.csv'),
               parse_mising, 'Assam TA(P) ECF No.293103/1076, 10 January 2025 (Assam Gazette No.32)', 1573),
    # 415 villages in 2005 (262 core, 153 satellite) and 113 added by E.340223/313 (Assam Gazette No.366, 2024)
    'Tiwa': (('tiwa.csv', 'tiwa_2024.csv'), parse_tiwa,
             'Assam Gazette No.191, 17 May 2005, TAD/BC/134/2005/16', 528),
    'Sonowal Kachari': (('skac_villages_a.csv+skac_villages_b.csv', 'skac_dec2024.csv'), parse_sonowal,
                        'Assam TA(P) ECF No.292611/545, 6 Sep 2024, as modified by ECF No.292711/651, '
                        '27 Dec 2024', 701),
}
TRANSCRIBED = ROOT / 'supporting-docs' / 'autonomous-councils' / 'transcribed'


def pdf_text(path: Path) -> str:
    return subprocess.run(['pdftotext', '-layout', str(path), '-'], check=True, capture_output=True, timeout=300,
                          text=True).stdout


def transcribed(files: tuple) -> list[list[dict]]:
    """Each entry's rows; 'a.csv+b.csv' is one table transcribed in two halves."""
    tables = []
    for entry in files:
        rows = []
        for f in entry.split('+'):
            with (TRANSCRIBED / f).open(newline='') as fh:
                rows += list(csv.DictReader(fh))
        tables.append(rows)
    return tables


def rows_for(council: str) -> list[dict]:
    file, parse, ref, expected = SOURCES[council]
    raw = parse(transcribed(file) if isinstance(file, tuple) else pdf_text(SRC / file))
    check_count(council, raw, expected)
    out = []
    for r in raw:
        name, part = split_part(r['village'])
        out.append({'council': council, 'source_ref': f"{ref}, {r['area']}" if r.get('area') else ref,
                    'constituency': r.get('constituency', ''),
                    'district': r['district'], 'circle': r.get('circle', ''), 'sl': r['sl'],
                    'village': r['village'], 'name': name, 'part': part})
    return out


def write_csv(path: Path, rows: list[dict]) -> bool:
    """Write rows; False (nothing written) when the file already holds exactly these rows."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    if path.exists() and path.read_text() == buf.getvalue():
        return False
    tmp = path.with_suffix('.tmp')
    tmp.write_text(buf.getvalue())
    tmp.replace(path)
    return True


def main() -> None:
    LISTS.mkdir(parents=True, exist_ok=True)
    for council in SOURCES:
        rows = rows_for(council)
        slug = council.lower().replace(' ', '_')
        changed = write_csv(LISTS / f'{slug}.csv', rows)
        parts = sum(r['part'] for r in rows)
        print(f'{council}: {len(rows)} villages ({parts} part), {"written" if changed else "unchanged"}',
              flush=True)


if __name__ == '__main__':
    sys.exit(main())
