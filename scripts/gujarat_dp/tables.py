"""The three tables of a delimitation order, read from OCR'd page records (ocr.read_page):

  main     DP seat -> its taluka-panchayat (TP) seats, with 2011 populations   (11 columns)
  annex1   Annexure-1: DP seat number, name, taluka, reservation               (8 columns)
  annex2   Annexure-2: TP seat -> its numbered villages, taluka by taluka       (4 columns)

Numbers OCR'd from single Gujarati digits are often wrong (૬ reads as દુ, ૯ as હ), while seat numbers run 1..N,
so a number that does not fit the run is replaced by the next in it and reported."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .names import WARD, clean, reservation, similarity, to_int
from .translit import translit

KINDS = {'main': (10, 12), 'annex1': (7, 9), 'annex2': (3, 5)}      # column counts each table is drawn with
NCOLS = {'main': 11, 'annex1': 8, 'annex2': 4}
# "તાલુકા પંચાયતઃ X", "તાલુકા પંચાયતનું નામ - X", "તાલુકો: X", and OCR's પંચાચત / પચાયત
LETTER = '\u0a81\u0a82\u0a85-\u0acd\u0ae6-\u0aef'      # Gujarati letters, signs and digits, but not visarga
TALUKA_LABEL = re.compile(rf'તાલુક[ાો](?![{LETTER}])\s*[:ઃ]?\s*'
                          rf'(?:પ\u0a82?ચા[યચ]ત[\u0acd\u200c]*(?:નું\s*નામ)?(?![{LETTER}]))?'
                          r'[\s,:ઃ;\-–]+([\u0a85-\u0ab9][\u0a80-\u0ae5]*(?:\s+[\u0a85-\u0ab9][\u0a80-\u0ae5]+)?)')
LABEL_STOP = ('મત', 'મંડળ', 'પંચ', 'પચા', 'અ.નં', 'જિલ્લા', 'તાલુક', 'સમાવિ', 'ગામ')
TALUKA_LINE = re.compile(r'^તા\s*[.:ઃ]\s*(.+)$')
ANNEX2_HEAD = re.compile(r'ગામ(?:ના|નું|નુ|ોના|ોનાં|ોની)\s*(?:નામ|યાદી)')
TOTAL = re.compile(r'^[કફ]\s*[ુૂ]?\s*લ')
DP_NAME = re.compile(r'^(.*?)[,\s]+તા\s*[.:ઃ]?\s*(.+)$')
TP_CELL = re.compile(r'^\s*([^\s\-–.]{1,4})\s*[-–.]\s*(.+)$')


@dataclass
class Village:
    printed_no: int | None
    text: str
    page: int


@dataclass
class TPSeat:
    block: int                  # taluka block, in the order the annexure prints them
    taluka_label: str | None    # the taluka named above the block, as OCR read it
    no: int
    name: str
    page: int
    villages: list[Village] = field(default_factory=list)


@dataclass
class TPRow:
    no: int | None
    name: str
    population: int | None
    village_population: int | None


@dataclass
class DPRow:
    no: int
    name: str
    taluka_label: str
    page: int
    population: int | None = None
    sc_rank: int | None = None
    st_rank: int | None = None
    tps: list[TPRow] = field(default_factory=list)


@dataclass
class Annex1Row:
    no: int
    name: str
    taluka_label: str
    reservation: str
    sc_rank: int | None
    st_rank: int | None
    page: int


@dataclass
class Cell:
    text: str
    digits: str
    start: bool        # the cell begins on this band (a merged cell spans the bands below it)
    merged: bool       # the cell spans more than one band


def _header_text(t: dict) -> str:
    return ' '.join(c['text'] for c in t['cells'] if c['r0'] <= 3)


def _ncols(t: dict) -> int:
    return len(t['cols']) - 1


def _fits(kind: str, t: dict) -> bool:
    lo, hi = KINDS[kind]
    return lo <= _ncols(t) <= hi


def _header_kind(t: dict) -> str | None:
    h = _header_text(t)
    if _fits('main', t) and ('વસ્તી' in h or 'વસતી' in h) and 'મંડળ' in h and 'જિલ્લાનું' not in h:
        return 'main'
    if _fits('annex1', t) and ('ફાળવ' in h or 'પ્રકાર' in h):
        return 'annex1'
    if _fits('annex2', t) and (re.search(r'સમાવિ', h) or ANNEX2_HEAD.search(h)):
        return 'annex2'
    return None


def classify(records: list[dict]) -> dict[str, list[tuple[int, int]]]:
    """(page, table index) of each kind's tables. A table with no header continues the kind before it when it
    has that kind's shape; the main table ends at Annexure-1, and the order ends at the first wide table after
    Annexure-2 (some PDFs append a taluka panchayat order)."""
    out: dict[str, list] = {'main': [], 'annex1': [], 'annex2': []}
    last = None
    final = max((r['page'] for r in records), default=0)
    has_annex1 = any(_header_kind(t) == 'annex1' for r in records for t in r['tables'])
    for rec in sorted(records, key=lambda r: r['page']):
        if rec['page'] == final and len(records) > 1:
            continue                        # the last page is the seat map
        for ti, t in enumerate(rec['tables']):
            if _ncols(t) < 3 or len(t['rows']) < 2:
                continue                    # scraps (a stamp, a map's frame)
            kind = _header_kind(t)
            if out['annex2'] and kind is not None and kind != 'annex2':
                return out                  # a new order begins after Annexure-2
            if out['annex2'] and kind is None and _ncols(t) >= 9:
                return out
            if kind == 'main' and out['annex1'] or kind == 'annex2' and has_annex1 and not out['annex1']:
                kind = None
            if kind is None and last and not _is_list(t) and (
                    _fits(last, t) or last == 'annex2' and _ncols(t) <= 8      # stray rules add columns
                    or last == 'annex1' and 5 <= _ncols(t) <= 9):              # read from the right anyway
                kind = last
            if kind:
                out[kind].append((rec['page'], ti))
            if kind or _is_list(t):
                last = kind
    return out


def _is_list(t: dict) -> bool:
    """A table with a header of its own that is none of the three (the reservation lists after the main table)."""
    h = ' '.join(c['text'] for c in t['cells'] if c['r0'] <= 1)
    return 'મતદાર મંડળનો' in h and 'ગામ' not in h


def bands(t: dict, kind: str, own: bool = False, ref: list[int] | None = None) -> list[dict[int, Cell]]:
    """Each band (row) of the table as {logical column: Cell}. A table drawn with a rule missing or a stray one
    is mapped onto the kind's columns by position: onto `ref` (the column rules of the last table of that kind
    drawn right), else spread evenly. Cells landing in one column are joined. own=True keeps its own columns."""
    n = NCOLS[kind]
    cols = t['cols']
    nb = len(t['rows']) - 1
    if own or len(cols) - 1 == n:
        logical = list(range(len(cols) - 1))
    elif ref and len(ref) - 1 == n:
        mids = [(a + b) / 2 for a, b in zip(cols, cols[1:])]
        logical = [max(0, min(n - 1, sum(1 for x in ref[1:-1] if x <= m))) for m in mids]
    else:
        x0, x1 = cols[0], cols[-1]
        logical = [min(n - 1, int((cols[i] - x0 + 5) / max(x1 - x0, 1) * n)) for i in range(len(cols) - 1)]
    out: list[dict[int, Cell]] = [{} for _ in range(nb)]
    for c in sorted(t['cells'], key=lambda c: (c['r0'], c['c0'])):
        lc = logical[c['c0']]
        for r in range(c['r0'], min(c['r1'], nb - 1) + 1):
            new = Cell(clean(c['text']), c.get('digits', ''), r == c['r0'], c['r1'] > c['r0'])
            old = out[r].get(lc)
            if old is not None and old.start and new.start:
                new = Cell(clean(f'{old.text} {new.text}'), f'{old.digits}{new.digits}', True,
                           old.merged or new.merged)
            out[r][lc] = new
    return out


def _num(cell: Cell | None) -> int | None:
    if cell is None:
        return None
    return to_int(cell.digits) if cell.digits.strip() else to_int(cell.text)


def _next_no(read: int | None, expected: int, what: str, page: int, issues: list) -> int:
    if read is not None and read != expected:
        issues.append({'page': page, 'issue': f'{what}: seat number read {read}, expected {expected} (used)'})
    return expected


def is_garbage(text: str) -> bool:
    """OCR of something that is not a Gujarati name (a stamp, the map's legend): Latin, digits and marks."""
    letters = [ch for ch in text if ch.isalpha()]
    gujarati = [ch for ch in letters if '\u0a80' <= ch <= '\u0aff' and not ('\u0ae6' <= ch <= '\u0aef')]
    digits = sum(ch.isdigit() for ch in text)        # str.isdigit counts Gujarati digits too
    return len(text) > 60 or (bool(letters) and len(gujarati) < 0.7 * len(letters)) or \
        (digits > 3 and not WARD.search(text))


def _label(text: str) -> str | None:
    """The taluka a caption names (the last one in the text), or None."""
    found = None
    for m in TALUKA_LABEL.finditer(text or ''):
        words = m.group(1).split()
        if not words or words[0].startswith(LABEL_STOP) or len(words[0]) < 2:
            continue
        if len(words) > 1 and (words[1].startswith(LABEL_STOP) or len(words[1]) < 2):
            words = words[:1]
        found = clean(' '.join(words))
    return found


def _is_header(row: dict[int, Cell]) -> bool:
    joined = ' '.join(c.text for c in row.values())
    return any(w in joined for w in ('મતદાર', 'અ.નં', 'અ. નં', 'ગામના નામ', 'ગામનું નામ', 'ગામનુ નામ', 'ક્રમાંક'))


def _is_number_row(row: dict[int, Cell]) -> bool:
    """The row that numbers the columns (૧ ૨ ૩(૧) ...)."""
    texts = [row[k].text for k in sorted(row) if row[k].text]
    small = [t for t in texts if len(t) <= 6 and to_int(t) is not None and to_int(t) <= 12]
    return len(texts) >= 3 and len(small) >= 0.7 * len(texts) and (to_int(texts[0]) == 1 or to_int(texts[1]) == 2)


def read_annex2(items: list[tuple[int, int, dict]]) -> tuple[list[TPSeat], list[dict]]:
    """TP seats with their villages, in print order. items: (page, table index, table record)."""
    seats: list[TPSeat] = []
    issues: list[dict] = []
    block, label, cur = -1, None, None
    pending_label = None
    ref = None
    for page, _ti, t in items:
        if _ncols(t) == NCOLS['annex2']:
            ref = t['cols']
        rows = bands(t, 'annex2', ref=ref)
        lab = _label(t.get('above', ''))
        if lab:
            pending_label = lab
        first = True
        header = False                   # a header row was passed since the last seat began
        for row in rows:
            seat_c, name_c, vno_c, vname_c = (row.get(i) for i in range(4))
            if len(row) == 1 or (seat_c and seat_c.text and all(
                    c is seat_c or not c.text for c in row.values()) and len(seat_c.text) > 8):
                lab = _label(' '.join(c.text for c in row.values()))     # a caption row across the table
                if lab:
                    pending_label = lab
                continue
            if _is_header(row) or _is_number_row(row):
                lab = _label(' '.join(c.text for c in row.values()))
                if lab:
                    pending_label = lab
                header = True
                continue
            vtext = vname_c.text if vname_c and vname_c.start else ''
            if vtext and is_garbage(vtext):
                issues.append({'page': page, 'issue': f'Annexure-2: unreadable village cell dropped: {vtext[:40]!r}'})
                continue
            vno = _num(vno_c) if vno_c and vno_c.start else None
            if not vtext and vno_c and vno_c.start and re.search(r'[઀-૯]{2,}', vno_c.text):
                m = re.match(r'^\s*(\S{1,3})\s+(.+)$', vno_c.text)    # a lost rule: "૧ અડવાણા" in one cell
                if m:
                    vno, vtext = to_int(m.group(1)), m.group(2)
            if not vtext and vno is None and not (seat_c and seat_c.start and seat_c.text):
                continue
            seat_text = seat_c.text if seat_c and seat_c.start else ''
            name_text = name_c.text if name_c and name_c.start else ''
            starts_cell = bool((seat_c and seat_c.start) or (name_c and name_c.start))
            merged = bool((seat_c and seat_c.merged) or (name_c and name_c.merged))
            # the printed village number restarts at 1 in every seat: it decides when it is read
            vno_d = to_int(vno_c.digits) if vno_c and vno_c.start and vno_c.digits.strip() else None
            has_text = bool(name_text) or bool(seat_text and to_int(seat_text) is not None)
            if first and cur is not None and pending_label is None:
                # a page that opens mid-seat: the seat cell restarts at the page top
                same = name_text and similarity(translit(name_text), translit(cur.name)) > 0.8
                start = (has_text and not same and vno in (1, None)) or (vno_d == 1 and not same)
            elif vno_d is not None and vno_d >= 2:
                start = False
            else:
                start = has_text or vno_d == 1 or (starts_cell and merged and vno_d is None and vno in (1, None))
            if cur is None:
                start = True
            first = False
            if start:
                read = _num(seat_c) if seat_text else None
                if pending_label is not None and cur is not None and read is not None and read == cur.no + 1:
                    pending_label = None         # numbering runs on: a caption repeated mid-taluka, or noise
                    expected = cur.no + 1
                elif pending_label is not None and (pending_label != label or block < 0):
                    block, label, expected = block + 1, pending_label, 1
                    pending_label = None
                elif cur is None or read == 1 and cur.no > 1 and header:
                    block, expected = block + 1, 1
                    if cur is not None:
                        label = None
                        issues.append({'page': page, 'issue': 'seat numbers restart at 1 with no taluka named'})
                else:
                    expected = cur.no + 1
                    pending_label = None
                no = _next_no(read, expected, f'Annexure-2 taluka block {block + 1}', page, issues)
                cur = TPSeat(block, label, no, name_text or seat_text, page)
                seats.append(cur)
                header = False
            if vtext or vno is not None:
                cur.villages.append(Village(vno, vtext, page))
    return seats, issues


def read_main(items: list[tuple[int, int, dict]]) -> tuple[list[DPRow], list[dict]]:
    """The main table: each DP seat with its taluka, TP seats and populations."""
    dps: list[DPRow] = []
    issues: list[dict] = []
    ref = None
    for page, _ti, t in items:
        if _ncols(t) == NCOLS['main']:
            ref = t['cols']
        for row in bands(t, 'main', ref=ref):
            no_c, name_c, tp_c = row.get(0), row.get(1), row.get(2)
            tp_text = tp_c.text if tp_c and tp_c.start else ''
            if _is_header(row) or _is_number_row(row):
                continue
            line = TALUKA_LINE.match(name_c.text) if name_c and name_c.start and name_c.text else None
            if line and dps and not dps[-1].taluka_label:
                dps[-1].taluka_label = clean(line.group(1))       # the taluka on its own row, under the name
            elif name_c and name_c.start and name_c.text and not line:
                m = DP_NAME.match(name_c.text)
                name, tal = (clean(m.group(1)), clean(m.group(2))) if m else (name_c.text, '')
                expected = dps[-1].no + 1 if dps else 1
                read = _num(no_c) if no_c and no_c.start else None
                no = _next_no(read, expected, 'main table', page, issues)
                dps.append(DPRow(no, name, tal, page))
            if not dps or not tp_text:
                continue
            ranks = any(row.get(i) and row[i].start and row[i].digits.strip() for i in (9, 10))
            if TOTAL.match(tp_text) or (ranks and not re.search(r'[0-9૦-૯]', tp_text)):
                dps[-1].population = _num(row.get(4))
                dps[-1].sc_rank, dps[-1].st_rank = _num(row.get(9)), _num(row.get(10))
                continue
            m = TP_CELL.match(tp_text)
            tp_no, tp_name = (to_int(m.group(1)), clean(m.group(2))) if m else (to_int(tp_text), tp_text)
            vpop_c = row.get(3)
            dps[-1].tps.append(TPRow(tp_no, tp_name, _num(row.get(4)),
                                     _num(vpop_c) if vpop_c and vpop_c.start else None))
    return dps, issues


def read_annex1(items: list[tuple[int, int, dict]]) -> tuple[list[Annex1Row], list[dict]]:
    out: list[Annex1Row] = []
    issues: list[dict] = []
    for page, _ti, t in items:
        rows = bands(t, 'annex1', own=True)
        n = _ncols(t)       # columns counted from the right: some orders leave out the serial column
        last = [r.get(n - 1) for r in rows if r.get(n - 1) and r[n - 1].text]
        if last and sum(to_int(c.text) is not None for c in last) > len(last) / 2:
            n += 1          # the last column holds numbers: the reservation column lies outside the rules found
        for row in rows:
            no_c, name_c, tal, sc, st, res_c = (row.get(n - k) for k in (6, 5, 4, 3, 2, 1))
            if not name_c or not name_c.text or not name_c.start or _is_number_row(row) or _is_header(row):
                continue
            res = reservation(res_c.text) if res_c and res_c.start else ''
            expected = out[-1].no + 1 if out else 1
            read = _num(no_c)
            if not res:
                if read not in (expected, expected + 1) or len(name_c.text) < 2:
                    continue
                issues.append({'page': page, 'issue': f'Annexure-1 seat {read} {name_c.text}: reservation '
                               f'unreadable ({res_c.text if res_c else ""!r})'})
            if read == expected + 1 and no_c and no_c.digits.strip():
                issues.append({'page': page, 'issue': f'Annexure-1: no row read for seat {expected}'})
                no = read                       # one seat skipped: the main table may still have it
            else:
                no = _next_no(read, expected, 'Annexure-1', page, issues)
            out.append(Annex1Row(no, name_c.text, tal.text if tal else '', res, _num(sc), _num(st), page))
    return out, issues
