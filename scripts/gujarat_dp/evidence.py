"""Evidence beyond the two readings of a district's DP order, run by reconcile.py after the passes are classified:

1. Population. The order prints each TP and DP seat's 2011 population. A seat whose villages are all resolved
   and its own (no village shared with another seat) is compared with the Census 2011 sum of those villages:
   equal (or within 0.5%) raises its probable whole-village rows to confirmed. A seat with one open row takes the
   only candidate (the row's matches, or an unassigned village touching the seat) that closes the printed total
   exactly, when that candidate's name is alike. A seat that does not close lists the single substitutions or
   additions that would close it. Census figures are used only here and are never written to an output.
2. Duplicate LGD codes. LGD often holds a place twice: a new code (909xxx/93xxxx) without polygon or Census code,
   and an older one with both. A row on such a code moves to the one same-taluka unassigned village with a
   polygon touching its seat and a like name; both codes are kept (lgd_code_alt).
3. Polygon sanity. A polygon more than 25 km from the rest of its seat, or lying in another district and
   touching none of the order's district, is not drawn (geometry none) and is listed as a likely source error.
   Two LGD polygons swapped in the source (each code right by name and Census, each polygon in the other's seat)
   are drawn the other way round (review log geometry_from=<code>) and listed as corrected.
4. Listed without geometry. A printed entry with no LGD village of its own (a hamlet, a named part) whose seat
   closes exactly without it carries no population: it stays in the seat's list, adds no geometry and is not
   left for review, when no unassigned like-named village could be it and no like-named village of another DP
   seat touches the seat.

Pure functions (tested in scripts/test_gujarat_dp_evidence.py): rows are reconcile.py's village rows."""
from __future__ import annotations

import math
from collections import defaultdict

from .match import CLOSE, PAREN, WEAK
from .names import similarity

POP_TOL = 0.005
DIFF_BANDS = [(0.5, 'under 0.5%'), (2, '0.5-2%'), (5, '2-5%'), (10, '5-10%'), (25, '10-25%'), (50, '25-50%')]


def diff_band(pct: float) -> str:
    """A percentage difference of a Census sum against a printed figure, as a band: the figure itself, beside the
    printed one, would give the Census figure away (the Census licence is unstated: check only)."""
    if pct == 0:
        return 'equal'
    band = next((b for lim, b in DIFF_BANDS if abs(pct) < lim), 'over 50%')
    return f"Census sum {'above' if pct > 0 else 'below'} printed by {band}"


TOUCH = 0.0005            # degrees (about 50 m): polygons this close touch
FAR_KM = 25.0
LISTED = 'listed_no_geometry'      # a row named in the order with no polygon (and no population) of its own
# markers of a hamlet or a settlement in the orders' names: (Gujarati, how the note names it)
HAMLET_MARKS = [('વાંઢ', 'vandh'), ('નેસ', 'nes'), ('નેશ', 'nes'), ('ટીમ્બો', 'timbo'), ('ટીંબો', 'timbo'),
                ('ફળીયા', 'faliya'), ('ફળિયા', 'faliya'), ('ફ.', 'faliya'), ('નગર', '-nagar settlement'),
                ('કેમ્પ', 'camp'), ('ડુબાણ', 'submerged'), ('પુરા', 'pura')]
# polygon file district names (dtname) that stand for an order's district: a parent district or another spelling
DISTRICT_NAMES = {'Vav-Tharad': {'Banas Kantha'}, 'Dahod': {'Dohad'}, 'Dangs': {'Dang'},
                  'Ahmedabad': {'Ahmadabad'}}


def draw_code(r: dict) -> str:
    """The code whose polygon draws a row: its own, or its swap partner's (review log geometry_from)."""
    return r.get('geometry_from') or r['final_code']


def is_open(r: dict) -> bool:
    """A row still without a village: not resolved, and not listed without geometry."""
    return not r['final_code'] and r['status'] != LISTED


def hamlet_kind(village_gu: str) -> str:
    """How the printed name marks a hamlet or settlement ('vandh', 'nes', ...), or ''."""
    return next((kind for mark, kind in HAMLET_MARKS if mark in village_gu), '')


def closes(printed: int | None, total: int) -> str:
    """'exact', 'close' (within 0.5%) or '' (off, or nothing printed)."""
    if not printed:
        return ''
    if total == printed:
        return 'exact'
    return 'close' if abs(total - printed) <= POP_TOL * printed else ''


def _seat_key(r: dict, level: str):
    return r['seat'] if level == 'tp' else r['dp_no']


def _owners(rows: list[dict], level: str) -> dict[str, set]:
    out = defaultdict(set)
    for r in rows:
        if r['final_code'] and _seat_key(r, level) != '':
            out[r['final_code']].add(_seat_key(r, level))
    return out


def _total(rs: list[dict], pop: dict, owners: dict, seat) -> tuple[int | None, str]:
    """The Census sum of a seat's villages (each once), or why it cannot be compared. Rows listed without
    geometry carry no population."""
    rs = [r for r in rs if r['status'] != LISTED]
    if any(not r['final_code'] for r in rs):
        return None, 'unresolved'
    codes = {r['final_code'] for r in rs}
    if any(owners[c] - {seat} for c in codes):
        return None, 'shared'
    if any(c not in pop for c in codes):
        return None, 'no_census'
    return sum(pop[c] for c in codes), ''


def _by_seat(rows: list[dict], level: str) -> dict:
    out = defaultdict(list)
    for r in rows:
        if _seat_key(r, level) != '':
            out[_seat_key(r, level)].append(r)
    return out


def population_seats(rows: list[dict], printed: dict, pop: dict, level: str) -> list[dict]:
    """Every seat of a level ('tp': row['seat'], 'dp': row['dp_no']) against its printed population. The result
    keeps the printed figure and the percentage difference only."""
    owners = _owners(rows, level)
    out = []
    for seat, rs in _by_seat(rows, level).items():
        total, why = _total(rs, pop, owners, seat)
        p = printed.get(seat)
        res = {'level': level, 'seat': seat, 'printed': p, 'rows': [r['id'] for r in rs]}
        if why:
            res['result'] = why
        elif not p:
            res['result'] = 'no_print'
        else:
            res['result'] = closes(p, total) or 'off'
            res['diff_pct'] = round((total - p) * 100 / p, 2)
        out.append(res)
    return out


def raise_by_population(rows: list[dict], seats: list[dict]) -> int:
    """Probable whole-village rows of seats whose printed total closes become confirmed (a hamlet logged on its
    village, shared_ok, or a row the owner ruled probable, stays as it is). Returns how many were raised."""
    by_id = {r['id']: r for r in rows}
    n = 0
    for s in seats:
        if s['result'] not in ('exact', 'close'):
            continue
        how = 'exactly' if s['result'] == 'exact' else f'within {POP_TOL * 100:g}%'
        for i in s['rows']:
            r = by_id[i]
            # a row the population itself chose (fill_by_population) is not raised by the same figure
            if (r['status'] == 'probable' and not r['part'] and not r.get('shared_ok')
                    and r['resolved_by'] != 'population' and not r.get('owner_probable')):
                r['status'] = 'confirmed'
                r['evidence'] = '; '.join(x for x in (r['evidence'], f"population: {s['level'].upper()} seat "
                                                      f"{s['seat']} printed total equals the Census 2011 sum of its "
                                                      f"villages {how}") if x)
                n += 1
    return n


def _closing(rs: list[dict], target: dict, printed: int, pop: dict, cands, owners: dict, seat) -> list[tuple]:
    """Candidates for the one open row of a seat that close its printed total: [(code, 'exact'|'close')]."""
    others = [r for r in rs if r is not target]
    total, why = _total(others, pop, owners, seat)
    if why:
        return []
    have = {r['final_code'] for r in others}
    return [(c, closes(printed, total + pop[c])) for c in cands
            if c in pop and c not in have and not owners.get(c) and closes(printed, total + pop[c])]


def name_likeness(latin: str, name: str) -> float:
    """How alike a printed name and an LGD name are, the LGD name also without its bracketed qualifier."""
    if not latin or not name:
        return 0.0
    return max(similarity(latin, name), similarity(latin, PAREN.sub('', name).strip() or name))


def census_code(v: dict) -> str:
    """An LGD village's Census 2011 code ('' when LGD has none: new villages carry '' or '0')."""
    c = (v or {}).get('census2011', '')
    return '' if c in ('', '0') else c


def fill_by_population(rows: list[dict], printed: dict, pop: dict, cands: dict, lgd_names: dict) -> list[str]:
    """The one open row of a TP seat (or, without a printed TP figure, of a DP seat) takes the only candidate
    that closes the printed total exactly, when its name is alike (>= 0.70, or it is one of the row's own
    matches). Rows the third look decided are left alone. Returns the ids filled."""
    filled = []
    changed = True
    while changed:
        changed = False
        for level in ('tp', 'dp'):
            owners = _owners(rows, level)
            for seat, rs in _by_seat(rows, level).items():
                open_ = [r for r in rs if is_open(r)]
                if len(open_) != 1 or not printed[level].get(seat):
                    continue
                r = open_[0]
                if r['resolved_by'] == 'third_look' or r['id'] in filled or r['part']:
                    continue
                got = _closing(rs, r, printed[level][seat], pop, cands.get(r['id'], {}), owners, seat)
                if len(got) != 1 or got[0][1] != 'exact':
                    continue
                code = got[0][0]
                own = code in (r['a_code'], r['b_code'])
                like = name_likeness(r['latin'], lgd_names.get(code, ''))
                if not own and like < WEAK:
                    continue
                strong = like >= CLOSE and not r.get('c_note')     # pass 3 placing it elsewhere: probable
                r['final_code'], r['status'] = code, 'confirmed' if strong else 'probable'
                why = cands[r['id']][code]
                r['evidence'] = '; '.join(x for x in (r['evidence'], (
                    f"population: {level.upper()} seat {seat} closes exactly with {code} {lgd_names.get(code, '')} "
                    f"({why}, name likeness {like:.2f}) and with no other candidate"
                    + ('; pass 3 places it in another seat' if r.get('c_note') else '')
                    + ('' if strong else '; inferred'))) if x)
                r['resolved_by'] = 'population'
                filled.append(r['id'])
                changed = True
                owners = _owners(rows, level)
    return filled


def closing_notes(rows: list[dict], printed: dict, pop: dict, cands: dict, lgd_names: dict) -> dict[str, str]:
    """For the third look: the one open row of a seat -> the candidates that would close the seat's printed total
    (exact or within 0.5%), named, whatever their name likeness."""
    out = defaultdict(list)
    for level in ('tp', 'dp'):
        owners = _owners(rows, level)
        for seat, rs in _by_seat(rows, level).items():
            open_ = [r for r in rs if is_open(r)]
            p = printed[level].get(seat)
            if len(open_) != 1 or not p:
                continue
            r = open_[0]
            got = _closing(rs, r, p, pop, cands.get(r['id'], {}), owners, seat)
            out[r['id']].append(f'{level.upper()} {seat}: ' + (', '.join(
                f"{c} {lgd_names.get(c, '')} ({how}; {cands[r['id']][c]})" for c, how in got)
                or 'no candidate closes it'))
    return {k: '; '.join(v) for k, v in out.items()}


def closing_swaps(rs: list[dict], printed: int, pop: dict, cands: dict, strays) -> list[str]:
    """For a resolved seat that does not close: the single substitutions ('row: old -> new') and additions of an
    unassigned village ('add code') that would close it."""
    rs = [r for r in rs if r['status'] != LISTED]
    codes = {r['final_code'] for r in rs if r['final_code']}
    if any(not r['final_code'] for r in rs) or any(c not in pop for c in codes):
        return []
    total = sum(pop[c] for c in codes)
    out = []
    for r in rs:
        old = r['final_code']
        for c in cands.get(r['id'], {}):
            if c in pop and c not in codes and closes(printed, total - pop[old] + pop[c]):
                out.append(f"{r['id']}: {old} -> {c}")
    out += [f'add {s}' for s in strays if s in pop and s not in codes and closes(printed, total + pop[s])]
    return out


class Neighbours:
    """Which village polygons touch which (within about 50 m)."""

    def __init__(self, polys: dict):
        from shapely.strtree import STRtree
        self.polys = polys
        self.codes = list(polys)
        self.tree = STRtree([polys[c] for c in self.codes])
        self.cache: dict[str, set] = {}

    def of(self, code: str) -> set:
        if code not in self.cache:
            if code not in self.polys:
                self.cache[code] = set()
            else:
                hits = self.tree.query(self.polys[code].buffer(TOUCH), predicate='intersects')
                self.cache[code] = {self.codes[j] for j in hits} - {code}
        return self.cache[code]

    def touches(self, code: str, others) -> bool:
        return bool(self.of(code) & set(others))


def seat_mates(rows: list[dict], r: dict, polys: dict) -> list[set]:
    """The drawn villages of a row's TP seat and of its DP seat, other than its own (empty sets left out)."""
    out = [{draw_code(x) for x in rows if x is not r and x[key] == r[key] and x['final_code']
            and draw_code(x) in polys and draw_code(x) != draw_code(r) and not x.get('no_polygon')}
           for key in ('seat', 'dp_no')]
    return [m for m in out if m]


def mates(rows: list[dict], r: dict, polys: dict) -> set:
    """The drawn villages of a row's TP seat other than its own, or of its DP seat when the TP seat has none."""
    return next(iter(seat_mates(rows, r, polys)), set())


def swap_duplicate_codes(rows: list[dict], lgd: dict, polys: dict, nb: Neighbours, strays) -> list[str]:
    """A row whose code has no polygon and no Census code (or the Census code of the village it moves to)
    moves to the one unassigned village of the same sub-district with a Census code, a polygon touching its seat
    and a like name (>= 0.70); the first code is kept as lgd_code_alt. Rows the third look decided are left
    alone. Returns the ids moved."""
    moved = []
    taken = set()
    for r in rows:
        c = r['final_code']
        if not c or c in polys or r['resolved_by'] == 'third_look':
            continue
        own = census_code(lgd.get(c))
        sd = lgd[c]['subdistrict'].replace(' City', '')
        near = mates(rows, r, polys)
        fits = [s for s in strays if s not in taken and s in polys and census_code(lgd.get(s))
                and own in ('', census_code(lgd.get(s)))
                and lgd[s]['subdistrict'].replace(' City', '') == sd and nb.touches(s, near)
                and max(name_likeness(r['latin'], lgd[s]['name']), name_likeness(lgd[c]['name'], lgd[s]['name']))
                >= WEAK]
        if len(fits) != 1:
            continue
        s = fits[0]
        same = [x for x in rows if x['final_code'] == c]          # every row of that code (ward rows) moves
        for x in same:
            x['lgd_code_alt'], x['final_code'] = c, s
            x['status'] = 'probable' if x['status'] == 'confirmed' else x['status']
            x['evidence'] = '; '.join(v for v in (x['evidence'], (
                f"duplicate LGD code: {c} {lgd[c]['name']} has no polygon and no Census code; {s} {lgd[s]['name']} "
                f"(same sub-district, polygon touching the seat, like name) is the same place")) if v)
            moved.append(x['id'])
        taken.add(s)
    return moved


def same_district(poly_district: str, order_district: str) -> bool:
    return poly_district == order_district or poly_district in DISTRICT_NAMES.get(order_district, set())


def _km(a, b) -> float:
    lat = (a.centroid.y + b.centroid.y) / 2
    from shapely import affinity
    k = math.cos(math.radians(lat))
    return affinity.scale(a, k, 1, origin=(0, 0)).distance(affinity.scale(b, k, 1, origin=(0, 0))) * 111.2


def polygon_sanity(rows: list[dict], polys: dict, poly_district: dict, district: str, nb: Neighbours,
                   own: set | None = None) -> list[dict]:
    """Polygons that cannot be the printed village's: more than 25 km from the rest of its seat (TP seat, or DP
    seat when the TP seat has no other drawn village), or filed under another district and touching none of this
    one's villages. Such a row is not drawn (no_polygon). A far polygon on a row not confirmed may be a wrong
    match instead: that row goes to review (unless the third look decided it). A row the review log already
    keeps undrawn is listed too. Returns the likely source errors."""
    from shapely.ops import unary_union
    # the district's villages: its LGD codes when given (a block of villages the polygon file still files under
    # their old district touch each other), else the polygons filed under it
    own = own if own is not None else {c for c, d in poly_district.items() if same_district(d or '', district)}
    errors = []

    def error(r: dict, problem: str, status: str = 'not drawn', evidence: str = '') -> dict:
        return {'row_id': r['id'], 'lgd_code': r['final_code'], 'problem': problem, 'status': status,
                'swapped_with': r.get('geometry_from', '') if status == 'corrected' else '', 'evidence': evidence}

    for r in rows:
        c = draw_code(r)               # the polygon drawn for the row
        if not r['final_code'] or c not in polys:
            continue
        # a hamlet, a part, or a village printed in two orders: the third look keeps it undrawn here and its
        # polygon is drawn in another seat, so nothing about the polygon is wrong
        if r.get('no_polygon') and r.get('shared_ok'):
            continue
        problems = []
        # far from its TP seat's other villages and from its DP seat's (a TP seat of two villages, one of them
        # wrong, must not blame the right one)
        far = [_km(polys[c], unary_union([polys[m] for m in near])) for near in seat_mates(rows, r, polys)]
        if far and min(far) > FAR_KM:
            problems.append(f'polygon {min(far):.0f} km from the rest of its seat')
        d = poly_district.get(c) or ''
        if d and not same_district(d, district) and not nb.of(c) & own:
            problems.append(f'polygon filed under {d} district, touching no village of {district}')
        if not problems:
            # the third look judged this polygon wrong (two polygons swapped, or geometry=none)
            if r.get('geometry_from') and not r.get('no_polygon'):
                errors.append(error(r, f"polygon swapped in the source with {c}'s: drawn with {c}'s polygon",
                                    'corrected', r.get('log_note', '')))
            elif r.get('no_polygon'):
                errors.append(error(r, 'polygon judged wrong by the third look (review log geometry=none; see the '
                                       'row evidence)', evidence=r.get('log_note', '')))
            continue
        text = '; '.join(problems)
        if (r['status'] != 'confirmed' and r['resolved_by'] != 'third_look' and len(problems) == 1
                and 'km' in text):
            r['status'] = 'review'
            r['evidence'] = '; '.join(x for x in (r['evidence'], f'{text}: a wrong match or a wrong polygon') if x)
            continue
        r['no_polygon'] = True
        r['source_error'] = text
        r['evidence'] = '; '.join(x for x in (r['evidence'], f'{text}: likely a source error, not drawn') if x)
        errors.append(error(r, text))
    return errors


def upstream_swaps(errors: list[dict]) -> list[dict]:
    """The corrected swaps as pairs (each once), for reporting to the source."""
    out, seen = [], set()
    for e in errors:
        if e.get('status') != 'corrected':
            continue
        key = (e['district'], frozenset((e['lgd_code'], e['swapped_with'])))
        if key in seen:
            continue
        seen.add(key)
        b = next((x for x in errors if x.get('status') == 'corrected' and x['district'] == e['district']
                  and x['lgd_code'] == e['swapped_with']), {})
        out.append({'district': e['district'], 'code_a': e['lgd_code'], 'name_a': e['lgd_name'], 'row_a': e['row_id'],
                    'code_b': e['swapped_with'], 'name_b': b.get('lgd_name', ''), 'row_b': b.get('row_id', ''),
                    'problem': "LGD village polygons swapped: each code carries the other village's polygon",
                    'evidence': e['evidence']})
    return out


def _listing_blockers(r: dict, rows: list[dict], pop: dict, alike: set, nb, polys: dict, dp_owners: dict) -> list:
    """Why a row whose seat closes without it may still be a village: an unassigned like-named village with no
    Census population (it may be this place), or a like-named village of another DP seat touching the seat (the
    entry may be its part)."""
    near = mates(rows, r, polys)
    out = []
    for c in sorted(alike):
        held = dp_owners.get(c, set())
        if not held and not pop.get(c):
            out.append(f'unassigned LGD {c} of a like name has no Census population: it may be this place')
        elif held - {r['dp_no']} and nb.touches(c, near):
            out.append(f"like-named LGD {c} of DP {', '.join(map(str, sorted(held)))} touches the seat: the entry "
                       f"may be its part")
    return out


def list_unpopulated(rows: list[dict], printed: dict, pop: dict, alike: dict, nb, polys: dict) -> list[str]:
    """Open rows of a TP seat (or DP seat) that closes exactly without them carry no population of their own:
    each becomes listed_no_geometry (kept in the seat's list, no geometry, not left for review) unless a
    blocker says it may be a village after all (`alike`: row id -> like-named LGD codes of the district).
    Returns the ids listed."""
    listed = []
    dp_owners = _owners(rows, 'dp')
    for level in ('tp', 'dp'):
        owners = _owners(rows, level)
        for seat, rs in _by_seat(rows, level).items():
            p = printed[level].get(seat)
            open_ = [r for r in rs if is_open(r)]
            if not p or not open_:
                continue
            total, why = _total([r for r in rs if not is_open(r)], pop, owners, seat)
            if why or total != p:
                continue
            for r in open_:
                if (r['status'] != 'review' or r['part'] or not r.get('latin') or '?' in r.get('village_gu', '')
                        or r['dp_no'] == '' or r['id'] in listed):
                    continue
                block = _listing_blockers(r, rows, pop, alike.get(r['id'], set()), nb, polys, dp_owners)
                if block:
                    r['evidence'] = '; '.join(x for x in (r['evidence'], f"{level.upper()} seat {seat} closes "
                                              f"exactly without it, but {'; '.join(block)}") if x)
                    continue
                kind = hamlet_kind(r.get('village_gu', ''))
                r['status'], r['final_code'] = LISTED, ''
                r['listed_note'] = 'named in the order, no polygon of its own' + (f' ({kind})' if kind else '')
                r['evidence'] = '; '.join(x for x in (r['evidence'], (
                    f'listed without geometry: {level.upper()} seat {seat} closes exactly without it (no population '
                    f'of its own); no unassigned LGD village of a like name could be it; every candidate parent '
                    f"lies in DP {r['dp_no']}")) if x)
                listed.append(r['id'])
    return listed
