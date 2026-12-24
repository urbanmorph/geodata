"""Lakes and drains (rajakaluve) of Bengaluru Urban with their buffers, from the state's survey plots.

The buffer of a lake is set by its area, from the revenue boundary (Karnataka Act 19 of 2026, section 12(3)). The
buffer of a drain is set by its class, from the drain's edge in the revenue records (UDD 468 MNJ 2025). K-GIS marks
each survey plot as Tank, Stream, River and so on, so both start from those plots, not from water seen by satellite.

  python scripts/bake_bengaluru_buffers.py            # fetch once, then make data/work/bengaluru_buffers/*.parquet

A step whose inputs have not changed is not run again. A draft: nothing is uploaded.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

import duckdb
from shapely import STRtree, get_parts, make_valid, wkb
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'data/work/bengaluru_buffers'
PLOTS = 'https://github.com/ramSeraph/indian_cadastrals/releases/download/karnataka/KGISMAPS_KN_Cadastrals.parquet'
VERSION = 1
ACRE = 4046.8564224
AROUND = (77.32, 12.65, 77.86, 13.25)   # Bengaluru Urban and a little more, so a lake on its edge is whole
GAP = 5                                  # metres: village maps do not meet exactly
LIMITS = ((0.05, 0), (0.10, 1), (1, 3), (10, 6), (25, 12), (100, 24))   # acres, metres; above the last: 30
GUNTA_LIMITS = ((0.125, 0), (0.25, 1))   # the first two if "0.05" and "0.10" mean 5 and 10 guntas
DRAINS = {'primary': 15, 'secondary': 10, 'tertiary': 5}


def lake_buffer(acres: float, limits: tuple = LIMITS) -> int:
    return next((m for limit, m in limits if acres <= limit), 30)


def unit_unclear(acres: float) -> bool:
    """The Act's table is "in acre/gunta": the two readings differ only for the smallest tanks."""
    return lake_buffer(acres) != lake_buffer(acres, GUNTA_LIMITS + LIMITS[2:])


def near_limit(acres: float, error: float = 0.1) -> bool:
    return lake_buffer(acres * (1 - error)) != lake_buffer(acres * (1 + error))


def join_plots(plots: list[BaseGeometry], gap: float = GAP) -> list[list[int]]:
    """The plots that meet, or nearly, as groups of their positions."""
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


def district(q: duckdb.DuckDBPyConnection) -> bytes:
    layers = json.loads((ROOT / 'web/public/catalog.json').read_text())
    text = json.dumps(next(x for x in layers['layers'] if x['id'] == 'lgd_districts'))
    url = next(part for part in text.split('"') if part.endswith('.parquet') and part.startswith('https'))
    row = q.execute(f"""select ST_AsWKB(ST_Transform(ST_GeomFromWKB(ST_AsWKB(geometry)), 'EPSG:4326', 'EPSG:32643', true))
        from read_parquet('{url}') where dist_lgd = 525""").fetchone()
    if row is None:
        raise SystemExit('Bengaluru Urban (LGD 525) is not in lgd_districts')
    return bytes(row[0])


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


def bake() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    q = connect()
    plots = fetch(q)
    print('plots ready', plots.stat().st_size // 10**6, 'MB', flush=True)
    stamp = hashlib.sha256(json.dumps([VERSION, LIMITS, GAP, plots.stat().st_size]).encode()
                           + Path(__file__).read_bytes()).hexdigest()
    done = WORK / 'stamp.txt'
    if done.exists() and done.read_text() == stamp:
        print('up to date')
        return
    city = area_of(wkb.loads(district(q)))
    rows = q.execute(f"""select cat, id, lgd, lbl, sno, kharab,
        ST_AsWKB(ST_Transform(ST_GeomFromWKB(ST_AsWKB(geometry)), 'EPSG:4326', 'EPSG:32643', true)) from read_parquet('{plots}')
        where cat in ('Tank', 'Stream', 'Canal', 'River')""").fetchall()
    kinds: dict[str, list[dict]] = {}
    for cat, id_, lgd, lbl, sno, kharab, g in rows:
        kinds.setdefault(cat, []).append(dict(id=id_, lgd=lgd, label=lbl or '', sno=sno, kharab=kharab or '',
                                              shape=area_of(wkb.loads(bytes(g)))))
    print({k: len(v) for k, v in kinds.items()}, flush=True)

    tanks = kinds['Tank']
    lakes = []
    for group in join_plots([t['shape'] for t in tanks]):
        parts = [tanks[i] for i in group]
        shape = area_of(lake_of([p['shape'] for p in parts]))
        if not shape.intersects(city):
            continue
        acres = shape.area / ACRE
        lakes.append(dict(
            lake=min(p['id'] for p in parts), acres=round(acres, 3), buffer_m=lake_buffer(acres),
            plots=len(parts), villages=len({p['lgd'] for p in parts}),
            survey_numbers=', '.join(sorted({f"{p['lgd']}:{p['sno']}" for p in parts if p['sno']})),
            near_limit=near_limit(acres), unit_unclear=unit_unclear(acres), shape=shape))
    write(q, 'lakes', lakes)
    write(q, 'lake_buffers', [{**r, 'shape': ring(r['shape'], r['buffer_m'])} for r in lakes if r['buffer_m']])
    print('lakes', len(lakes), dict(sorted(Counter(r['buffer_m'] for r in lakes).items())), flush=True)

    shapes = [r['shape'] for r in lakes]
    rivers = [r['shape'] for r in kinds.get('River', [])]
    drains = []
    for cat in ('Stream', 'Canal'):
        for s in kinds.get(cat, []):
            if s['shape'].intersects(city):
                met = lakes_met(s['shape'], shapes)
                drains.append(dict(
                    drain=s['id'], kind=cat, village_lgd=s['lgd'], lakes_met=len(met),
                    meets_river=bool(lakes_met(s['shape'], rivers)), acres=round(s['shape'].area / ACRE, 3),
                    mean_width_m=round(2 * s['shape'].area / s['shape'].length, 1), shape=s['shape']))
    write(q, 'drains', drains)
    print('drain plots', len(drains), flush=True)
    done.write_text(stamp)


if __name__ == '__main__':
    sys.exit(bake())
