"""Reconcile the two readings of each district's DP delimitation order into one checked village -> seat table.

Backbone: pass 2 (read from the page images): DP seat -> TP seats -> villages as printed. The main table's TP
seats are joined to Annexure-2's by name (some orders number Annexure-2 in their own order), by number only when
the name is unreadable. Every village row then gets an LGD code three ways:

  (a) pass 2's Gujarati name through pass 1's matcher (match.assign);
  (b) pass 1's own match for the same row, aligned by taluka, TP seat and village name;
  (c) pass 3, the polling-station lists, where a district has them: the seat they give an LGD village.

and a status: confirmed ((a) = (b) with a strong score, or (c) agrees), probable (one strong match, nothing
against it) or review (any disagreement, a weak score, other_taluka, a village in two seats the order does not
split, a TP seat in no DP seat). A review row has no final code: it is never guessed. review_log.csv holds the
third look (a person reading the cell crop); its decisions are applied on the next run.

Pure functions first (tested in scripts/test_gujarat_dp_reconcile.py), the district runner after them.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import time
from collections import Counter, defaultdict
from pathlib import Path

from . import census, checks, evidence, names
from .match import CLOSE, WEAK, Matcher, assign, latin_of, load_aliases
from .names import seat_name_similarity, similarity
from .translit import translit

VERSION = 3                       # bump when the logic changes: every district is redone
STRONG = ('exact', 'close', 'alias', 'qualifier')
JOIN_OK = 0.75                    # a main-table TP name this alike to an Annexure-2 name is the same seat
ALIGN_OK = 0.80                   # a pass 1 village name this alike to the backbone's is the same row
TOL = 0.0005                      # degrees (~50 m): gaps between LGD polygons smaller than this are closed
PASS3_TRUST = 0.80                # pass 3 is used only where it agrees this often with confirmed rows
PAREN = re.compile(r'\s*\([^)]*\)?')
NUMBER = re.compile(r'[-\s]*[0-9૦-૯]+\s*$')
PRELIMINARY = {'vadodara', 'gandhinagar'}       # the SEC site has only the preliminary order for these
FONT = '/System/Library/Fonts/Supplemental/Arial.ttf'     # crop labels (ImageMagick has no default font here)
NONE = {'code': '', 'name': '', 'score': 0.0, 'method': 'unmatched'}
LISTED = evidence.LISTED
OVERRIDES = Path(__file__).with_name('join_overrides.csv')
# Census figures are used only to check printed figures, never written out: in a clause (between ';') that names
# the Census (or 'pop'), every 3-5 digit figure is masked, and any number right after a Census label too; LGD and
# Census codes (6 digits), page, seat and ward numbers, and the year 2011 stay
CENSUS_CLAUSE = re.compile(r'census|\bpop\b', re.I)
CENSUS_LABELLED = re.compile(r'(census(?:\s+2011)?(?:\s+(?:population|figure|pop))?\s*[:=]?\s*)(\d+)', re.I)
FIGURE = re.compile(r'(?<![\d,])(\d{1,3}(?:,\d{3})+|\d{3,5})(?![\d])')
KEEP = {'2011', '2026'}
# strict (text copied from notes): every 3-5 digit figure is masked except a page, seat, ward or serial number
PERCENT = re.compile(r'(?<![\d.])(\d+\.\d+)\s*%')     # a precise difference beside the Census
TOLERANCE = {'0.5'}                                       # evidence.POP_TOL, written as such
NOT_A_FIGURE = re.compile(r'(?:\b(?:TP|DP|p|page|pages|ward|wards|No\.?|seat)\s*|\d-)$', re.I)


def _int(s) -> int | None:
    s = str(s or '').translate(names.GU_DIGITS).replace(',', '').strip()
    return int(s) if s.isdigit() else None


def _strip_note(s: str) -> str:
    return re.sub(r'\s*#.*$', '', s).strip()


def _census_clauses(text: str):
    """(clause, names the Census) for each part between ';' or line breaks, separators kept."""
    for part in re.split(r'(;|\n)', text):
        yield part, bool(CENSUS_CLAUSE.search(part))


def scrub_json(obj) -> str:
    """JSON text of obj with Census figures masked in its strings (numbers are left alone)."""
    def walk(x):
        if isinstance(x, str):
            return scrub_census(x, strict=True)
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, (list, tuple, set)):
            return [walk(v) for v in (sorted(x) if isinstance(x, set) else x)]
        return x
    return json.dumps(walk(obj), ensure_ascii=False, indent=1)


def census_leaks(text: str) -> list[str]:
    """The figures in text that scrub_census would mask (an emitted file must have none)."""
    out = []
    for part, census_named in _census_clauses(text):
        if census_named:
            out += [m.group(2) for m in CENSUS_LABELLED.finditer(part) if m.group(2) not in KEEP]
            out += [m.group(1) for m in _figures(part) if m.group(1) not in out]
            out += [m.group(1) + '%' for m in PERCENT.finditer(part) if m.group(1) not in TOLERANCE]
    return out


def _figures(text: str) -> list:
    """Matches of 3-5 digit figures that may be populations: not a year, nor a page, seat, ward or serial no."""
    return [m for m in FIGURE.finditer(text) if m.group(1) not in KEEP
            and not NOT_A_FIGURE.search(text[max(0, m.start() - 8):m.start()])]


def _strict(text: str) -> str:
    for m in reversed(_figures(text)):
        text = text[:m.start()] + '#' + text[m.end():]
    return text


def scrub_census(text: str, strict: bool = False) -> str:
    """Mask Census population figures in a text written out (notes copied from the review log quote some, also as
    unlabelled arithmetic: strict masks every figure but page, seat, ward and serial numbers, codes and years)."""
    if isinstance(text, str) and strict:
        text = _strict(text)
    if not isinstance(text, str) or not CENSUS_CLAUSE.search(text):
        return text
    out = []
    for part, census_named in _census_clauses(text):
        if census_named:
            part = CENSUS_LABELLED.sub(lambda m: m.group(1) + (m.group(2) if m.group(2) in KEEP else '#'), part)
            part = _strict(part)
            part = PERCENT.sub(lambda m: m.group(0) if m.group(1) in TOLERANCE else '#%', part)
        out.append(part)
    return ''.join(out)


# ---------------------------------------------------------------- backbone (pass 2)

def parse_raw_dp(text: str) -> dict:
    """pass2/<d>/raw_dp.txt: the main table (DP seat -> TP seats with their main-table names) and Annexure-1."""
    out = {'dps': [], 'annex1_rows': None, 'grand_total': None}
    for ln in text.splitlines():
        if not ln.strip():
            continue
        if ln.startswith('#GRANDTOTAL'):
            out['grand_total'] = _int((ln.split() + [''])[1])
        elif ln.startswith('#ANNEX1_ROWS'):
            out['annex1_rows'] = _int((ln.split() + [''])[1])
        elif not ln.startswith('#'):
            no, name, taluka, res, seats, total = [x.strip() for x in _strip_note(ln).split('|')]
            tps = []
            for s in seats.split(';'):
                t, n, nm = (s.split(':') + ['', ''])[:3]
                tps.append((t.strip(), _int(n), nm.strip()))
            out['dps'].append({'dp_no': int(no), 'name_gu': name, 'taluka_gu': taluka, 'reservation_gu': res,
                               'tps': tps, 'total': _int(total)})
    return out


def seat_sim(a: str, b: str) -> float:
    """Two printed TP seat names, with and without a bracketed suffix (વરસડા( ગોવિંદપુરી) = વરસડા) or a ward
    note (છત્રાલ-૧ વોર્ડ નં. ૧ થી ૧૨ = છત્રાલ-૧)."""
    if not a or not b or '?' in a or '?' in b:
        return 0.0

    def forms(s: str) -> set[str]:
        return {s, PAREN.sub('', s).strip(), names.parse_village(s).base} - {''}

    return max(seat_name_similarity(x, y) for x in forms(a) for y in forms(b))


def join_tps(main: list[tuple], annex: dict[tuple, str]) -> tuple[dict, list]:
    """Join the main table's TP seats (dp_no, taluka, no, name) to Annexure-2's {(taluka, no): name}, one to one,
    by name (the same number breaks ties); by number alone only where a name is unreadable ('?'). Returns
    ({annex key: {dp_no, main_no, main_name, sim, how}}, main seats left unjoined)."""
    joins, left = {}, []
    for t in sorted({k[0] for k in annex} | {x[1] for x in main}):
        ms = [x for x in main if x[1] == t]
        ks = [k for k in annex if k[0] == t]
        pairs = []
        for i, (_, _, no, nm) in enumerate(ms):
            for k in ks:
                sim = seat_sim(nm, annex[k])
                same = no is not None and no == k[1]
                unreadable = '?' in nm or '?' in annex[k]
                if sim >= JOIN_OK or (same and unreadable):
                    pairs.append((sim + (0.1 if same else 0.0), i, k, sim, same))
        used_m, used_k = set(), set()
        for _, i, k, sim, same in sorted(pairs, key=lambda p: (-p[0], p[1], p[2])):
            if i in used_m or k in used_k:
                continue
            used_m.add(i)
            used_k.add(k)
            dp, _, no, nm = ms[i]
            how = 'number_only' if sim < JOIN_OK else 'number' if same else 'name'
            joins[k] = {'dp_no': dp, 'main_no': no, 'main_name': nm, 'sim': round(sim, 3), 'how': how}
        # where this taluka's two tables number alike, a leftover pair with the same number and a related name
        # (ભાલેજ-૩ / ભાલેજ) is joined too, as number_weak (its rows are capped at probable)
        hows = [joins[k]['how'] for k in ks if k in joins]
        if hows and hows.count('number') >= 0.8 * len(hows):
            for i, (dp, _, no, nm) in enumerate(ms):
                k = (t, no)
                if i in used_m or k not in annex or k in used_k:
                    continue
                sim = seat_sim(NUMBER.sub('', nm), NUMBER.sub('', annex[k]))
                if sim >= 0.6:
                    used_m.add(i)
                    used_k.add(k)
                    joins[k] = {'dp_no': dp, 'main_no': no, 'main_name': nm, 'sim': round(sim, 3),
                                'how': 'number_weak'}
        # one seat left on each side with the same number, in a taluka whose two tables number alike, and names
        # that begin alike (હાંફ / હાફેશ્વર: the two tables name it differently): the same seat, joined as number_weak
        rest_m = [i for i in range(len(ms)) if i not in used_m]
        rest_k = [k for k in ks if k not in used_k]
        hows = [joins[k]['how'] for k in ks if k in joins]

        def initial(s: str) -> str:
            return names.key(translit(names.clean(s)))[:1]

        if (len(rest_m) == 1 and len(rest_k) == 1 and ms[rest_m[0]][2] == rest_k[0][1] and hows
                and hows.count('number') >= 0.8 * len(hows)
                and initial(ms[rest_m[0]][3]) == initial(annex[rest_k[0]]) != ''):
            dp, _, no, nm = ms[rest_m[0]]
            used_m.add(rest_m[0])
            joins[rest_k[0]] = {'dp_no': dp, 'main_no': no, 'main_name': nm,
                                'sim': round(seat_sim(nm, annex[rest_k[0]]), 3), 'how': 'number_weak'}
        left += [ms[i] for i in range(len(ms)) if i not in used_m]
    return joins, left


def numbered_split(village: str, tp_name: str) -> bool:
    """The order splits a big village between seats numbered after it (સરીગામ-૧, -૨, -૩) and lists the village
    under each, often without ward numbers: the village printed in a numbered seat of its own name is a part."""
    if not NUMBER.search(tp_name.strip()):
        return False
    base = NUMBER.sub('', names.parse_village(village).base).strip()
    return seat_sim(base, NUMBER.sub('', tp_name).strip()) >= 0.9


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def load_join_overrides(path: Path, slug: str) -> list[dict]:
    """join_overrides.csv lines of one district: where Annexure-2's TP list differs from the main table's."""
    return [o for o in _read_csv(path) if o['district'] == slug]


def override_joins(joins: dict, left: list, overrides: list[dict]) -> tuple[dict, list]:
    """Whole-seat overrides (no village_gu): Annexure-2 TP seat -> DP seat, standing for main-table TP seat(s)
    main_tp ('4/5'); those main-table seats are then joined, not left over."""
    joins = dict(joins)
    for o in overrides:
        if not o['village_gu']:
            joins[(o['taluka_gu'], int(o['annex_tp']))] = {
                'dp_no': int(o['dp_no']), 'main_no': o['main_tp'], 'main_name': '', 'sim': 0.0, 'how': 'override'}
    covered = {(int(o['dp_no']), o['taluka_gu'], n) for o in overrides for n in o['main_tp'].split('/')}
    return joins, [x for x in left if (x[0], x[1], str(x[2])) not in covered]


def override_rows(rows: list[dict], joins: dict, dps: dict, overrides: list[dict]) -> None:
    """Village overrides move one printed village to another DP seat and to the Annexure-2 seat joined to the
    main-table TP seat main_tp; every overridden row carries the override's note."""
    for o in overrides:
        t, tp, dp = o['taluka_gu'], int(o['annex_tp']), int(o['dp_no'])
        target = next((k for k, j in joins.items() if k[0] == t and j['dp_no'] == dp
                       and str(j['main_no']) == o['main_tp']), None)
        for r in rows:
            if r['taluka_gu'] != t or r['tp_no'] != tp or (o['village_gu'] and r['village_gu'] != o['village_gu']):
                continue
            if o['village_gu']:
                r.update(dp_no=dp, dp_name_gu=dps[dp]['name_gu'], dp_name_latin=dps[dp]['name_latin'],
                         tp_join='override', seat=f'{target[0]}:{target[1]}' if target else r['seat'])
            r['override_note'] = o['note']


def load_splits(path: Path | None, slug: str) -> list[dict]:
    """splits.csv lines of one district (older orders only; no file, no splits)."""
    return [s for s in _read_csv(path) if s['district'] == slug] if path else []


def apply_splits(rows: list[dict], dps: dict, splits: list[dict]) -> int:
    """A DP order that splits one TP seat between two DP seats (Dang: Ahwa TP 3 and 11) gives each part's
    population, not its villages: splits.csv names the DP seat of each printed village of such a seat (worked
    out from the populations, and logged as inferred). Sets those rows' DP seat; returns rows changed."""
    by_id = {s['row_id']: s for s in splits}
    n = 0
    for r in rows:
        s = by_id.get(r['id'])
        if s:
            dp = dps[int(s['dp_no'])]
            r.update(dp_no=dp['dp_no'], dp_name_gu=dp['name_gu'], dp_name_latin=dp['name_latin'], tp_join='split')
            n += 1
    return n


def backbone(p2: Path, overrides: list[dict] | None = None, splits: list[dict] | None = None) -> dict:
    """pass2/<d>/ -> DP seats, Annexure-2 TP seats joined to them (join_overrides.csv lines applied), and one row
    per printed village (a TP seat split between DP seats sends each village where splits.csv says)."""
    raw = parse_raw_dp((p2 / 'raw_dp.txt').read_text(encoding='utf-8'))
    meta = {int(r['dp_no']): r for r in _read_csv(p2 / 'dp_seats.csv')}
    vrows = _read_csv(p2 / 'tp_villages.csv')
    annex = {(r['taluka_gu'], int(r['tp_no'])): r['tp_name_gu'] for r in vrows}
    tal_latin = {r['taluka_gu']: r['taluka_latin'] for r in vrows}
    main = [(d['dp_no'], t, no, nm) for d in raw['dps'] for t, no, nm in d['tps']]
    joins, left = join_tps(main, annex)
    joins, left = override_joins(joins, left, overrides or [])
    dps = {}
    for d in raw['dps']:
        m = meta.get(d['dp_no'], {})
        dps[d['dp_no']] = {**d, 'name_latin': m.get('dp_name_latin', ''), 'reservation': m.get('reservation_en', ''),
                           'taluka_latin': m.get('taluka_latin', tal_latin.get(d['taluka_gu'], ''))}
    rows, seen = [], Counter()
    for r in vrows:
        key = (r['taluka_gu'], int(r['tp_no']))
        j = joins.get(key, {})
        rid = f"{r['taluka_latin']}:{r['tp_no']}:{r['village_order_no']}"
        seen[rid] += 1
        if seen[rid] > 1:
            rid += f'#{seen[rid]}'
        dp = dps.get(j.get('dp_no'), {})
        rows.append({'id': rid, 'dp_no': j.get('dp_no', ''), 'dp_name_gu': dp.get('name_gu', ''),
                     'dp_name_latin': dp.get('name_latin', ''), 'taluka_gu': r['taluka_gu'],
                     'taluka_latin': r['taluka_latin'], 'tp_no': key[1], 'tp_no_main': j.get('main_no', ''),
                     'tp_name_gu': r['tp_name_gu'], 'tp_join': j.get('how', 'none'),
                     'village_order_no': r['village_order_no'], 'village_gu': r['village_gu'],
                     'village_latin': r['village_latin'], 'ward_range': r['ward_range'],
                     'part': r['part'] == 'true' or numbered_split(r['village_gu'], r['tp_name_gu']),
                     'part_inferred': r['part'] != 'true' and numbered_split(r['village_gu'], r['tp_name_gu']),
                     'seat': f"{r['taluka_gu']}:{key[1]}"})
    override_rows(rows, joins, dps, overrides or [])
    apply_splits(rows, dps, splits or [])
    return {'dps': dps, 'annex': annex, 'joins': joins, 'left': left, 'rows': rows,
            'annex1_rows': raw['annex1_rows'], 'grand_total': raw['grand_total']}


# ---------------------------------------------------------------- the three looks

def _latin(text: str) -> str:
    return latin_of(names.parse_village(text).base)


def align(rows: list[dict], p1: list[dict]) -> list[int | None]:
    """For each backbone row, the index of pass 1's row for the same village (or None): same taluka, alike
    names, the same TP seat name preferred; one to one. Then rows still unpaired, district-wide, on names alone
    and more strictly (pass 1 sometimes put a block of seats under the wrong taluka)."""
    rl = [_latin(r['village_gu']) if '?' not in r['village_gu'] else '' for r in rows]
    pl = [_latin(p['village_gu']) for p in p1]
    by_t = defaultdict(list)
    for j, p in enumerate(p1):
        by_t[p['taluka']].append(j)
    got: list[int | None] = [None] * len(rows)
    used: set[int] = set()

    def take(cands):
        for _, i, j in sorted(cands, key=lambda c: (-c[0], c[1], c[2])):
            if got[i] is None and j not in used:
                got[i] = j
                used.add(j)

    cands = []
    for i, r in enumerate(rows):
        if not rl[i]:
            continue
        for j in by_t.get(r['taluka_lgd'], []):
            s = similarity(rl[i], pl[j])
            if s >= ALIGN_OK:
                cands.append((s + 0.15 * seat_sim(r['tp_name_gu'], p1[j]['tp_name']), i, j))
    take(cands)
    cands = []
    for i, r in enumerate(rows):
        if got[i] is not None or not rl[i]:
            continue
        for j, p in enumerate(p1):
            if j not in used and p['taluka'] != r['taluka_lgd']:
                s = similarity(rl[i], pl[j])
                if s >= 0.9:
                    cands.append((s + 0.15 * seat_sim(r['tp_name_gu'], p['tp_name']), i, j))
    take(cands)
    return got


def pass3_evidence(p3: dict, dp_no, codes: list[str]) -> dict:
    """Pass 3 on a row's candidate codes: the one it places in this DP seat, and those it places elsewhere."""
    agree, contra = '', set()
    for c in codes:
        if not c or c not in p3 or not p3[c]['dp']:
            continue
        if dp_no in p3[c]['dp']:
            agree = agree or c
        else:
            contra.add(c)
    return {'agree': agree, 'contradict': contra}


def _strong(x: dict | None) -> bool:
    return bool(x and x['code'] and x['method'] in STRONG and x['score'] >= CLOSE)


def _same_first_word(x: str, y: str) -> bool:
    fx, fy = (re.split(r'[\s(]+', s.strip())[0] for s in (x, y))
    return bool(fx and fy) and similarity(fx, fy) >= CLOSE


def classify(a: dict, b: dict | None, c: dict) -> tuple[str, str, str]:
    """(final code, status, evidence) for one row from its three looks. Never picks between two candidates."""
    codes = [x['code'] for x in (a, b) if x and x['code']]
    if c['agree'] and c['agree'] in codes:
        return c['agree'], 'confirmed', 'pass 3 places it in this DP seat'
    if a['code'] and b and b['code']:
        if a['code'] != b['code'] and a['method'] == 'qualifier' and _same_first_word(a['name'], b['name']):
            return a['code'], 'probable', (f"a {a['code']} {a['name']}: the printed qualifier fits it; b took "
                                           f"{b['code']} {b['name']}, a village of the same name without it")
        if a['code'] != b['code']:
            return '', 'review', f"a {a['code']} {a['name']} != b {b['code']} {b['name']}"
        if a['code'] in c['contradict']:
            return '', 'review', 'a = b, but pass 3 places it in another DP seat'
        if _strong(a):
            return a['code'], 'confirmed', f"a = b ({a['method']} {a['score']})"
        return '', 'review', f"a = b but {a['method']} {a['score']}"
    one, src = (a, 'a') if a['code'] else (b, 'b') if b and b['code'] else (None, '')
    if one is None:
        return '', 'review', 'no match in either pass'
    other = 'pass 1 has no row' if b is None else 'other pass unmatched'
    if one['code'] in c['contradict']:
        return '', 'review', f'{src} only, and pass 3 places it in another DP seat'
    if _strong(one):
        return one['code'], 'probable', f"{src} only ({one['method']} {one['score']}; {other})"
    return '', 'review', f"{src} only, {one['method']} {one['score']}"


def _demote(r: dict, why: str) -> None:
    r['evidence'] = '; '.join(x for x in (r['evidence'], why) if x)
    r['status'] = 'review'


def flag_shared(rows: list[dict]) -> None:
    """A final LGD village in two TP seats is review unless the order splits it (wards, part) or the third look
    accepted the share; two different printed names on one LGD village in one seat are review too."""
    by_code = defaultdict(list)
    for r in rows:
        if r.get('final_code'):
            by_code[r['final_code']].append(r)
    for code, rs in by_code.items():
        seats = {r['seat'] for r in rs}
        if len(seats) > 1 and not all(r['part'] or r.get('shared_ok') for r in rs):
            for r in rs:
                _demote(r, f"shared: LGD {code} also in seat(s) {', '.join(sorted(seats - {r['seat']}))}")
        elif (len(seats) == 1 and len({r.get('village_gu', '') for r in rs}) > 1
              and not any(r['part'] or r.get('shared_ok') for r in rs)):
            # a hamlet the third look logged on its village (shared_ok) is accepted with the village's own row
            for r in rs:
                _demote(r, f'two printed names on LGD {code} in one seat')


def apply_log(rows: list[dict], log: list[dict]) -> None:
    """The third look (review_log.csv) overrides a row: its code and status, with the reading as evidence. A
    decision of several codes ('46;45': one printed entry naming two villages, પુનાજ/કુંજરા) adds a row for each
    further village after the row (id 'row/2', ...)."""
    by = {x['row_id']: x for x in log}
    for i in range(len(rows) - 1, -1, -1):
        x = by.get(rows[i]['id'])
        if x and ';' in x['decision_code'] and x['status'] in ('confirmed', 'probable'):
            codes = [c.strip() for c in x['decision_code'].split(';') if c.strip()]
            extra = [{**rows[i], 'id': f"{rows[i]['id']}/{n}"} for n in range(2, len(codes) + 1)]
            for e, c in zip(extra, codes[1:]):
                by[e['id']] = {**x, 'decision_code': c,
                               'note': f"second village of one printed entry ({x['decision_code']}); {x['note']}"}
            by[rows[i]['id']] = {**x, 'decision_code': codes[0]}
            rows[i + 1:i + 1] = extra
    for r in rows:
        r.setdefault('resolved_by', '')
        r.update(no_polygon=False, geometry_from='', log_note='', listed_note='', owner_probable=False)
        x = by.get(r['id'])
        if not x:
            continue
        r['resolved_by'] = 'third_look'
        look = f"third look p{x['page']}: read {x['reading_gu']}; {x['note']}"
        r['evidence'] = '; '.join(v for v in (r['evidence'], look) if v)
        r['shared_ok'] = x.get('shared_ok', '') == 'yes'
        geo = x.get('geometry', '') or ''
        r['no_polygon'] = geo == 'none'
        # geometry_from=<code>: the row's polygon and its partner's are swapped in the source; draw the partner's
        r['geometry_from'] = geo.split('=', 1)[1].strip() if geo.startswith('geometry_from=') else ''
        r['log_note'] = x['note']
        # the owner ruled the row probable: a seat closing does not raise it (the figure that chose it)
        r['owner_probable'] = x['status'] == 'probable' and 'owner decision' in x['note']
        if x['status'] == LISTED:
            r['final_code'], r['status'] = '', LISTED
            r['listed_note'] = 'named in the order, not in LGD' if x['note'].startswith('not in LGD') else \
                'named in the order, no polygon of its own' + (
                    ' (submerged/depopulated)' if 'submerged/depopulated' in x['note'] else '')
        elif x['status'] in ('confirmed', 'probable') and x['decision_code']:
            r['final_code'], r['status'] = x['decision_code'], x['status']
        else:
            r['final_code'], r['status'] = '', 'review'


def drawn_codes(rows: list[dict], polys: dict) -> list[str]:
    """The codes whose polygons draw a seat: each row's final code (or its swap partner's, geometry_from) with a
    polygon, unless every row carrying it says its polygon is not to be used (review log geometry=none: the
    polygon is wrong, e.g. it lies in another district)."""
    draw = evidence.draw_code
    codes = list(dict.fromkeys(draw(r) for r in rows if r['final_code']))
    keep = {draw(r) for r in rows if r['final_code'] and not r.get('no_polygon')}
    return [c for c in codes if c in polys and c in keep]


def digest(paths: list[Path], extra: str = '') -> str:
    h = hashlib.sha256(f'{VERSION}|{extra}'.encode())
    for p in paths:
        h.update(str(p).encode())
        h.update(p.read_bytes() if p.exists() else b'missing')
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- geometry

def fragments(codes: list[str], polys: dict, islands: set[str], tol: float = TOL, bridge=()) -> dict:
    """How many parts a seat drawn from these villages has. A part made only of islands (villages touching no
    other village) or of a village's own exclave (its main piece is in another part) does not count. Villages in
    `bridge` (land no other seat holds: towns, villages not yet resolved) join parts they touch: only another
    seat's villages split a seat."""
    from shapely.ops import unary_union
    pieces = [(c, p) for c in dict.fromkeys(codes) if c in polys and not polys[c].is_empty
              for p in getattr(polys[c], 'geoms', [polys[c]])]
    if not pieces:
        return {'parts': 0, 'stray': []}
    x0 = min(p.bounds[0] for _, p in pieces)
    y0 = min(p.bounds[1] for _, p in pieces)
    x1 = max(p.bounds[2] for _, p in pieces)
    y1 = max(p.bounds[3] for _, p in pieces)

    def near(g) -> bool:
        b = g.bounds
        return b[0] <= x1 and b[2] >= x0 and b[1] <= y1 and b[3] >= y0

    links = [polys[c].buffer(tol) for c in bridge if c in polys and c not in codes and near(polys[c])]
    u = unary_union([p.buffer(tol) for _, p in pieces] + links)
    comps = [g for g in getattr(u, 'geoms', [u]) if any(g.intersects(p) for _, p in pieces)]
    comps.sort(key=lambda g: -g.area)
    members = [sorted({c for c, p in pieces if comp.intersects(p)}) for comp in comps]

    def exempt(i: int) -> bool:
        return all(c in islands or any(c in members[j] for j in range(len(comps)) if j != i) for c in members[i])

    kept = [members[i] for i in range(len(comps)) if not exempt(i)]
    return {'parts': max(1, len(kept)), 'stray': kept[1:]}


def load_polygons(parquet: Path) -> dict:
    """LGD village code -> shapely geometry, for all of Gujarat."""
    import duckdb
    import shapely
    con = duckdb.connect()
    con.execute('LOAD spatial')
    rows = con.execute(f"SELECT CAST(vil_lgd AS VARCHAR), ST_AsWKB(ST_MakeValid(geometry)) "
                       f"FROM read_parquet('{parquet}') WHERE vil_lgd IS NOT NULL").fetchall()
    out = {}
    for code, wkb in rows:
        g = shapely.from_wkb(bytes(wkb))
        out[code] = shapely.union_all([out[code], g]) if code in out else g
    return out


def load_polygon_districts(parquet: Path) -> dict[str, str]:
    """LGD village code -> the district the polygon file files its polygon under (dtname)."""
    import duckdb
    rows = duckdb.connect().execute(f"SELECT CAST(vil_lgd AS VARCHAR), dtname FROM read_parquet('{parquet}') "
                                    "WHERE vil_lgd IS NOT NULL").fetchall()
    return {c: d or '' for c, d in rows}


def island_codes(polys: dict, tol: float = TOL) -> set[str]:
    """Villages whose polygon touches no other village's (offshore islands)."""
    from shapely.strtree import STRtree
    codes = list(polys)
    tree = STRtree([polys[c] for c in codes])
    out = set()
    for i, c in enumerate(codes):
        near = tree.query(polys[c].buffer(tol), predicate='intersects')
        if all(j == i for j in near):
            out.add(c)
    return out


def centroid_km(polys: dict, code: str, others: list[str]) -> float | None:
    """Distance (km) from a village to the centre of the other villages of its seat."""
    import math
    others = [polys[o] for o in others if o in polys and o != code]
    if code not in polys or not others:
        return None
    from shapely.ops import unary_union
    a, b = polys[code].centroid, unary_union(others).centroid
    k = math.cos(math.radians((a.y + b.y) / 2))
    return round(math.hypot((a.x - b.x) * k, a.y - b.y) * 111.2, 1)


# ---------------------------------------------------------------- locating a village's cell on the page

def locate(records: list[dict], text: str, pages: list[int], before: str = '', after: str = '') -> dict | None:
    """The pass 1 OCR cell (page, table, row span, table box) that reads most like a village name, looking first
    in the given pages; the villages printed just before and after it (when given) settle repeated names."""
    lat = _latin(text)
    if not lat:
        return None
    full = translit(names.clean(text))          # keeps the bracketed qualifier: માનપુરા (જા) is not માનપુરા
    near = [_latin(x) for x in (before, after)]
    best = (0.0, None)
    for rec in records:
        bonus = 0.05 if rec['page'] in pages else 0.0
        for ti, t in enumerate(rec['tables']):
            at = {(c['r0'], c['c0']): c['text'] for c in t['cells']}
            for cell in t['cells']:
                own = similarity(lat, _latin(cell['text'])) if cell['text'].strip() else 0.0
                nb = [similarity(x, _latin(at.get((cell['r0'] + dr, cell['c0']), ''))) if x else 0.0
                      for x, dr in zip(near, (-1, 1))]
                if own < 0.7 and min(nb) < 0.8:       # OCR lost the name itself: both neighbours must agree
                    continue
                s = own + bonus + 0.1 * similarity(full, translit(names.clean(cell['text']))) + 0.2 * sum(nb)
                if s > best[0]:
                    best = (s, {'page': rec['page'], 'table': ti, 'r0': cell['r0'], 'r1': cell['r1'],
                                'rows': t['rows'], 'cols': t['cols'], 'score': round(s, 3)})
    return best[1]


def crop_box(cell: dict, pad_rows: int = 1) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the cell's table row(s), one row above and below, across the whole table."""
    rows, cols = cell['rows'], cell['cols']
    y0 = rows[max(cell['r0'] - pad_rows, 0)]
    y1 = rows[min(cell['r1'] + 1 + pad_rows, len(rows) - 1)]
    return cols[0], y0, cols[-1] - cols[0], max(y1 - y0, 10)


# ---------------------------------------------------------------- the district runner

VILLAGE_FIELDS = ['id', 'dp_no', 'dp_name_gu', 'dp_name_latin', 'taluka_gu', 'taluka_latin', 'taluka_lgd', 'tp_no',
                  'tp_no_main', 'tp_name_gu', 'tp_join', 'village_order_no', 'village_gu', 'village_latin', 'part',
                  'part_inferred', 'ward_range', 'a_code', 'a_name', 'a_score', 'a_method', 'b_code', 'b_name', 'b_score',
                  'b_method', 'b_village_gu', 'b_page', 'c_code', 'c_note', 'final_code', 'final_name', 'status',
                  'evidence', 'resolved_by', 'no_polygon', 'geometry_from', 'listed_note', 'lgd_code_alt',
                  'source_error']
REVIEW_FIELDS = ['id', 'dp_no', 'taluka_latin', 'tp_no', 'tp_name_gu', 'village_gu', 'village_latin', 'b_village_gu',
                 'a_code', 'a_name', 'a_score', 'a_method', 'a_km', 'b_code', 'b_name', 'b_score', 'b_method', 'b_km',
                 'c_note', 'page', 'a_alts', 'pop_note', 'evidence']
SOURCE_ERROR_FIELDS = ['district', 'row_id', 'lgd_code', 'lgd_name', 'problem', 'status', 'swapped_with',
                       'evidence']
UPSTREAM_FIELDS = ['district', 'code_a', 'name_a', 'row_a', 'code_b', 'name_b', 'row_b', 'problem', 'evidence']
LOG_FIELDS = ['district', 'row_id', 'page', 'crop', 'reading_gu', 'decision_code', 'decision_name', 'status',
              'shared_ok', 'note', 'geometry']


def lgd_villages(lgd_list: Path, district: str) -> list[dict]:
    from .run import lgd_villages as read
    return read(lgd_list, district)


def taluka_map(matcher: Matcher, rows: list[dict]) -> dict[str, dict]:
    """Each printed taluka -> the LGD sub-district to look in: by name, checked by where its villages match
    district-wide. A taluka LGD does not have (new talukas) or whose villages LGD files under several gets ''
    (search the whole district, no other_taluka flag)."""
    out = {}
    for t in dict.fromkeys(r['taluka_gu'] for r in rows):
        sd, score = matcher.taluka(t)
        lat = next(r['taluka_latin'] for r in rows if r['taluka_gu'] == t)
        sd2, score2 = max(((similarity(lat, s), s) for s in matcher.by_sd if not s.endswith(' City')),
                          default=(0.0, ''))[::-1]
        if score2 > score:
            sd, score = sd2, score2
        votes = Counter()
        for r in rows:
            if r['taluka_gu'] == t and '?' not in r['village_gu']:
                hit = matcher.match(r['village_gu'], '')
                if hit.score >= CLOSE:
                    votes[hit.subdistrict.replace(' City', '')] += 1
        n = sum(votes.values())
        top, top_n = votes.most_common(1)[0] if votes else ('', 0)
        if score >= 0.8 and (not n or votes[sd] / n >= 0.5):
            pick = sd
        elif n and top_n / n >= 0.8:
            pick = top
        else:
            pick = ''
        out[t] = {'lgd': pick, 'name_match': sd, 'name_score': round(score, 3),
                  'votes': dict(votes.most_common(4))}
    return out


POLLING_NAMES = {'chhotaudepur': 'chota_udepur', 'mahesana': 'mehsana', 'panchamahal': 'panchmahal'}


def polling_dir(data: Path, slug: str) -> Path:
    """polling/<district>/ (pass 3 spells three districts its own way)."""
    p = data / 'polling' / slug
    return p if p.exists() or slug not in POLLING_NAMES else data / 'polling' / POLLING_NAMES[slug]


def load_pass3(folder: Path) -> tuple[dict, dict]:
    """polling/<d>/: LGD code -> {'dp': {DP nos}} from village_seat.csv and stations whose point lies in a village
    (pip_lgd_code), and what was there."""
    p3: dict[str, dict] = {}
    vs = _read_csv(folder / 'village_seat.csv')
    for r in vs:
        if r.get('lgd_code') and _int(r.get('dp_no')) is not None:
            p3.setdefault(r['lgd_code'], {'dp': set()})['dp'].add(_int(r['dp_no']))
    st = _read_csv(folder / 'stations.csv')
    pip = 0
    for r in st:
        if r.get('pip_lgd_code') and _int(r.get('dp_no')) is not None:
            p3.setdefault(r['pip_lgd_code'], {'dp': set()})['dp'].add(_int(r['dp_no']))
            pip += 1
    return p3, {'village_seat_rows': len(vs), 'stations': len(st), 'stations_point_in_village': pip,
                'villages_with_seat': len(p3)}


def printed_tp_populations(p1_dps: list[dict], bb: dict) -> dict[tuple, int]:
    """(taluka, Annexure-2 TP no) -> the TP seat population pass 1 read from the main table, joined on DP seat and
    TP name (pass 2 did not record TP populations)."""
    out = {}
    p1_by_no = {_int(d['dp_no']): d for d in p1_dps}
    for k, j in bb['joins'].items():
        dp = bb['dps'][j['dp_no']]
        cand = p1_by_no.get(j['dp_no'])
        if not cand or seat_sim(cand['dp_name'], dp['name_gu']) < JOIN_OK:
            cand = max(p1_dps, key=lambda d: seat_sim(d['dp_name'], dp['name_gu']), default=None)
            if not cand or seat_sim(cand['dp_name'], dp['name_gu']) < JOIN_OK:
                continue
        tps = dict(x.split(':', 1) for x in cand['tp_populations'].split(';') if ':' in x)
        for no, nm in zip(cand['tp_seats'].split(';'), cand['tp_names'].split(';')):
            if seat_sim(nm, j['main_name']) >= JOIN_OK and _int(tps.get(no)):
                out[k] = _int(tps[no])
                break
    return out


def pop_summary(found: dict, level: str) -> dict:
    """The seat population check of one level, from evidence.population_seats (each village counted once, a
    seat sharing a village with another seat not compared): seats compared, within 0.5%, those off (printed
    figure and percentage difference only: Census totals are not republished), and why the rest were skipped."""
    got = found['population_seats'].get(level, {})
    compared = sum(got.get(k, 0) for k in ('exact', 'close', 'off'))
    prefix = 'DP ' if level == 'dp' else ''
    return {'compared': compared, 'within': got.get('exact', 0) + got.get('close', 0), 'tolerance': evidence.POP_TOL,
            'off': [[f"{prefix}{x['seat']}", x['printed'], x['diff_band']] for x in found['population_off']
                    if x['level'] == level],
            'off_fields': ['seat', 'printed', 'census_diff_band'],
            'skipped': {k: v for k, v in got.items() if k not in ('exact', 'close', 'off')}}


def reconcile_district(slug: str, district: str, ctx: dict) -> dict:
    """One district: backbone, the three looks, statuses, review log, checks. Writes villages.csv, review.csv
    and checks.json; returns the state the draw step needs."""
    data, out = ctx['data'], ctx['out'] / slug
    out.mkdir(parents=True, exist_ok=True)
    bb = backbone(data / 'pass2' / slug, load_join_overrides(OVERRIDES, slug),
                  load_splits(ctx.get('splits'), slug))
    rows = bb['rows']
    lgd = lgd_villages(ctx['lgd_list'], district)
    lgd_by = {v['code']: v for v in lgd}
    matcher = Matcher(lgd, load_aliases(district=district))
    tmap = taluka_map(matcher, rows)
    for r in rows:
        r['taluka_lgd'] = tmap[r['taluka_gu']]['lgd']

    # (a) pass 2's reading through pass 1's matcher
    readable = [i for i, r in enumerate(rows) if '?' not in r['village_gu']]
    # a split the order implies by numbered seats is passed to the matcher as a part (ભાગ), so both seats keep it
    got = assign(matcher, [(rows[i]['taluka_lgd'], rows[i]['village_gu'] + (' (ભાગ)' if rows[i]['part_inferred'] else ''))
                           for i in readable])
    a_of = {i: {'code': g.lgd_code, 'name': g.lgd_name, 'score': g.score, 'method': g.method,
                'alts': '; '.join(f"{h['code']} {h['name']} ({h['subdistrict']}) {sc:.2f}"
                                  for sc, h in g.alternatives[:4]),
                'alt_codes': [h['code'] for sc, h in g.alternatives if sc >= WEAK]}
            for i, g in zip(readable, got)}
    # (b) pass 1's own match for the same village
    p1 = _read_csv(data / 'pass1' / slug / 'tp_villages.csv')
    pairs = align(rows, p1)
    # (c) pass 3
    p3, p3_info = load_pass3(polling_dir(data, slug))
    log = [x for x in ctx['review_log'] if x['district'] == slug]

    def looks(i):
        a = a_of.get(i, dict(NONE))
        b = None
        if pairs[i] is not None:
            q = p1[pairs[i]]
            b = {'code': q['lgd_code'] if q['method'] != 'unmatched' else '', 'name': q['lgd_name'],
                 'score': float(q['score'] or 0), 'method': q['method'], 'village_gu': q['village_gu'],
                 'page': q['page']}
        return a, b

    # is pass 3 trustworthy here? measured on rows both other passes agree on
    trust = {'used': False, 'checked': 0, 'agree': 0}
    if p3:
        for i, r in enumerate(rows):
            a, b = looks(i)
            if _strong(a) and b and b['code'] == a['code'] and a['code'] in p3:
                trust['checked'] += 1
                trust['agree'] += r['dp_no'] in p3[a['code']]['dp']
        trust['used'] = trust['checked'] >= 20 and trust['agree'] >= PASS3_TRUST * trust['checked']
    use3 = p3 if trust['used'] else {}

    for i, r in enumerate(rows):
        a, b = looks(i)
        c = pass3_evidence(use3, r['dp_no'], [a['code'], b['code'] if b else ''])
        code, status, ev = classify(a, b, c)
        if '?' in r['village_gu']:
            code, status, ev = '', 'review', 'pass 2 could not read the name ("?")'
        if r['part_inferred']:
            ev += '; split between seats numbered after the village (inferred, no ward numbers printed)'
        if r.get('override_note'):
            ev += f"; joined by join_overrides.csv: {r['override_note']}"
        if r['dp_no'] == '':
            code, status, ev = '', 'review', f'TP seat not joined to a DP seat; {ev}'
        elif r['tp_join'] == 'number_weak' and status == 'confirmed':
            status, ev = 'probable', f'{ev}; TP seat joined to its DP seat by number, names differ'
        r.update({'a_alts': a.get('alts', ''), 'a_code': a['code'], 'a_name': a['name'], 'a_score': a['score'],
                  'a_method': a['method'],
                  'b_code': b['code'] if b else '', 'b_name': b['name'] if b else '',
                  'b_score': b['score'] if b else '', 'b_method': b['method'] if b else 'no_row',
                  'b_village_gu': b['village_gu'] if b else '', 'b_page': b['page'] if b else '',
                  'c_code': c['agree'],
                  'c_note': '; '.join(f'pass 3: {x} in DP {sorted(p3[x]["dp"])}' for x in sorted(c['contradict'])),
                  'final_code': code, 'status': status, 'evidence': ev, 'alt_codes': a.get('alt_codes', []),
                  'latin': _latin(r['village_gu']) if '?' not in r['village_gu'] else '',
                  'lgd_code_alt': '', 'source_error': '', 'pop_note': ''})
    apply_log(rows, log)
    flag_shared(rows)
    _clear_review(rows)
    found = apply_evidence(slug, district, bb, rows, lgd_by, ctx)
    for r in rows:
        r['final_name'] = lgd_by.get(r['final_code'], {}).get('name', '')

    chk = district_checks(slug, bb, rows, lgd, ctx)
    chk['evidence'] = found
    chk['population_tp'] = {**pop_summary(found, 'tp'), 'printed_from': 'pass 1 OCR of the main table'}
    chk['population_dp'] = {**pop_summary(found, 'dp'), 'printed_from': 'pass 2 (checked against grand total)'}
    chk['taluka_map'] = tmap
    chk['pass3'] = {**p3_info, **trust}
    chk['tp_join'] = dict(Counter(j['how'] for j in bb['joins'].values()))
    return {'bb': bb, 'rows': rows, 'checks': chk, 'lgd': lgd_by}


def _clear_review(rows: list[dict]) -> None:
    for r in rows:
        if r['status'] == 'review':
            r['final_code'] = ''


def census_by_code(lgd: list[dict], ctx: dict) -> dict[str, int]:
    """LGD code -> Census 2011 population (check only: never written out)."""
    pops = census.populations(ctx['census'])
    return {v['code']: pops[v['census2011']] for v in lgd if v['census2011'] in pops}


def printed_populations(slug: str, bb: dict, ctx: dict) -> dict:
    """{'tp': {seat: n}, 'dp': {dp_no: n}}: DP totals from pass 2 (pass 1's OCR where pass 2 has none), TP
    figures from pass 1's OCR of the main table (pass 2 did not record them)."""
    p1 = _read_csv(ctx['data'] / 'pass1' / slug / 'dp_seats.csv')
    tp = {f'{t}:{n}': v for (t, n), v in printed_tp_populations(p1, bb).items()}
    p1_by = {_int(d['dp_no']): d for d in p1}
    dp = {}
    for n, d in bb['dps'].items():
        q = p1_by.get(n)
        dp[n] = d['total'] or (_int(q['population']) if q and seat_sim(q['dp_name'], d['name_gu']) >= JOIN_OK
                               else None)
    return {'tp': tp, 'dp': dp}


def candidates(rows: list[dict], polys: dict, nb, strays: set) -> dict[str, dict]:
    """For each open row: the codes that could be its village, and why: its two matches, the matcher's other
    alike villages, and unassigned villages whose polygon touches its seat."""
    out = {}
    for r in rows:
        if r['final_code']:
            continue
        mates = evidence.mates(rows, r, polys)
        c = {s: 'unassigned, touching the seat' for s in strays if nb.touches(s, mates)}
        for x in r['alt_codes']:
            c[x] = 'alike name'
        for k in ('b_code', 'a_code'):
            if r[k]:
                c[r[k]] = f'pass {k[0]}'
        out[r['id']] = c
    return out


def alike_codes(rows: list[dict], names_of: dict) -> dict[str, set]:
    """For each open row: the district's LGD villages of a like name (its matches, the matcher's alike villages,
    and any village whose name is alike, >= 0.70)."""
    out = {}
    for r in rows:
        if evidence.is_open(r) and r.get('latin'):
            got = {c for c in (r['a_code'], r['b_code'], *r.get('alt_codes', [])) if c}
            got |= {c for c, n in names_of.items() if evidence.name_likeness(r['latin'], n) >= WEAK}
            out[r['id']] = got
    return out


def apply_evidence(slug: str, district: str, bb: dict, rows: list[dict], lgd_by: dict, ctx: dict) -> dict:
    """evidence.py on a district's classified rows: duplicate codes, polygon sanity, population fill and raise.
    Returns what it found, for checks.json (codes and printed figures only)."""
    polys, nb = ctx['polys'], ctx['neighbours']

    def strays() -> set:
        return set(lgd_by) - {r['final_code'] for r in rows if r['final_code']}

    moved = evidence.swap_duplicate_codes(rows, lgd_by, polys, nb, strays())
    errors = evidence.polygon_sanity(rows, polys, ctx['poly_district'], district, nb, set(lgd_by))
    _clear_review(rows)
    pop = census_by_code(list(lgd_by.values()), ctx)
    printed = printed_populations(slug, bb, ctx)
    names_of = {c: v['name'] for c, v in lgd_by.items()}
    filled = evidence.fill_by_population(rows, printed, pop, candidates(rows, polys, nb, strays()), names_of)
    flag_shared(rows)
    _clear_review(rows)
    listed = evidence.list_unpopulated(rows, printed, pop, alike_codes(rows, names_of), nb, polys)
    seats = (evidence.population_seats(rows, printed['tp'], pop, 'tp')
             + evidence.population_seats(rows, printed['dp'], pop, 'dp'))
    raised = evidence.raise_by_population(rows, seats)
    cands = candidates(rows, polys, nb, strays())
    for i, note in evidence.closing_notes(rows, printed, pop, cands, names_of).items():
        next(r for r in rows if r['id'] == i)['pop_note'] = note
    every = {r['id']: {**{x: 'alike name' for x in r['alt_codes']},
                       **{r[k]: f'pass {k[0]}' for k in ('a_code', 'b_code') if r[k]}} for r in rows}
    left = strays()
    swaps = {}
    for s in seats:
        if s['result'] == 'off':
            rs = [r for r in rows if r['id'] in s['rows']]
            near = sorted(c for c in left if any(nb.touches(c, {r['final_code']}) for r in rs))
            got = evidence.closing_swaps(rs, s['printed'], pop, every, near)
            if got:
                swaps[f"{s['level'].upper()} {s['seat']}"] = got
    for e in errors:
        e.update(district=slug, lgd_name=names_of.get(e['lgd_code'], ''))
    return {'duplicate_code_moves': moved, 'source_errors': errors, 'population_filled': filled,
            'listed_no_geometry': listed,
            'population_raised': raised,
            'population_seats': {lv: dict(Counter(s['result'] for s in seats if s['level'] == lv))
                                 for lv in ('tp', 'dp')},
            'population_off': [{'level': s['level'], 'seat': s['seat'], 'printed': s['printed'],
                                'diff_band': evidence.diff_band(s['diff_pct'])} for s in seats if s['result'] == 'off'],
            'closing_swaps': swaps}


def district_checks(slug: str, bb: dict, rows: list[dict], lgd: list[dict], ctx: dict) -> dict:
    annex2 = set(bb['annex'])
    dp_tps = defaultdict(list)
    for k, j in bb['joins'].items():
        dp_tps[j['dp_no']].append(k)
    tp1 = checks.tp_in_one_dp(annex2, dict(dp_tps))
    tp1['main_table_seats_not_in_annex2'] = [f'DP {d}: {t}:{n} {nm}' for d, t, n, nm in bb['left']]
    tp1['ok'] = tp1['ok'] and not bb['left']
    final = [r for r in rows if r['final_code']]
    once_tp = checks.village_once([{'lgd_code': r['final_code'], 'seat': r['seat'],
                                    'part': r['part'] or r.get('shared_ok')} for r in final])
    once_dp = checks.village_once([{'lgd_code': r['final_code'], 'seat': str(r['dp_no']),
                                    'part': r['part'] or r.get('shared_ok')} for r in final])
    assigned = {r['final_code'] for r in final}
    un = checks.unassigned(lgd, assigned)
    cands = defaultdict(list)
    for r in rows:
        if r['status'] == 'review':
            for c in (r['a_code'], r['b_code']):
                if c:
                    cands[c].append(r['id'])
    un['rural_unassigned'] = [{'code': c, 'name': n, 'candidate_in_review_rows': cands.get(c, [])}
                              for c, n in un['rural_unassigned']]
    un['rural_unassigned_not_a_review_candidate'] = sum(1 for x in un['rural_unassigned']
                                                        if not x['candidate_in_review_rows'])
    return {
        'tp_in_one_dp': tp1,
        'dp_count': checks.dp_count(len(bb['dps']), bb['annex1_rows'] or 0, None),
        'village_once_tp': once_tp,
        'village_once_dp': once_dp,
        'unassigned': un,
        'census_source': census.LICENCE_NOTE,
    }


def seat_geometry(res: dict, polys: dict, islands: set) -> list[dict]:
    """GeoJSON features: each DP seat as the union of its rows' final villages, with its counts and marks."""
    from shapely.geometry import mapping
    from shapely.ops import unary_union
    by_dp = defaultdict(list)
    for r in res['rows']:
        if r['dp_no'] != '':
            by_dp[r['dp_no']].append(r)
    drawn_by = defaultdict(set)              # the seats each polygon is drawn in
    for r in res['rows']:
        if r['final_code'] and not r.get('no_polygon'):
            drawn_by[evidence.draw_code(r)].add(r['dp_no'])
    feats = []
    for no, d in sorted(res['bb']['dps'].items()):
        rs = by_dp.get(no, [])
        codes = list(dict.fromkeys(r['final_code'] for r in rs if r['final_code']))
        drawn = drawn_codes(rs, polys)
        st = Counter(r['status'] for r in rs)
        fr = fragments(drawn, polys, islands, bridge=[c for c in res['lgd'] if not drawn_by.get(c, set()) - {no}])
        shares = any(len(drawn_by[c]) > 1 for c in drawn)        # a village drawn whole here and in another seat
        geom = unary_union([polys[c].buffer(TOL).buffer(-TOL) for c in drawn]) if drawn else None
        props = {'dp_no': no, 'dp_name_gu': d['name_gu'], 'dp_name_latin': d['name_latin'],
                 'taluka_gu': d['taluka_gu'], 'taluka_latin': d['taluka_latin'], 'reservation': d['reservation'],
                 'population_2011_printed': d['total'], 'villages_listed': len(rs), 'villages_drawn': len(drawn),
                 'villages_without_polygon': len(codes) - len(drawn),
                 'villages_listed_no_geometry': st[LISTED],
                 'listed_without_geometry': '; '.join(r['village_latin'] for r in rs if r['status'] == LISTED),
                 'confirmed': st['confirmed'],
                 'probable': st['probable'], 'review': st['review'], 'shares_a_village': shares,
                 'parts': fr['parts'], 'stray_villages': ';'.join(','.join(s) for s in fr['stray']),
                 'marked': bool(st['review'] or shares)}
        if geom is not None and not geom.is_empty:
            pt = geom.representative_point()
            props.update(label_x=round(pt.x, 5), label_y=round(pt.y, 5))
            feats.append({'type': 'Feature', 'geometry': mapping(geom), 'properties': props})
        else:
            feats.append({'type': 'Feature', 'geometry': None, 'properties': props})
    return feats


def draw_district(slug: str, district: str, res: dict, feats: list[dict], ctx: dict) -> None:
    from . import draw, ocr
    out = ctx['out'] / slug
    drawn = [f for f in feats if f['geometry']]
    gj = {'type': 'FeatureCollection', 'name': f'{slug}_dp_seats_2026',
          'source': 'State Election Commission, Gujarat: District Panchayat delimitation order 2026'
                    + (' (preliminary)' if slug in PRELIMINARY else ''), 'features': feats}
    (out / 'dp_seats.geojson').write_text(json.dumps(gj, ensure_ascii=False))
    labels = {f['properties']['dp_no']: (f['properties']['label_x'], f['properties']['label_y']) for f in drawn}
    marked = {f['properties']['dp_no'] for f in drawn if f['properties']['marked']}
    title = f'{district}: DP seats 2026, reconciled (red outline: review rows or a shared village)'
    draw.to_png(draw.svg(drawn, title, labels, None, marked=marked), out / 'dp_seats.png')
    pdf = ctx['data'] / 'raw' / f'{slug}-dp-del-2026.pdf'
    if not (out / 'order_map.png').exists():
        draw.order_map(pdf, ocr.page_count(pdf), out / 'order_map.png')
    draw.side_by_side(out / 'dp_seats.png', out / 'order_map.png', out / 'compare.png')


def _is_text(v) -> bool:
    return isinstance(v, str) and bool(re.search(r'[^\W\d_]', v))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    """Atomic CSV write; Census figures in any text are masked (scrub_census)."""
    part = path.with_suffix(path.suffix + '.part')
    with open(part, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows({k: scrub_census(r.get(k, ''), strict=_is_text(r.get(k, ''))) for k in fields} for r in rows)
    part.replace(path)


def review_rows(res: dict, polys: dict) -> list[dict]:
    seat_codes = defaultdict(list)
    for r in res['rows']:
        if r['final_code']:
            seat_codes[r['seat']].append(r['final_code'])
    out = []
    for r in res['rows']:
        if r['status'] != 'review':
            continue
        others = seat_codes[r['seat']]
        out.append({**r, 'a_km': centroid_km(polys, r['a_code'], others) if r['a_code'] else '',
                    'b_km': centroid_km(polys, r['b_code'], others) if r['b_code'] else '',
                    'page': r['b_page']})
    return out


def summary_row(slug: str, res: dict, feats: list[dict]) -> dict:
    c, rows = res['checks'], res['rows']
    st = Counter(r['status'] for r in rows)
    third = [r for r in rows if r['resolved_by'] == 'third_look']
    pt, pd = c['population_tp'], c['population_dp']
    fragmented = [f['properties']['dp_no'] for f in feats if f['properties']['parts'] > 1]
    failed = [k for k, v in c.items() if isinstance(v, dict) and v.get('ok') is False]
    ok_structure = c['dp_count']['ok'] and c['tp_in_one_dp']['ok']
    return {'district': slug, 'order': 'preliminary' if slug in PRELIMINARY else 'final',
            'dp_seats': len(res['bb']['dps']), 'dp_annexure1': res['bb']['annex1_rows'],
            'tp_seats': len(res['bb']['annex']), 'tp_joined': len(res['bb']['joins']),
            'tp_join_by_name': c['tp_join'].get('name', 0), 'villages': len(rows),
            'confirmed': st['confirmed'], 'probable': st['probable'], 'review': st['review'],
            'listed_no_geometry': st[LISTED], 'third_look_rows': len(third),
            'third_look_resolved': sum(r['status'] != 'review' for r in third),
            'shared_unsplit_dp': len(c['village_once_dp']['shared_unsplit']),
            'rural_unassigned': len(c['unassigned']['rural_unassigned']),
            'rural_unassigned_not_candidate': c['unassigned']['rural_unassigned_not_a_review_candidate'],
            'tp_pop_compared': pt.get('compared', ''), 'tp_pop_within_2pct': pt.get('within', ''),
            'dp_pop_compared': pd.get('compared', ''), 'dp_pop_within_2pct': pd.get('within', ''),
            'seats_drawn': sum(1 for f in feats if f['geometry']), 'fragmented_seats': len(fragmented),
            'fragmented': ' '.join(map(str, fragmented)),
            'seats_marked': sum(1 for f in feats if f['properties']['marked']),
            'pass3': ('used' if c['pass3']['used'] else 'not trusted' if c['pass3']['checked'] else
                      'none') if c['pass3']['villages_with_seat'] else 'none',
            'checks_failed': ' '.join(failed),
            'ready': ok_structure and not failed and st['review'] == 0 and not fragmented}


SUMMARY_FIELDS = ['district', 'order', 'dp_seats', 'dp_annexure1', 'tp_seats', 'tp_joined', 'tp_join_by_name',
                  'villages', 'confirmed', 'probable', 'review', 'listed_no_geometry', 'third_look_rows',
                  'third_look_resolved',
                  'shared_unsplit_dp', 'rural_unassigned', 'rural_unassigned_not_candidate', 'tp_pop_compared',
                  'tp_pop_within_2pct', 'dp_pop_compared', 'dp_pop_within_2pct', 'seats_drawn', 'fragmented_seats',
                  'fragmented', 'seats_marked', 'pass3', 'checks_failed', 'ready']


def inputs_of(slug: str, ctx: dict) -> list[Path]:
    d = ctx['data']
    return [d / 'pass2' / slug / f for f in ('raw_dp.txt', 'dp_seats.csv', 'tp_villages.csv')] + \
        [d / 'pass1' / slug / f for f in ('tp_villages.csv', 'dp_seats.csv')] + \
        [polling_dir(d, slug) / f for f in ('village_seat.csv', 'stations.csv')] + \
        [Path(__file__), OVERRIDES] + \
        [Path(__file__).with_name(f) for f in ('match.py', 'draw.py', 'evidence.py', 'names.py', 'checks.py')] + \
        ([ctx['splits']] if ctx.get('splits') else [])


def run(districts: dict[str, str], ctx: dict, max_minutes: float = 60) -> None:
    """Every district whose inputs (or review-log lines) changed since its last run; the rest are skipped."""
    t0 = time.monotonic()
    out = ctx['out']
    out.mkdir(parents=True, exist_ok=True)
    prog_path = out / 'progress.json'
    prog = json.loads(prog_path.read_text()) if prog_path.exists() else {}
    ctx['review_log'] = _read_csv(out / 'review_log.csv')
    polys = islands = None
    for slug, district in districts.items():
        if time.monotonic() - t0 > max_minutes * 60:
            ctx['log'](f'time limit: stopping before {slug}; the next run continues')
            break
        lines = json.dumps([x for x in ctx['review_log'] if x['district'] == slug], ensure_ascii=False)
        key = digest(inputs_of(slug, ctx), lines)
        if prog.get(slug, {}).get('digest') == key and (out / slug / 'villages.csv').exists():
            ctx['log'](f'{slug}: unchanged, skipped')
            continue
        if polys is None:
            ctx['log']('loading village polygons')
            polys = load_polygons(ctx['polygons'])
            islands = island_codes(polys)
            ctx.update(polys=polys, neighbours=evidence.Neighbours(polys),
                       poly_district=load_polygon_districts(ctx['polygons']))
            ctx['log'](f'{len(polys)} village polygons, {len(islands)} islands')
        t = time.monotonic()
        res = reconcile_district(slug, district, ctx)
        feats = seat_geometry(res, polys, islands)
        res['checks']['contiguity'] = {
            'ok': all(f['properties']['parts'] <= 1 for f in feats),
            'fragmented': {f['properties']['dp_no']: f['properties']['stray_villages'] for f in feats
                           if f['properties']['parts'] > 1},
            'note': 'parts of the seat drawn from confirmed + probable villages; islands and village exclaves '
                    'excluded; a stray part usually means a wrong match'}
        write_csv(out / slug / 'villages.csv', res['rows'], VILLAGE_FIELDS)
        write_csv(out / slug / 'review.csv', review_rows(res, polys), REVIEW_FIELDS)
        write_csv(out / slug / 'source_errors.csv', res['checks']['evidence']['source_errors'], SOURCE_ERROR_FIELDS)
        summary = summary_row(slug, res, feats)
        (out / slug / 'checks.json').write_text(scrub_json({'summary': summary, **res['checks']}))
        draw_district(slug, district, res, feats, ctx)
        prog[slug] = {'digest': key, 'summary': summary, 'seconds': round(time.monotonic() - t, 1),
                      'updated': time.strftime('%Y-%m-%dT%H:%M:%S')}
        prog_path.write_text(json.dumps(prog, ensure_ascii=False, indent=1))
        ctx['log'](f"{slug}: {summary['confirmed']} confirmed, {summary['probable']} probable, "
                   f"{summary['review']} review; fragmented {summary['fragmented_seats']}; "
                   f"failed: {summary['checks_failed'] or 'none'} ({prog[slug]['seconds']}s)")
    rows = [prog[s]['summary'] for s in sorted(prog)]
    write_csv(out / 'summary.csv', rows, SUMMARY_FIELDS)
    errors = [e for s in sorted(prog) for e in _read_csv(out / s / 'source_errors.csv')]
    write_csv(out / 'source_errors.csv', errors, SOURCE_ERROR_FIELDS)
    write_csv(out / 'upstream_swaps.csv', evidence.upstream_swaps(errors), UPSTREAM_FIELDS)
    (out / 'README.md').write_text(scrub_census(readme(rows)), encoding='utf-8')
    ctx['log'](f'summary.csv: {len(rows)} districts')


def hint_pages(rows: list[dict], i: int, fallback: list[int]) -> list[int]:
    """The pages to look on first for row i's cell: its own pass 1 page, else its TP seat's, else the nearest
    rows' (the order prints a seat's villages together), else every Annexure-2 page."""
    if rows[i]['b_page']:
        return [int(rows[i]['b_page'])]
    key = (rows[i]['taluka_gu'], rows[i]['tp_no'])
    seat = sorted({int(r['b_page']) for r in rows if (r['taluka_gu'], r['tp_no']) == key and r['b_page']})
    if seat:
        return seat
    for d in range(1, 6):
        near = sorted({int(rows[j]['b_page']) for j in (i - d, i + d) if 0 <= j < len(rows) and rows[j]['b_page']})
        if near:
            return near
    return fallback


def sheet_tag(ids: list[str] | None) -> str:
    """The file name stem of one review-sheet call: 'sheet' for the review rows, 'rows-<digest>' for named rows,
    so crops of different rows never overwrite each other."""
    if not ids:
        return 'sheet'
    return 'rows-' + hashlib.sha256(','.join(sorted(ids)).encode()).hexdigest()[:8]


def clear_sheet(folder: Path, tag: str) -> None:
    """Remove an earlier call's images of the same tag (and only those)."""
    for f in list(folder.glob(f'{tag}_*.png')) + list(folder.glob(f'{tag}-crop*.png')):
        f.unlink()


def review_sheet(slug: str, ctx: dict, limit: int = 40, per_image: int = 8, ids: list[str] | None = None) -> list[Path]:
    """Crops of review rows not yet in the review log (or of the rows named in ids, logged or not), stacked a
    few to an image with their row ids, plus a text sheet (sheet.txt) of the candidates, for the third look.
    Returns the images."""
    out = ctx['out'] / slug / 'crops'
    out.mkdir(parents=True, exist_ok=True)
    done = {x['row_id'] for x in _read_csv(ctx['out'] / 'review_log.csv') if x['district'] == slug}
    review = {r['id']: r for r in _read_csv(ctx['out'] / slug / 'review.csv')}
    cache = ctx['data'] / 'pass1' / slug / 'cache'
    records = [json.loads(p.read_text()) for p in sorted(cache.glob('page-*.json'))]
    p1pages = sorted({int(r['page']) for r in _read_csv(ctx['data'] / 'pass1' / slug / 'tp_villages.csv')
                      if r['page']})
    allrows = _read_csv(ctx['out'] / slug / 'villages.csv')
    pos = {r['id']: i for i, r in enumerate(allrows)}
    if ids:
        todo = [{**r, **review.get(r['id'], {})} for r in allrows if r['id'] in ids]
    else:
        todo = [{**allrows[pos[i]], **r} for i, r in review.items() if i not in done][:limit]

    def neighbour(r: dict, step: int) -> str:
        i = pos[r['id']] + step
        return allrows[i]['village_gu'] if 0 <= i < len(allrows) else ''

    tag = sheet_tag(ids)
    clear_sheet(out, tag)
    lines, crops = [], []
    for n, r in enumerate(todo):
        hint = hint_pages(allrows, pos[r['id']], p1pages)
        cell = locate([x for x in records if x['page'] in p1pages] or records, r['village_gu'], hint,
                      neighbour(r, -1), neighbour(r, 1))
        if not cell:
            lines.append(f"[{n}] {r['id']}: cell not found")
            continue
        x, y, w, h = crop_box(cell)
        png = out / f"{tag}-crop{n:03d}.png"
        subprocess.run(['magick', str(cache / f"page-{cell['page']:03d}.png"), '-crop', f'{w}x{h}+{x}+{y}',
                        '+repage', '-resize', '1200x>', '-gravity', 'northwest', '-splice', '0x28', '-font', FONT,
                        '-pointsize', '22', '-annotate', '+6+2', f"[{n}] {r['id']} p{cell['page']}", str(png)],
                       check=True, timeout=60)
        crops.append(png)
        lines.append(f"[{n}] {r['id']} DP {r['dp_no']} TP {r['tp_no']} {r['tp_name_gu']} p{cell['page']} | "
                     f"pass2 {r['village_gu']} ({r['village_latin']}) | pass1 {r['b_village_gu']} | "
                     f"a {r['a_code']} {r['a_name']} {r['a_score']} {r['a_method']} {r.get('a_km', '')}km | "
                     f"b {r['b_code']} {r['b_name']} {r['b_score']} {r['b_method']} {r.get('b_km', '')}km | "
                     f"final {r['final_code']} {r['final_name']} {r['status']} | {r['c_note']} | "
                     f"population: {r.get('pop_note', '')} | {r['evidence']} | alts: {r.get('a_alts', '')}")
    images = []
    for i in range(0, len(crops), per_image):
        img = out / f'{tag}_{i // per_image:02d}.png'
        subprocess.run(['magick', *map(str, crops[i:i + per_image]), '-append', str(img)], check=True, timeout=60)
        images.append(img)
    (out / f'{tag}.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return images


README = """# Gujarat District Panchayat seats 2026: reconciled village -> seat table

Written by `scripts/gujarat_dp/reconcile.py` on every run
(`GUJARAT_DP_DATA=<data dir> python3 -u scripts/bake_gujarat_dp.py reconcile [districts]`). Local working files:
nothing here is uploaded or published.

## Sources and licence

- Seats: State Election Commission, Gujarat (sec.gujarat.gov.in), District Panchayat delimitation orders 2026, one
  per district: CC-BY-4.0, credit "State Election Commission, Gujarat". Vadodara and Gandhinagar are the
  **preliminary** orders (the only versions on the SEC site).
- Village codes and geometry: LGD / NIC village boundaries via ramSeraph (CC0).
- Census 2011 PCA (ORGI) village populations: used **only** to check printed seat populations; no Census figure
  is written to any output (checks.json keeps the printed figure and the percentage difference; notes copied
  from the review log have Census figures masked as `#`).

## Method

1. Backbone = pass 2 (page images read by agents): DP seat -> TP seats (main table) -> villages as printed
   (Annexure-2). Main-table TP seats are joined to Annexure-2 by **name**, the same number breaking ties (some
   orders number Annexure-2 their own way). Where a taluka's two tables number alike (80% of joins), a leftover
   pair with the same number and a related name is joined as `number_weak` (rows capped at probable). Where the
   two tables group villages differently, `gujarat_dp/join_overrides.csv` joins Annexure-2 seats (or one printed
   village) to the main table's seat, with its reason (`tp_join=override`).
2. Each village row gets an LGD code three ways: (a) pass 2's Gujarati through pass 1's matcher; (b) pass 1's
   own OCR match for the same row, aligned by taluka, village and TP seat name; (c) pass 3, the polling-station
   lists (`polling/<district>/`), used for a district only when it agrees with 80% of the rows (a) and (b) agree
   on. Re-running `reconcile` after pass 3 grows plugs it in.
3. Status: **confirmed** = (a) = (b) with a strong match (exact/close/alias, score >= 0.85) or (c) places the
   village in this DP seat; **probable** = one strong match, nothing against it; **review** = any disagreement,
   weak score, other_taluka, a village in two seats the order does not split, a TP seat in no DP seat, an
   unreadable cell. A review row has **no final code**: it is never guessed.
   *Inferred*: a village listed under seats numbered after it (X-1, X-2) without ward numbers is treated as split
   between them (`part_inferred`).
   *Matching*: a printed bracketed abbreviation picks the LGD village whose qualifier it starts (કોટડા (દિ) =
   Kotda Deodar; method `qualifier`); ઘ/ધ and ય/ચ are tried both ways.
4. Evidence (`gujarat_dp/evidence.py`, after the third look's decisions, which it never overrides):
   a code with no polygon and no Census code (LGD's newer duplicate of a place) moves to the one same-taluka
   unassigned village with a polygon touching the seat and a like name (`lgd_code_alt` keeps the first code);
   a polygon more than 25 km from the rest of its seat, or filed under another district and touching none of
   this one, is not drawn and is listed in `source_errors.csv` (on a row not confirmed, a far polygon sends the
   row to review instead); the one open row of a seat takes the only candidate that closes the printed TP (or
   DP) population exactly, when its name is alike (`resolved_by=population`; probable and "inferred" below 0.85
   likeness); seats whose printed total equals the Census sum (or within 0.5%) raise their probable whole-village
   rows to confirmed. `review.csv`'s `pop_note` lists the candidates that would close a seat.
   A printed entry with no LGD village of its own whose TP (or DP) seat closes exactly without it carries no
   population: it becomes `listed_no_geometry` (kept in the seat's list as "named in the order, no polygon of its
   own", `listed_note`; adds no geometry; not a review row), unless an unassigned like-named village with no
   Census population could be it, or a like-named village of another DP seat touches the seat (then review).
   The review log can list a row the same way (status `listed_no_geometry`, e.g. submerged/depopulated villages).
5. Third look (`review_log.csv`): review rows' cells are cropped from the page (`bake_gujarat_dp.py review-sheet
   <district>`), read, and the decision logged with its page; applied on the next run (`resolved_by`). Decisions
   resting on a spelling variant, an LGD qualifier or distance say "inferred" and are `probable`. Notes say when
   the crop was not viewed. A hamlet (no LGD polygon of its own) is logged with the village it belongs to and
   `shared_ok=yes`: it adds no geometry. `geometry=none` keeps a row's code but not its polygon (the polygon is
   wrong, e.g. it lies in another district); the seat is drawn without it (`no_polygon`).
   `geometry=geometry_from=<code>` draws the row with its partner's polygon: two LGD polygons swapped in the source
   (codes right by name and Census, each polygon in the other's seat); listed in `source_errors.csv` as
   `corrected`, and once per pair in `upstream_swaps.csv` for reporting to the source. A decision of two codes
   (`A;B`) is one printed entry naming two villages: the row takes A and a sibling row (`<id>/2`) B. The log is
   append-only: a later line for the same row supersedes an earlier one.
6. Checks (`<district>/checks.json`): TP seat in exactly one DP seat; DP count = Annexure-1; no LGD village in
   two seats unless split; rural LGD villages in no seat (listed, flagged when a review row's candidate); Census
   2011 population per TP seat (printed figure from pass 1's OCR) and per DP seat (pass 2 totals, which match the
   printed grand totals); contiguity.
7. Contiguity: a seat drawn from its confirmed + probable villages; islands, a village's own exclave, and land no
   other seat holds (towns, unresolved villages) do not split it. A fragmented seat is a signal, not proof: some
   seats are drawn in pieces by the order itself.
8. `<district>/dp_seats.geojson` and `dp_seats.png` beside the order's map (`compare.png`); red dashed outline =
   seat with a review row or a shared village.

## Counts

{n} districts, {dp} DP seats, {tp} Annexure-2 TP seats ({tpj} joined to a DP seat).
{v} printed village rows: {c} confirmed, {p} probable, {r} review, {ls} listed without geometry.
Third look: {tl} rows logged, {tlr} resolved. Fragmented seats: {fr}.

Districts, fewest review rows first ("ready" needs no review row, no fragmented seat and no failed check):

| district | order | villages | confirmed | probable | review | fragmented | failed checks |
|---|---|---|---|---|---|---|---|
{table}
"""


def readme(rows: list[dict]) -> str:
    keys = ('dp_seats', 'tp_seats', 'tp_joined', 'villages', 'confirmed', 'probable', 'review', 'listed_no_geometry',
            'third_look_rows', 'third_look_resolved', 'fragmented_seats')
    t = {k: sum(int(r.get(k) or 0) for r in rows) for k in keys}
    order = sorted(rows, key=lambda r: (int(r['review']) / max(int(r['villages']), 1), int(r['fragmented_seats'])))
    table = '\n'.join(f"| {r['district']} | {r['order']} | {r['villages']} | {r['confirmed']} | {r['probable']} | "
                      f"{r['review']} | {r['fragmented_seats']} | {r['checks_failed']} |" for r in order)
    return README.format(n=len(rows), dp=t['dp_seats'], tp=t['tp_seats'], tpj=t['tp_joined'], v=t['villages'],
                         c=t['confirmed'], p=t['probable'], r=t['review'], ls=t['listed_no_geometry'],
                         tl=t['third_look_rows'],
                         tlr=t['third_look_resolved'], fr=t['fragmented_seats'], table=table)
