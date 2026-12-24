"""Lakes and drains (rajakaluve) of Bengaluru Urban with their buffers, from the state's survey plots.

The buffer of a lake is set by its area, from the revenue boundary (Karnataka Act 19 of 2026, section 12(3)). The
buffer of a drain is set by its class, from the drain's edge in the revenue records (UDD 468 MNJ 2025(E),
15 October 2025). K-GIS marks each survey plot as Tank, Stream, River and so on, so both start from those plots, not
from water seen by satellite.

Two more sources. The storm water drains map of 2022 (KSRSAC, *.kml, public domain on data.opencity.in) gives each
drain's class; it is saved by hand in data/work/bengaluru_buffers/source/. Our own layer wris_waterbodies (CC0) shows
where there is water with no tank plot. The lake inventory of EMPRI is not used: all its rights are reserved.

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
from pathlib import Path

import duckdb
from shapely import STRtree, get_parts, make_valid, wkb
from shapely.geometry import LineString
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'data/work/bengaluru_buffers'
PLOTS = 'https://github.com/ramSeraph/indian_cadastrals/releases/download/karnataka/KGISMAPS_KN_Cadastrals.parquet'
SOURCE = WORK / 'source'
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


# Areas (acres-guntas) in the state's register, from the Survey Department's 2015 lake survey sheets
# (landrecords.karnataka.gov.in/service3/lakesurvey.aspx), by village code and survey number. Only sheets that cover the
# whole lake, and whose outline, worked out from the edge lengths written on it, comes to the area written on it.
SHEETS = {
    '612849:57': '0-39', '612849:65': '10-21', '612883:16': '7-14', '612929:198': '21-14', '613003:8': '1-00',
    '613034:73': '10-03', '613105:104': '21-19', '613184:57': '0-30', '924158:34': '7-18', '938347:103': '0-38',
    '938348:32, 938498:1, 939448:114, 939460:59': '103-22', '938349:18, 938351:26, 938497:67': '23-10',
    '938420:14': '9-26', '939407:80': '9-29', '939416:148': '9-20',
}


def sheet_acres(text: str) -> float:
    """40 guntas make an acre."""
    acres, guntas = map(int, text.split('-'))
    return acres + guntas / 40


def settle(lakes: list[dict], waters: list[BaseGeometry]) -> None:
    """Each lake's buffer, how sure it is and why, and the widest buffer that could apply (`check_m`)."""
    tree = STRtree([r['shape'] for r in lakes])
    water = [0.0] * len(lakes)
    for w in waters:
        met = tree.query(w, predicate='intersects')
        if len(met) == 1:               # water across two lakes says nothing about the size of either
            water[int(met[0])] += w.area / ACRE
    for lake, wet in zip(lakes, water):
        acres = lake['acres']
        sheet = SHEETS.get(lake['survey_numbers'])
        official = sheet_acres(sheet) if sheet else None
        why = []
        if official:
            why.append('the buffer follows the area on the official lake survey sheet; the plot drawn has another area')
        else:
            if unit_unclear(acres):
                why.append('the law does not say if its smallest sizes are in acres or guntas')
            if near_limit(acres):
                why.append('its area is close to a cut-off')
            if wet > 1.1 * acres:
                why.append('mapped water is larger than the plot')
        sure = 'doubtful' if why and not official else 'fair'
        lake.update(official_acres=official, buffer_m=lake_buffer(official or acres), sure=sure,
                    why='; '.join(why) or 'no official area to compare with',
                    check_m=max(lake_buffer(a) for a in (official or acres * 1.1, acres, wet if wet > 1.1 * acres else 0)))


def drain_sure(basis: str, kind: str | None, share: float) -> dict:
    if kind is None:
        return dict(sure='doubtful', why='its class is not known', check_m=max(DRAINS.values()))
    if basis != 'survey plot':
        return dict(sure='doubtful', why='no survey plot: the rule covers only drains in the revenue records',
                    check_m=DRAINS[kind] + HALF_WIDTH)
    if share < SURE:
        return dict(sure='doubtful', why='two classes of drain run on this plot', check_m=max(DRAINS.values()))
    return dict(sure='good', why='', check_m=DRAINS[kind])


def gaps(city: BaseGeometry, plots: list[BaseGeometry], waters: list[BaseGeometry],
         tanks: list[BaseGeometry]) -> list[dict]:
    """Where "no buffer here" cannot be said: land with no survey plots, and around mapped water with no tank plot. A
    lake's revenue boundary is wider than its water, so the ring is as wide as the water's own radius, and the buffer."""
    bare = city.difference(unary_union([p.buffer(ROAD, quad_segs=1) for p in plots])).buffer(ROAD).intersection(city)
    rows = [dict(reason='no survey plots', acres=None, shape=p) for p in get_parts(bare) if p.area >= GAP_LEAST]
    held = STRtree(tanks)
    for w in waters:
        if not w.intersects(city):
            continue
        out = loose_part(w, [tanks[int(i)] for i in held.query(w, predicate='dwithin', distance=ALONG)])
        if out.area >= LEAST * w.area:
            acres = out.area / ACRE
            rows.append(dict(reason='water with no tank plot', acres=round(acres, 3),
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


def lake_row(shape: BaseGeometry, parts: list[dict]) -> dict:
    acres = round(shape.area / ACRE, 4)
    return dict(lake=min(p['id'] for p in parts), acres=acres, measured_buffer_m=lake_buffer(acres),
                plots=len(parts), villages=len({p['lgd'] for p in parts}),
                survey_numbers=', '.join(sorted({f"{p['lgd']}:{p['sno']}" for p in parts if p['sno']})), shape=shape)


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
    maps = sorted(SOURCE.glob('*.kml'))
    stamp = hashlib.sha256(json.dumps([(p.name, p.stat().st_size) for p in (plots, wet, *maps)])
                           .encode() + Path(__file__).read_bytes()).hexdigest()
    done = WORK / 'stamp.txt'
    if done.exists() and done.read_text() == stamp:
        print('up to date')
        return
    if len(maps) != 1:
        raise SystemExit(f'one drains map (.kml) is needed in {SOURCE}, found {len(maps)}')
    lines = read_drain_map(q, maps[0])
    print('drain lines', dict(Counter(k for k, _ in lines)), flush=True)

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
            lakes.append(lake_row(shape, parts))
    waters = [area_of(wkb.loads(bytes(g))) for g, in q.execute(f"""select
        ST_AsWKB(ST_Transform(ST_GeomFromWKB(ST_AsWKB(geometry)), 'EPSG:4326', 'EPSG:32643', true))
        from read_parquet('{wet}')""").fetchall()]
    settle(lakes, waters)
    write(q, 'lakes', lakes)
    write(q, 'lake_buffers', [{**r, 'shape': ring(r['shape'], r['buffer_m'])} for r in lakes if r['buffer_m']])
    print('lakes', len(lakes), dict(sorted(Counter(r['buffer_m'] for r in lakes).items())), '; with a checked sheet',
          sum(bool(r['official_acres']) for r in lakes), 'of', len(SHEETS), flush=True)

    bare = gaps(city, [p['shape'] for ps in kinds.values() for p in ps], waters, [t['shape'] for t in tanks])
    write(q, 'gaps', bare)
    print('gaps', dict(Counter(g['reason'] for g in bare)), '; no plots on',
          round(sum(g['shape'].area for g in bare if g['reason'] == 'no survey plots') / 1e6, 1), 'sq km', flush=True)

    drains = make_drains([s for cat in ('Stream', 'Canal') for s in kinds.get(cat, []) if s['shape'].intersects(city)],
                         lines, [r['shape'] for r in lakes], [r['shape'] for r in kinds.get('River', [])])
    write(q, 'drains', drains)
    write(q, 'drain_buffers', [{**r, 'shape': ring(r['shape'], r['buffer_m'])} for r in drains if r['buffer_m']])
    print('drains', dict(Counter((r['basis'], r['drain_class']) for r in drains)), flush=True)
    for name, made in (('lakes', lakes), ('drains', drains)):
        print(name, dict(Counter(r['sure'] for r in made)), flush=True)
    done.write_text(stamp)


if __name__ == '__main__':
    sys.exit(bake())
