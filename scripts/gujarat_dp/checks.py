"""Internal consistency checks of one district's reading. Each returns a dict with 'ok' and its findings."""
from __future__ import annotations


def _seat(key: tuple) -> str:
    return f'{key[0]}-{key[1]}'


def tp_in_one_dp(annex2: set[tuple], dp_tps: dict[int, list[tuple]]) -> dict:
    """Every TP seat of Annexure-2 lies in exactly one DP seat of the main table. Keys are (taluka, TP no)."""
    count: dict[tuple, int] = {}
    for tps in dp_tps.values():
        for k in tps:
            count[k] = count.get(k, 0) + 1
    none = sorted(_seat(k) for k in annex2 if k not in count)
    many = sorted(_seat(k) for k, n in count.items() if n > 1)
    extra = sorted(_seat(k) for k in count if k not in annex2)
    return {'ok': not (none or many or extra), 'in_no_dp': none, 'in_two_or_more': many, 'not_in_annex2': extra}


def dp_count(found: int, annexure1: int, summary: int | None) -> dict:
    """The DP seats read equal Annexure-1's count (and the order's own total on page 1, when read)."""
    ok = found == annexure1 and (summary is None or summary == annexure1)
    return {'ok': ok, 'found': found, 'annexure1': annexure1, 'order_total': summary}


def tp_numbering(by_taluka: dict[str, list[int]]) -> dict:
    """TP seat numbers run 1..N in each taluka, with no gap or repeat."""
    problems = {}
    for t, nos in by_taluka.items():
        seen = sorted(nos)
        top = max(seen, default=0)
        missing = [n for n in range(1, top + 1) if n not in seen]
        repeated = sorted({n for n in seen if seen.count(n) > 1})
        if missing or repeated:
            problems[t] = {'missing': missing, 'repeated': repeated}
    return {'ok': not problems, 'problems': problems, 'seats': {t: len(n) for t, n in by_taluka.items()}}


def village_once(rows: list[dict]) -> dict:
    """No LGD village is in two seats unless the order splits it (wards / part)."""
    seats: dict[str, list] = {}
    split: dict[str, bool] = {}
    for r in rows:
        if not r['lgd_code']:
            continue
        seats.setdefault(r['lgd_code'], []).append(r['seat'])
        split[r['lgd_code']] = split.get(r['lgd_code'], True) and bool(r['part'])
    multi = {c: sorted(set(s)) for c, s in seats.items() if len(set(s)) > 1}
    bad = {c: s for c, s in multi.items() if not split[c]}
    return {'ok': not bad, 'shared_unsplit': bad, 'split': {c: s for c, s in multi.items() if split[c]}}


def population(tps: list[dict], census: dict[str, int], tolerance: float = 0.02) -> dict:
    """Printed TP seat populations (2011) against the Census 2011 total of the villages matched to the seat,
    for seats whose villages are all whole and all matched to a village with a Census 2011 figure."""
    compared, within, skipped, worst = 0, 0, {'split_village': 0, 'unmatched_or_no_census': 0}, []
    for tp in tps:
        if tp['printed'] is None:
            skipped['unmatched_or_no_census'] += 1
            continue
        if any(part for _, part in tp['villages']):
            skipped['split_village'] += 1
            continue
        if any(not code or code not in census for code, _ in tp['villages']):
            skipped['unmatched_or_no_census'] += 1
            continue
        total = sum(census[code] for code in {code for code, _ in tp['villages']})     # each village once
        compared += 1
        diff = (total - tp['printed']) / max(tp['printed'], 1)
        if abs(diff) <= tolerance:
            within += 1
        else:
            worst.append((tp['seat'], tp['printed'], total, round(diff, 3)))
    worst.sort(key=lambda w: -abs(w[3]))
    return {'compared': compared, 'within': within, 'tolerance': tolerance, 'skipped': skipped,
            'off': worst[:25]}


def unassigned(lgd: list[dict], assigned: set[str]) -> dict:
    """LGD villages of the district in no seat, by category: rural ones should all be in a seat; towns
    (municipalities) are expected to be absent from district panchayats."""
    rural = [(v['code'], v['name']) for v in lgd if v['category'] == 'Rural' and v['code'] not in assigned]
    urban_in = [(v['code'], v['name']) for v in lgd if v['category'] == 'Urban' and v['code'] in assigned]
    urban_out = [(v['code'], v['name']) for v in lgd if v['category'] == 'Urban' and v['code'] not in assigned]
    other = [(v['code'], v['name'], v['category']) for v in lgd
             if v['category'] not in ('Rural', 'Urban') and v['code'] not in assigned]
    return {'ok': not rural, 'rural_unassigned': rural, 'urban_assigned': urban_in, 'urban_unassigned': urban_out,
            'other_unassigned': other}
