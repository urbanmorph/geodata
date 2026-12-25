"""Lakes and drains (rajakaluve) of Bengaluru Urban with their buffers, from the state's survey plots.

The buffer of a lake is set by its area, from the revenue boundary (Karnataka Act 19 of 2026, section 12(3)). The
buffer of a drain is set by its class, from the drain's edge in the revenue records (UDD 468 MNJ 2025(E),
15 October 2025). K-GIS marks each survey plot as Tank, Stream, River and so on, so both start from those plots, not
from water seen by satellite.

Two more sources are read from data/work/bengaluru_buffers/source/, saved there by hand from data.opencity.in:
the storm water drains map of 2022 (KSRSAC, *.kml), which gives each drain's class, and the lake inventory of 2018
(KLCDA/EMPRI, Volume II, one PDF for each taluk), which gives lake names, recorded extents and survey numbers. OpenCity
lists both as public domain. Our own layer of mapped water (wris_waterbodies) shows where a lake may be missing or larger.

  python scripts/bake_bengaluru_buffers.py            # fetch once, then make data/work/bengaluru_buffers/*.parquet

A step whose inputs have not changed is not run again. A draft: nothing is uploaded.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations, islice, product
from pathlib import Path

import duckdb
from shapely import STRtree, get_parts, make_valid, wkb
from shapely.geometry import LineString, Point
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'data/work/bengaluru_buffers'
PLOTS = 'https://github.com/ramSeraph/indian_cadastrals/releases/download/karnataka/KGISMAPS_KN_Cadastrals.parquet'
SOURCE = WORK / 'source'
VERSION = 3        # of the inventory reader: a new number reads the PDFs again
ACRE = 4046.8564224
AROUND = (77.32, 12.65, 77.86, 13.25)   # Bengaluru Urban and a little more, so a lake on its edge is whole
GAP = 5                                  # metres: village maps do not meet exactly
LIMITS = ((0.05, 0), (0.10, 1), (1, 3), (10, 6), (25, 12), (100, 24))   # acres, metres; above the last: 30
GUNTA_LIMITS = ((0.125, 0), (0.25, 1))   # the first two if "0.05" and "0.10" mean 5 and 10 guntas
DRAINS = {'primary': 15, 'secondary': 10, 'tertiary': 5}   # metres on either side, from the drain's edge
ALONG = 15         # metres: a mapped line this close to a drain plot is the same drain
LEAST = 0.25       # of a plot's length: less than this is a drain that only crosses it; and of a mapped water's area
SURE = 0.8         # of the mapped length on a plot in one class
HALF_WIDTH = 8     # metres: half a usual drain plot, for a drain known only by its middle line
ROAD = 15          # metres: land this close to a plot is a road or a slit between maps, not a gap
GAP_LEAST = 10000  # square metres: a smaller gap is left out
NEAR_LAKE = 300    # metres: the inventory's point is on the bund, not in the middle


def lake_buffer(acres: float, limits: tuple = LIMITS) -> int:
    return next((m for limit, m in limits if acres <= limit), 30)


def unit_unclear(acres: float) -> bool:
    """The Act's table is "in acre/gunta": the two readings differ only for the smallest tanks."""
    return lake_buffer(acres) != lake_buffer(acres, GUNTA_LIMITS + LIMITS[2:])


def near_limit(acres: float, error: float = 0.1) -> bool:
    return lake_buffer(acres * (1 - error)) != lake_buffer(acres * (1 + error))


def join_plots(plots: list[BaseGeometry], gap: float = GAP) -> list[list[int]]:
    """The plots that meet, or nearly, as groups of their positions."""
    if not plots:
        return []
    root = list(range(len(plots)))

    def top(i: int) -> int:
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i
    for i, j in STRtree(plots).query(plots, predicate='dwithin', distance=gap).T:
        root[top(int(i))] = top(int(j))
    groups: dict[int, list[int]] = {}
    for i in range(len(plots)):
        groups.setdefault(top(i), []).append(i)
    return list(groups.values())


def lake_of(plots: list[BaseGeometry], gap: float = GAP) -> BaseGeometry:
    """One shape: the slits between village maps are closed, the outer edge stays where it was."""
    if len(plots) == 1:
        return plots[0]
    return unary_union([p.buffer(gap / 2, join_style='mitre') for p in plots]).buffer(-gap / 2, join_style='mitre')


def area_of(shape: BaseGeometry) -> BaseGeometry:
    """The shape made valid, without the stray lines and points that leaves."""
    return unary_union([p for p in get_parts(get_parts(make_valid(shape))) if p.geom_type == 'Polygon'])


def ring(shape: BaseGeometry, metres: float) -> BaseGeometry:
    return shape.buffer(metres).difference(shape) if metres else shape.buffer(-1e9)


def lakes_met(drain: BaseGeometry, lakes: list[BaseGeometry], gap: float = GAP) -> list[int]:
    return sorted(int(i) for i in STRtree(lakes).query(drain, predicate='dwithin', distance=gap))


# Areas (acres.guntas) in the state's register, from the Survey Department's 2015 lake survey sheets
# (landrecords.karnataka.gov.in/service3/lakesurvey.aspx), by the lake's number in the inventory. Only sheets that cover the
# whole lake, and whose outline, worked out from the edge lengths written on it, comes to the area written on it.
SHEETS = {
    1: '9.29', 11: '9.20', 107: '0.38', 128: '23.10', 356: '21.14', 378: '7.14', 385: '0.39', 824: '21.19', 934: '0.30',
    1142: '1.00', 1330: '7.18', 1357: '0.25', 1515: '9.26',
}
# The same, for lakes the inventory has no single record of: by "village LGD code:survey number".
PLOT_SHEETS = {
    '613034:73': '10.03', '612849:65': '10.21', '938348:32, 938498:1, 939448:114, 939460:59': '103.22',
}


def by_sheet(official: float, widest: int) -> dict:
    """A lake whose official area is known. The plot drawn is not the sheet's own outline, so it is not called good."""
    return dict(official_acres=official, buffer_m=lake_buffer(official), sure='fair', check_m=widest,
                why='the buffer follows the area on the official lake survey sheet; the plot drawn has another area')


def lake_sure(acres: float, recorded: float | None) -> dict:
    """How sure the buffer is, why, and the widest buffer that could apply (`check_m`)."""
    why = []
    if unit_unclear(acres):
        why.append('the law does not say if its smallest sizes are in acres or guntas')
    if recorded is None:
        if near_limit(acres):
            why.append('its area is close to a cut-off')
    elif lake_buffer(recorded) != lake_buffer(acres):
        why.append('its recorded area gives another buffer')
    elif not fits(acres, recorded):
        why.append('its recorded area is far from the area drawn')
    sure = 'doubtful' if why else 'good' if recorded else 'fair'
    if sure == 'fair':
        why.append('no recorded area to compare with')
    widest = max(lake_buffer(a) for a in (acres, recorded or acres * 1.1))
    return dict(sure=sure, why='; '.join(why), check_m=widest)


def drain_sure(basis: str, kind: str | None, share: float) -> dict:
    if kind is None:
        return dict(sure='doubtful', why='its class is not known', check_m=max(DRAINS.values()))
    if basis != 'survey plot':
        return dict(sure='doubtful', why='no survey plot: the rule covers only drains in the revenue records',
                    check_m=DRAINS[kind] + HALF_WIDTH)
    if share < SURE:
        return dict(sure='doubtful', why='two classes of drain run on this plot', check_m=max(DRAINS.values()))
    return dict(sure='good', why='', check_m=DRAINS[kind])


def widen_by_water(lakes: list[dict], waters: list[BaseGeometry]) -> None:
    """A lake whose mapped water would need a wider buffer is checked that far, and is doubtful with no official area."""
    tree = STRtree([r['shape'] for r in lakes])
    wet = [0.0] * len(lakes)
    for w in waters:
        met = tree.query(w, predicate='intersects')
        if len(met) == 1:               # water across two lakes says nothing about the size of either
            wet[int(met[0])] += w.area / ACRE
    for lake, acres in zip(lakes, wet):
        if acres > 1.1 * lake['acres'] and lake_buffer(acres) > lake['buffer_m']:
            lake['check_m'] = max(lake['check_m'], lake_buffer(acres))
            if not lake['official_acres']:
                lake['sure'] = 'doubtful'
                lake['why'] = '; '.join(filter(None, [lake['why'], 'mapped water is larger than the lake drawn']))


def gaps(city: BaseGeometry, plots: list[BaseGeometry], left: list[dict], waters: list[BaseGeometry],
         lakes: list[BaseGeometry]) -> list[dict]:
    """Where "no buffer here" cannot be said: land with no survey plots, and around each recorded lake or mapped water
    with no shape. The inventory's point is on the bund, so such a lake may reach its own width, taken as a circle, in any
    direction. A lake's revenue boundary is wider than its water: that ring is the water's own radius, and the buffer."""
    bare = city.difference(unary_union([p.buffer(ROAD, quad_segs=1) for p in plots])).buffer(ROAD).intersection(city)
    rows = [dict(reason='no survey plots', name='', acres=None, shape=p) for p in get_parts(bare) if p.area >= GAP_LEAST]
    for r in left:
        acres = r['acres'] or 0
        reach = 2 * math.sqrt(acres * ACRE / math.pi) + lake_buffer(acres) + ALONG
        rows.append(dict(reason='recorded lake not drawn', name=r['name'], acres=r['acres'],
                         shape=r['point'].buffer(reach)))
    held = STRtree(lakes)
    for w in waters:
        if not w.intersects(city):
            continue
        out = loose_part(w, [lakes[int(i)] for i in held.query(w, predicate='dwithin', distance=ALONG)])
        if out.area >= LEAST * w.area:
            acres = out.area / ACRE
            rows.append(dict(reason='water with no lake drawn', name='', acres=round(acres, 3),
                             shape=out.buffer(math.sqrt(out.area / math.pi) + lake_buffer(acres) + ALONG)))
    return rows


def class_of(plot: BaseGeometry, lines: list[tuple[str, BaseGeometry]]) -> tuple[str | None, float]:
    """The class that runs along the plot, and its share of the mapped length there."""
    near = plot.buffer(ALONG)
    lengths: Counter = Counter()
    for kind, line in lines:
        lengths[kind] += line.intersection(near).length
    if not lengths or lengths.total() < LEAST * plot.length / 2:
        return None, 0
    kind, most = lengths.most_common(1)[0]
    return kind, round(most / lengths.total(), 2)


def loose_part(line: BaseGeometry, held: list[BaseGeometry]) -> BaseGeometry:
    """What is left of a mapped drain or water outside the plots and lakes that already show it."""
    return line.difference(unary_union([h.buffer(ALONG) for h in held])) if held else line


def inventory_acres(text: str) -> float | None:
    """The inventory's extent column is "A-G": 9.29 is 9 acres 29 guntas, and 40 guntas make an acre."""
    found = re.search(r'(\d+)(?:\.(\d\d))?(?:\s+(\d)/(\d))?', text)
    if not found:
        return None
    acres, guntas, top, bottom = (int(x or 0) for x in found.groups())
    if guntas >= 40:
        return None
    return round(acres + (guntas + (top / bottom if bottom else 0)) / 40, 4)


def degrees(text: str) -> float | None:
    found = re.fullmatch(r'(\d\d)°?(\d\d?)\D(\d\d?(?:\.\d+)?)\D*', re.sub(r'\s', '', text))
    return int(found[1]) + int(found[2]) / 60 + float(found[3]) / 3600 if found else None


def survey_numbers(text: str) -> list[int]:
    return [int(n) for n in re.findall(r'(?<![\d/])\d+', re.sub(r'\([^)]*\)?', ' ', text))]


def match_lake(point: Point, numbers: list[int], lakes: list[dict], acres: float | None = None) -> tuple[int | None, str]:
    """The lake a record is about: one with its survey number near its point, or else the lake at the point. A lake three
    times the recorded extent is another lake: the record is of a pond beside it."""
    near = sorted((lake['shape'].distance(point), i) for i, lake in enumerate(lakes)
                  if lake['shape'].distance(point) <= NEAR_LAKE
                  and not (acres and lake['shape'].area / ACRE > 3 * acres))
    same = [i for _, i in near if lakes[i]['numbers'] & set(numbers)]
    if same:
        size = [abs(math.log(lakes[i]['shape'].area / ACRE / acres)) if acres else 0 for i in same]
        return same[size.index(min(size))], 'survey number'
    return (near[0][1], 'place') if near and near[0][0] <= ALONG else (None, '')


def connect() -> duckdb.DuckDBPyConnection:
    q = duckdb.connect()
    q.execute('install httpfs; load httpfs; install spatial; load spatial; set http_timeout=60000')
    return q


def fetch(q: duckdb.DuckDBPyConnection) -> Path:
    """The plots around the city, once: the source is a dated release that does not change in place."""
    out = WORK / 'plots.parquet'
    if not out.exists():
        x0, y0, x1, y1 = AROUND
        tmp = out.with_suffix('.tmp')
        q.execute(f"""copy (select OBJECTID id, KGISVillageID vid, KGISVillageCode vcode, LGD_VillageCode lgd,
            Category cat, Surnoc surnoc, HissaNo hissa, Kharab kharab, Landcode landcode, "Label" as lbl,
            Surveynumber_Old as old_no, surveynumberi sno, "SHAPE.STArea()" area, last_edited_date edited, geometry
            from read_parquet('{PLOTS}') where bbox.xmin < {x1} and bbox.xmax > {x0} and bbox.ymin < {y1}
            and bbox.ymax > {y0}) to '{tmp}' (format parquet)""")
        os.replace(tmp, out)
    return out


def layer_url(layer: str) -> str:
    """The parquet of one of our own published layers."""
    layers = json.loads((ROOT / 'web/public/catalog.json').read_text())
    text = json.dumps(next(x for x in layers['layers'] if x['id'] == layer))
    return next(part for part in text.split('"') if part.endswith('.parquet') and part.startswith('https'))


def fetch_waters(q: duckdb.DuckDBPyConnection) -> Path:
    """Mapped water around the city, once for each version of our layer."""
    url = layer_url('wris_waterbodies')
    out = WORK / f'waters-{hashlib.sha256(url.encode()).hexdigest()[:8]}.parquet'
    if not out.exists():
        x0, y0, x1, y1 = AROUND
        tmp = out.with_suffix('.tmp')
        q.execute(f"""copy (select objectid, geometry from read_parquet('{url}') where xmin < {x1} and xmax > {x0}
            and ymin < {y1} and ymax > {y0} order by objectid) to '{tmp}' (format parquet)""")
        os.replace(tmp, out)
    return out


def district(q: duckdb.DuckDBPyConnection) -> bytes:
    url = layer_url('lgd_districts')
    row = q.execute(f"""select ST_AsWKB(ST_Transform(ST_GeomFromWKB(ST_AsWKB(geometry)), 'EPSG:4326', 'EPSG:32643', true))
        from read_parquet('{url}') where dist_lgd = 525""").fetchone()
    if row is None:
        raise SystemExit('Bengaluru Urban (LGD 525) is not in lgd_districts')
    return bytes(row[0])


def to_metres(q: duckdb.DuckDBPyConnection, shapes: list[BaseGeometry]) -> list[BaseGeometry]:
    lines = WORK / 'shapes.ndjson'
    lines.write_text('\n'.join(json.dumps(dict(n=n, shape=g.wkb_hex)) for n, g in enumerate(shapes)))
    out = q.execute(f"""select ST_AsWKB(ST_Transform(ST_GeomFromHEXWKB(shape), 'EPSG:4326', 'EPSG:32643', true))
        from read_json('{lines}', format = 'newline_delimited', maximum_object_size = 100000000) order by n""").fetchall()
    lines.unlink()
    return [wkb.loads(bytes(g)) for g, in out]


def read_drain_map(q: duckdb.DuckDBPyConnection, path: Path) -> list[tuple[str, BaseGeometry]]:
    kinds, lines = [], []
    for mark in path.read_text().split('<Placemark')[1:]:
        kind = re.search(r'name="Type">([^<]*)', mark)
        if not kind or kind[1].strip().lower() not in DRAINS:
            raise SystemExit(f'{path.name}: a drain with no class')
        for part in re.findall(r'<coordinates>([^<]*)', mark):
            points = [tuple(map(float, p.split(',')[:2])) for p in part.split()]
            if len(points) > 1:
                kinds.append(kind[1].strip().lower())
                lines.append(LineString(points))
    return list(zip(kinds, to_metres(q, lines)))


def record_of(c: list[str], page: int) -> dict:
    place = c[8:]
    if not (place[0] and place[1]):   # an empty cell has pushed the rest of the row one column on
        place = [x for x in place if x] + [''] * 5
    lat, lon, extent, survey, kind = place[:5]
    return dict(number=int(c[0]), taluk=c[1], hobli=c[2], village=c[3], name=c[4],
                other_name='' if c[5] == 'No' else c[5], lat=lat, lon=lon, extent=extent, survey=survey, kind=kind,
                page=page)


def read_inventory(path: Path) -> list[dict]:
    """The lakes in one volume, kept beside it as JSON: the tables take some seconds to read."""
    kept = path.with_suffix(f'.lakes-{VERSION}.json')
    if kept.exists() and kept.stat().st_mtime > path.stat().st_mtime:
        return json.loads(kept.read_text())
    import fitz  # only the first run needs it
    rows = []
    with fitz.open(path) as book:
        for page in book:
            if 'MORPHOMETRIC' not in page.get_text():
                continue
            for table in page.find_tables().tables:
                for cells in table.extract():
                    c = [re.sub(r'\s+', ' ', x or '').strip() for x in cells]
                    if re.fullmatch(r'\d+', c[0]) and len(c) > 12:
                        rows.append(record_of(c, page.number + 1))
    kept.write_text(json.dumps(rows, ensure_ascii=False))
    return rows


def write(q: duckdb.DuckDBPyConnection, name: str, rows: list[dict]) -> None:
    """Rows with `shape` in UTM metres, written as lon/lat GeoParquet."""
    lines = WORK / f'{name}.ndjson'
    lines.write_text('\n'.join(json.dumps({**r, 'shape': r['shape'].wkb_hex}) for r in rows))
    tmp = WORK / f'{name}.tmp'
    q.execute(f"""copy (select * exclude (shape), ST_Transform(ST_GeomFromHEXWKB(shape), 'EPSG:32643', 'EPSG:4326', true)
        geometry from read_json('{lines}', format = 'newline_delimited', maximum_object_size = 100000000))
        to '{tmp}' (format parquet)""")
    lines.unlink()
    os.replace(tmp, WORK / f'{name}.parquet')


def lake_row(shape: BaseGeometry, parts: list[dict], basis: str) -> dict:
    acres = shape.area / ACRE
    acres = round(acres, 4)
    return dict(lake=min(p['id'] for p in parts), acres=acres, buffer_m=lake_buffer(acres),
                measured_buffer_m=lake_buffer(acres), basis=basis,
                plots=len(parts), villages=len({p['lgd'] for p in parts}),
                survey_numbers=', '.join(sorted({f"{p['lgd']}:{p['sno']}" for p in parts if p['sno']})),
                numbers={p['sno'] for p in parts if p['sno']}, parts=parts, shape=shape)


def fits(acres: float, recorded: float) -> bool:
    return 0.75 < acres / recorded < 1.33


def acres_of(parts: list[dict]) -> float:
    return sum(p['shape'].area for p in parts) / ACRE


def named_plots(parts: list[dict], numbers: list[int], recorded: float) -> list[dict]:
    """The plots a record names. Where villages share a number, the ones that come closest to the recorded extent."""
    choices = []
    for n, times in Counter(numbers).items():
        villages = sorted({p['lgd'] for p in parts if p['sno'] == n})
        if villages:
            choices.append([[p for p in parts if p['sno'] == n and p['lgd'] in some]
                            for some in combinations(villages, min(times, len(villages)))])
    every = [[p for plots in pick for p in plots] for pick in islice(product(*choices), 1000)]
    return min(every, key=lambda own: abs(acres_of(own) - recorded))


def split_by_records(parts: list[dict], records: list[dict]) -> list[list[dict]]:
    """Plots that meet can be two lakes. A record stands alone if its own plots come to its extent and either the whole
    does not, or the other plots have a record too. A plot with no survey number goes with the largest lake it meets."""
    claims: list[list[dict]] = []
    for r in records:
        own = named_plots(parts, r['numbers'], r['acres']) if r['acres'] else []
        if own and fits(acres_of(own), r['acres']) and not any(p in claim for p in own for claim in claims):
            claims.append(own)
    if len(claims) == 1 and any(r['acres'] and fits(acres_of(parts), r['acres']) for r in records):
        return [parts]
    rest = [p for p in parts if p['sno'] and not any(p in claim for claim in claims)]
    if not claims or (len(claims) == 1 and not rest):
        return [parts]
    groups = claims + [[rest[i] for i in group] for group in join_plots([p['shape'] for p in rest])]
    order = {p['id']: n for n, p in enumerate(parts)}
    for p in parts:
        if not p['sno']:
            meets = [g for g in groups if any(p['shape'].dwithin(o['shape'], GAP) for o in g)]
            max(meets or groups, key=acres_of).append(p)
    return [sorted(g, key=lambda p: order[p['id']]) for g in groups]


def grow(shape: BaseGeometry, recorded: float, numbers: list[int], parcels: list[dict]) -> list[dict]:
    """The adjoining plots a record names, for a lake short of its recorded extent: as many as do not pass it."""
    added: list[dict] = []
    room = 1.1 * recorded * ACRE - shape.area
    named = sorted((p for p in parcels if p['sno'] in numbers), key=lambda p: -p['shape'].area)
    while True:
        reach = [shape, *(p['shape'] for p in added)]
        more = next((p for p in named if p not in added and p['shape'].area <= room
                     and any(p['shape'].dwithin(s, GAP) for s in reach)), None)
        if more is None:
            return added
        added.append(more)
        room -= more['shape'].area


def add_records(lakes: list[dict], records: list[dict], parcels: list[dict]) -> list[dict]:
    """Each lake gets the names and extents recorded for it. A record with no lake becomes one where the plot with its
    survey number, at its point, has about its recorded area. The records still without a lake are returned."""
    tree = STRtree([p['shape'] for p in parcels])
    about: dict[int, list[dict]] = {}
    for r in records:
        i, how = match_lake(r['point'], r['numbers'], lakes)
        if how == 'survey number' and len(lakes[i]['parts']) > 1:
            about.setdefault(i, []).append(r)
    for i, found in about.items():
        groups = split_by_records(lakes[i]['parts'], found)
        if len(groups) > 1:
            made = [lake_row(area_of(lake_of([p['shape'] for p in g])), g, lakes[i]['basis']) for g in groups]
            lakes[i] = made[0]
            lakes.extend(made[1:])
    for lake in lakes:
        lake['records'] = []
    left = []
    for r in records:
        whole = not r['survey'].lower().startswith('in sy')   # "In Sy no 6" is a pond inside a larger plot
        i, how = match_lake(r['point'], r['numbers'], lakes, r['acres'])
        if i is None and whole and r['acres']:
            parts = [parcels[int(j)] for j in tree.query(r['point'], predicate='dwithin', distance=NEAR_LAKE / 3)]
            parts = [p for p in parts if p['sno'] in r['numbers']]
            shape = area_of(lake_of([p['shape'] for p in parts])) if parts else None
            if shape is not None and fits(shape.area / ACRE, r['acres']):
                lakes.append({**lake_row(shape, parts, 'plot named in the inventory'), 'records': []})
                i, how = len(lakes) - 1, 'survey number'
        if i is None:
            left.append(r)
        else:
            lakes[i]['records'].append((how, r))
    for lake in lakes:
        found = lake.pop('records')
        found = [r for how, r in found if how == 'survey number'] or [r for _, r in found]
        known = [r['acres'] for r in found if r['acres']]
        recorded = max(known) if known else None
        if recorded and lake['acres'] < 0.9 * recorded:
            numbers = [n for r in found for n in r['numbers']]
            near = [parcels[int(j)] for j in tree.query(lake['shape'], predicate='dwithin', distance=1000)]
            extra = grow(lake['shape'], recorded, numbers, near)
            if extra:
                parts = lake['parts'] + extra
                lake.update(lake_row(area_of(lake_of([p['shape'] for p in parts])), parts,
                                     'tank plot and plots named in the inventory'))
            if lake['acres'] * 3 < recorded:   # a patch beside the recorded lake, which is still to be drawn
                left += [r for r in found if r['acres'] == recorded]
                found = [r for r in found if r['acres'] != recorded]
                recorded = max((r['acres'] for r in found if r['acres']), default=None)
        lake.update(name='; '.join(dict.fromkeys(r['name'] for r in found)), record_numbers=[r['number'] for r in found],
                    recorded_acres=recorded, recorded_buffer_m=lake_buffer(recorded) if recorded else None,
                    buffer_m=max(lake['measured_buffer_m'], lake_buffer(recorded or 0)),   # the wider of the two
                    official_acres=None, **lake_sure(lake['acres'], recorded))
        sheet = PLOT_SHEETS.get(lake['survey_numbers']) or (SHEETS.get(found[0]['number']) if len(found) == 1 else None)
        if sheet:
            official = inventory_acres(sheet)
            lake.update(by_sheet(official, max(lake['check_m'], lake['buffer_m'], lake_buffer(official))))
        lake.pop('numbers')
        lake.pop('parts')
    return left


def make_drains(plots: list[dict], lines: list[tuple[str, BaseGeometry]], lakes: list[BaseGeometry],
                rivers: list[BaseGeometry]) -> list[dict]:
    """The drain plots with their class, then the mapped drains that no plot shows."""
    tree = STRtree([g for _, g in lines])
    drains = []
    for s in plots:
        shape = s['shape']
        kind, share = class_of(shape, [lines[int(i)] for i in tree.query(shape, predicate='dwithin', distance=ALONG)])
        drains.append(dict(drain=s['id'], basis='survey plot', kind=s['cat'], drain_class=kind, class_share=share,
                           buffer_m=DRAINS.get(kind or ''), **drain_sure('survey plot', kind, share), village_lgd=s['lgd'],
                           lakes_met=len(lakes_met(shape, lakes)), meets_river=bool(lakes_met(shape, rivers)),
                           acres=round(shape.area / ACRE, 3), mean_width_m=round(2 * shape.area / shape.length, 1),
                           shape=shape))
    held = [s['shape'] for s in plots] + lakes
    held_tree = STRtree(held)
    for n, (kind, line) in enumerate(lines):
        left = loose_part(line, [held[int(i)] for i in held_tree.query(line, predicate='dwithin', distance=ALONG)])
        left = unary_union([p for p in get_parts(left) if p.length >= 2 * ALONG])
        if not left.is_empty:
            drains.append(dict(drain=-n - 1, basis='mapped line', kind='Drain', drain_class=kind, class_share=1,
                               buffer_m=DRAINS[kind], **drain_sure('mapped line', kind, 1), village_lgd=None, lakes_met=None,
                               meets_river=None, acres=None, mean_width_m=None, shape=left))
    return drains


def bake() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    q = connect()
    plots = fetch(q)
    print('plots ready', plots.stat().st_size // 10**6, 'MB', flush=True)
    wet = fetch_waters(q)
    sources = sorted([*SOURCE.glob('*.kml'), *SOURCE.glob('*.pdf')])
    stamp = hashlib.sha256(json.dumps([VERSION, [(p.name, p.stat().st_size) for p in (plots, wet, *sources)]])
                           .encode() + Path(__file__).read_bytes()).hexdigest()
    done = WORK / 'stamp.txt'
    if done.exists() and done.read_text() == stamp:
        print('up to date')
        return
    maps = [p for p in sources if p.suffix == '.kml']
    if len(maps) != 1:
        raise SystemExit(f'one drains map (.kml) is needed in {SOURCE}, found {len(maps)}')
    lines = read_drain_map(q, maps[0])
    with ProcessPoolExecutor(4) as pool:
        records = [r for rows in pool.map(read_inventory, [p for p in sources if p.suffix == '.pdf']) for r in rows]
    print('drain lines', dict(Counter(k for k, _ in lines)), '; inventory', dict(Counter(r['taluk'] for r in records)),
          flush=True)

    city = area_of(wkb.loads(district(q)))
    rows = q.execute(f"""select cat, id, lgd, sno,
        ST_AsWKB(ST_Transform(ST_GeomFromWKB(ST_AsWKB(geometry)), 'EPSG:4326', 'EPSG:32643', true))
        from read_parquet('{plots}')""").fetchall()
    kinds: dict[str, list[dict]] = {}
    for cat, id_, lgd, sno, g in rows:
        shape = wkb.loads(bytes(g))
        kinds.setdefault(cat, []).append(dict(id=id_, cat=cat, lgd=lgd, sno=sno, shape=shape))
    for cat in ('Tank', 'Stream', 'Canal', 'River'):
        for p in kinds.get(cat, []):
            p['shape'] = area_of(p['shape'])
    print({k: len(v) for k, v in kinds.items()}, flush=True)

    tanks = kinds['Tank']
    lakes = []
    for group in join_plots([t['shape'] for t in tanks]):
        parts = [tanks[i] for i in group]
        shape = area_of(lake_of([p['shape'] for p in parts]))
        if shape.intersects(city):
            lakes.append(lake_row(shape, parts, 'tank plot'))
    placed = [dict(r, y=degrees(r['lat']), x=degrees(r['lon'])) for r in records]
    print('records with no readable point', [r['number'] for r in placed if not (r['x'] and r['y'])], flush=True)
    placed = [r for r in placed if r['x'] and r['y']]
    seen = [dict(r, point=point, acres=inventory_acres(r['extent']), numbers=survey_numbers(r['survey']))
            for r, point in zip(placed, to_metres(q, [Point(r['x'], r['y']) for r in placed]))]
    others = [p for cat, ps in kinds.items() if cat not in ('Tank', 'Stream', 'Canal', 'River') for p in ps]
    left = add_records(lakes, seen, others)
    waters = [area_of(wkb.loads(bytes(g))) for g, in q.execute(f"""select
        ST_AsWKB(ST_Transform(ST_GeomFromWKB(ST_AsWKB(geometry)), 'EPSG:4326', 'EPSG:32643', true))
        from read_parquet('{wet}')""").fetchall()]
    widen_by_water(lakes, waters)
    write(q, 'lakes', lakes)
    write(q, 'lake_buffers', [{**r, 'shape': ring(r['shape'], r['buffer_m'])} for r in lakes if r['buffer_m']])
    write(q, 'lakes_not_drawn', [{**{k: v for k, v in r.items() if k not in ('point', 'numbers', 'lat', 'lon', 'x', 'y')},
                                  'shape': r['point']} for r in left])
    print('lakes', len(lakes), dict(sorted(Counter(r['buffer_m'] for r in lakes).items())), '; with a record',
          sum(bool(r['name']) for r in lakes), '; records not drawn', len(left), '; with a checked sheet',
          sum(bool(r['official_acres']) for r in lakes), 'of', len(SHEETS) + len(PLOT_SHEETS), flush=True)

    bare = gaps(city, [p['shape'] for ps in kinds.values() for p in ps], left, waters, [r['shape'] for r in lakes])
    write(q, 'gaps', bare)
    print('gaps', dict(Counter(g['reason'] for g in bare)), '; no plots on',
          round(sum(g['shape'].area for g in bare if g['reason'] == 'no survey plots') / 1e6, 1), 'sq km', flush=True)

    drains = make_drains([s for cat in ('Stream', 'Canal') for s in kinds.get(cat, []) if s['shape'].intersects(city)],
                         lines, [r['shape'] for r in lakes], [r['shape'] for r in kinds.get('River', [])])
    write(q, 'drains', drains)
    write(q, 'drain_buffers', [{**r, 'shape': ring(r['shape'], r['buffer_m'])} for r in drains if r['buffer_m']])
    print('drains', dict(Counter((r['basis'], r['drain_class']) for r in drains)), flush=True)
    for name, made in (('lakes', lakes), ('drains', drains)):
        print(name, dict(Counter((r['basis'], r['sure']) for r in made)), flush=True)
    done.write_text(stamp)


if __name__ == '__main__':
    sys.exit(bake())
