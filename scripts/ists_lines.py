"""Which line of the official reports a line on PM GatiShakti's map is.

The map names a line by its two ends, and so do the Central Electricity Authority's and CTUIL's reports, each in its own
way ("KPS2 (GIS) - Halvad", "765 kV D/C Khavda II to Halvad"). Two names are the same line when both ends agree, with
their station numbers, at the same voltage. The length is a second check: the reports count circuit kilometres (ckm),
so a double-circuit line has twice its route.
"""
from __future__ import annotations

import difflib
import re

SURE = 0.95
ALIKE = 0.84                # Ananthpuram is Ananthapuram; Solapur is not Kolhapur
LENGTH_WITHIN = 0.15
DETOUR = (0.95, 1.5)        # a route over the straight distance: 1.03 to 1.51 for nine in ten lines on the map
WHOLE = 0.8                 # a drawing this much as long as another is of the whole line
COMMISSIONED, BUILDING, BIDDING = 'Commissioned', 'Under construction', 'Under bidding'
STOPPED = 'On hold or cancelled'
NAME_AND_LENGTH, NAME_ONLY, LENGTH_DIFFERS = 'name and length agree', 'name agrees', 'name agrees, length differs'
LATEST, EARLIER = 'latest', 'earlier route of the same line'
STRAIGHT = 'straight line between its two ends: no route is published'
STAGE = {'Under Bidding': 0, 'Under Construction': 1, 'Commissioned': 2}
ROMAN = {'i': 1, 'ii': 2, 'iii': 3, 'iv': 4, 'v': 5, 'vi': 6, 'vii': 7}
MONTHS = ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
NOT_A_PLACE = frozenset('''line lines transmission tranmissison transmissison trans ckt ckts circuit circuits both one the and
for with from near new existing pooling pool station substation sub switching end bypassing bypass quad twin triple hexa
moose zebra snowbird bersimis acsr aaac htls conductor equivalent lapwing hvdc bipole bipolar lcc vsc gis powergrid section
sec phase part capable evacuate overload specified dedicated metallic return parallel between loop out lilo along proposed
approx bus interim arrangement through side under scope utilazing tower nos'''.split())


def _plain(name: str) -> str:
    s = re.sub(r'[–—‐−]', '-', name.lower())
    s = re.sub(r'\b(along with|to be (established|terminated))\b.*', ' ', s)     # its reactors and bays, not its ends
    s = re.sub(r'\bkps\s*-?\s*(\d)', r' khavda \1 ', s)
    s = re.sub(r'±?\s*\d{2,3}(\s*/\s*\d{2,3})*\s*k\s*v', ' ', s)
    s = re.sub(r'\b[dsmt]\s*/\s*c\b|\bs/s\b|\d+\s*x\s*[sd]?/?c?\b', ' ', s)
    return re.sub(r'\b(66|132|220|230|400|765|800)\b', ' ', s)


def stations(name: str) -> list[tuple[str, int | None]]:
    """The places a line's name gives, each with its station number (Bikaner-III is ('bikaner', 3))."""
    out: list[list] = []
    for word in re.findall(r'[a-z]+|\d+', _plain(name)):
        number = ROMAN.get(word) or (int(word) if word.isdigit() and int(word) < 10 else None)
        if number:
            if out and out[-1][1] is None:
                out[-1][1] = number
        elif len(word) > 2 and not word.isdigit() and word not in NOT_A_PLACE:
            out.append([word, None])
    return [(w, n) for w, n in out]


def _same(a: tuple, b: tuple) -> float:
    if (a[1] or 1) != (b[1] or 1):
        return 0
    ratio = 1.0 if a[0] == b[0] else difflib.SequenceMatcher(None, a[0], b[0]).ratio()
    return 1.0 if ratio >= ALIKE else 0


def likeness(a: list[tuple], b: list[tuple]) -> float:
    """1 when every place in either name is in the other."""
    if not a or not b:
        return 0

    def share(x, y):
        return sum(max(_same(p, q) for q in y) for p in x) / len(x)

    return (share(a, b) + share(b, a)) / 2


def voltage(name: str) -> int | None:
    found = [int(v) for v in re.findall(r'(\d{2,3})(?=\s*(?:/\s*\d{2,3}\s*)*k\s*v)', name.lower())]
    return max(found) if found else None


def is_loop(name: str) -> bool:
    """A loop-in loop-out: a short tap that brings an existing line into a new station."""
    return bool(re.search(r'\blilo\b|\bloop\b', name.lower()))


def is_second(name: str) -> bool:
    """A second line beside the first, between the same two stations."""
    return bool(re.search(r'\b(2nd|second)\b', name.lower()))


def length_agrees(route_km: float | None, ckm: float | None, name: str) -> bool | None:
    """Whether the drawn route fits the reported circuit kilometres; None when either is not known."""
    if not route_km or not ckm:
        return None
    circuits = (1, 2, 4) if is_loop(name) else (1,) if re.search(r's\s*/\s*c', name.lower()) else (2,)
    return any(abs(ckm / (route_km * n) - 1) <= LENGTH_WITHIN for n in circuits)


def ends_agree(straight_km: float, ckm: float) -> bool:
    """Whether a double-circuit line of this reported length can join two places this far apart."""
    return DETOUR[0] <= ckm / 2 / straight_km <= DETOUR[1]


def month(text: str | None) -> str | None:
    """'Sep - 27', 'Jan-2014' and '22-Jul-2028' as 2027-09, 2014-01 and 2028-07."""
    m = re.match(r'\s*(?:\d{1,2}-)?([A-Za-z]{3})[a-z]*\W*(\d{4}|\d{2})\s*$', text or '')
    if not m or m[1].lower() not in MONTHS:
        return None
    return f"{2000 + int(m[2]) % 100}-{MONTHS.index(m[1].lower()) + 1:02d}"


def official_row(*, name: str, status: str, source: str, ckm: float | None = None, **more) -> dict:
    """A report's row. Its key is the line itself, so the same line in two reports has one key."""
    at, kv, loop = stations(name), voltage(name), is_loop(name)
    key = f"{kv}|{'loop' if loop else 'line'}{'|2nd' if is_second(name) else ''}|" + '+'.join(
        sorted({f"{w}{n or ''}" for w, n in at}))
    return {'name': name, 'status': status, 'source': source, 'ckm': ckm, **more, 'key': key,
            '_at': at, '_kv': kv, '_loop': loop}


def match(name: str, kv: int | None, route_km: float | None, map_status: str, rows: list[dict]) -> dict | None:
    """The official row for a line on the map, and how well it agrees. A line built years ago can share both ends with
    a planned one: when the reports have both, the map's own status decides."""
    at, loop = stations(name), is_loop(name)
    same = [r for r in rows if r['_loop'] == loop and (not r['_kv'] or not kv or r['_kv'] == kv)
            and likeness(at, r['_at']) >= SURE]
    if not same:
        return None
    done = map_status == 'Commissioned'

    def rank(r):
        fits = length_agrees(route_km, r['ckm'], name)
        agrees = (r['status'] == COMMISSIONED) == done
        return (is_second(r['name']) == is_second(name), agrees, fits is True,
                r['ckm'] is not None, r['source'] == 'CEA', r['status'] == COMMISSIONED)

    best = max(same, key=rank)
    fits = length_agrees(route_km, best['ckm'], name)
    return {'row': best, 'check': NAME_ONLY if fits is None else NAME_AND_LENGTH if fits else LENGTH_DIFFERS}


def settle(rows: list[dict]) -> list[dict]:
    """The rows without those a newer word overtakes: the two reports are not updated together, so one can still list as
    being built a line the other says is charged. A row with its length stays: CEA clears it when the line is done.
    The reports of finished lines do not count here: they also have old lines between the same two stations.
    A line one monthly report says is stopped is not still being built in the other."""
    done = {r['key'] for r in rows if r['status'] == COMMISSIONED and 'finished' not in r.get('report', '')}
    open_ = {r['key'] for r in rows if r['status'] == BUILDING and r['ckm'] is not None}
    halted = {r['key'] for r in rows if r['status'] == STOPPED and 'bidding' not in r.get('report', '')}
    building = {r['key'] for r in rows if r['status'] == BUILDING}

    def stands(r):
        if r['status'] == BUILDING:
            return r['key'] not in halted and r['key'] not in done - open_
        if r['status'] == STOPPED and r['key'] not in halted:       # the calendar is older than the monthly reports
            return r['key'] not in building | done
        return r['status'] == COMMISSIONED or r['key'] not in done - open_
    return [r for r in rows if stands(r)]


def mark_earlier_routes(rows: list[dict]) -> None:
    """The map keeps the route drawn for bidding beside the one drawn for building. Of the rows that are one official
    line, those at an earlier stage than the furthest are marked, when the later drawing is about as long: a later one
    that is much shorter is only a part of the line. Parts at the same stage are all kept."""
    lines: dict[tuple, list[dict]] = {}
    for r in rows:
        r['route'] = LATEST
        if r['official_id'] is not None:       # an old and a new line can have the same ends
            lines.setdefault((r['official_id'], r['status_now'] == COMMISSIONED), []).append(r)
    for same in lines.values():
        furthest = max(STAGE[r['map_status']] for r in same)
        drawn = sum(r['route_km'] for r in same if STAGE[r['map_status']] == furthest)
        for r in same:
            if STAGE[r['map_status']] < furthest and drawn >= WHOLE * r['route_km']:
                r['route'] = EARLIER
