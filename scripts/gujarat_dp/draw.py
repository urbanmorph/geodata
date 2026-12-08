"""DP seats drawn as the union of their villages' LGD polygons, and a PNG preview beside the order's own map.

A seat is drawn from its villages matched exact, close, alias or weak; duplicate, other_taluka and unmatched
villages are left out (they are in issues.csv). A village the order splits between seats is drawn whole in each,
and the seats sharing it say so (shares_a_village)."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

DRAWN = ('exact', 'close', 'alias', 'weak')
PALETTE = ['#4e79a7', '#f28e2b', '#59a14f', '#e15759', '#76b7b2', '#edc948', '#b07aa1', '#ff9da7', '#9c755f',
           '#bab0ac', '#86bcb6', '#d37295']


def colour(n: int) -> str:
    return PALETTE[(n * 5) % len(PALETTE)]


def seat_villages(rows: list[dict]) -> dict[int, dict]:
    """DP no -> {'codes': drawn village codes in print order, 'listed': villages the order lists,
    'shares_a_village': a drawn village is also in another seat}."""
    out: dict[int, dict] = {}
    for r in rows:
        if r['dp_no'] in ('', None):
            continue
        s = out.setdefault(int(r['dp_no']), {'codes': [], 'listed': 0, 'shares_a_village': False})
        s['listed'] += 1
        if r['lgd_code'] and r['method'] in DRAWN and r['lgd_code'] not in s['codes']:
            s['codes'].append(r['lgd_code'])
    owners: dict[str, set] = {}
    for no, s in out.items():
        for c in s['codes']:
            owners.setdefault(c, set()).add(no)
    for no, s in out.items():
        s['shares_a_village'] = any(len(owners[c]) > 1 for c in s['codes'])
    return out


def seat_features(polygons: Path, rows: list[dict], dps: list[dict]) -> list[dict]:
    """GeoJSON features, one per DP seat with any village drawn."""
    import duckdb
    seats = seat_villages(rows)
    con = duckdb.connect()
    con.execute('LOAD spatial')
    con.execute('CREATE TABLE m(dp INTEGER, code INTEGER)')
    con.executemany('INSERT INTO m VALUES (?, ?)', [(no, int(c)) for no, s in seats.items() for c in s['codes']])
    got = con.execute(f"""
        SELECT m.dp, ST_AsGeoJSON(ST_Union_Agg(ST_MakeValid(v.geometry))), count(DISTINCT m.code),
               ST_X(ST_PointOnSurface(ST_Union_Agg(ST_MakeValid(v.geometry)))),
               ST_Y(ST_PointOnSurface(ST_Union_Agg(ST_MakeValid(v.geometry))))
        FROM m JOIN read_parquet('{polygons}') v ON v.vil_lgd = m.code GROUP BY 1 ORDER BY 1""").fetchall()
    meta = {d['dp_no']: d for d in dps}
    feats = []
    for no, geom, n, x, y in got:
        d = meta.get(no, {})
        s = seats[no]
        feats.append({'type': 'Feature', 'geometry': json.loads(geom), 'properties': {
            'dp_no': no, 'dp_name': d.get('dp_name', ''), 'dp_name_latin': d.get('dp_name_latin', ''),
            'taluka': d.get('taluka', ''), 'reservation': d.get('reservation', ''),
            'population_2011': d.get('population', ''), 'villages_listed': s['listed'], 'villages_drawn': n,
            'villages_without_polygon': len(s['codes']) - n, 'shares_a_village': s['shares_a_village'],
            'label_x': x, 'label_y': y}})
    return feats


def district_outline(polygons: Path, district_lgd_names: list[str]) -> dict | None:
    import duckdb
    con = duckdb.connect()
    con.execute('LOAD spatial')
    names = ','.join("'" + n.replace("'", "''") + "'" for n in district_lgd_names)
    g = con.execute(f"SELECT ST_AsGeoJSON(ST_Union_Agg(ST_MakeValid(geometry))) FROM read_parquet('{polygons}') "
                    f"WHERE dtname_now IN ({names})").fetchone()[0]
    return json.loads(g) if g else None


def _rings(geom: dict) -> list:
    if geom['type'] == 'Polygon':
        return geom['coordinates']
    if geom['type'] == 'MultiPolygon':
        return [r for p in geom['coordinates'] for r in p]
    if geom['type'] == 'GeometryCollection':
        return [r for g in geom['geometries'] for r in _rings(g)]
    return []


def svg(feats: list[dict], title: str = '', label_points: dict | None = None, outline: dict | None = None,
        width: int = 1000, marked: set | None = None) -> str:
    """An SVG map of the seats (equirectangular, x scaled by cos(latitude)), each with its number; marked seats
    (by number) get a red dashed outline."""
    pts = [p for f in feats for ring in _rings(f['geometry']) for p in ring]
    if outline:
        pts += [p for ring in _rings(outline) for p in ring]
    if not pts:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="100"><text x="10" y="50">' \
               f'{title}: nothing drawn</text></svg>'
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    k = math.cos(math.radians((y0 + y1) / 2))
    pad, head = 20, 40
    scale = (width - 2 * pad) / max((x1 - x0) * k, 1e-9)
    height = int((y1 - y0) * scale + 2 * pad + head)

    def xy(p):
        return f'{pad + (p[0] - x0) * k * scale:.1f},{head + pad + (y1 - p[1]) * scale:.1f}'

    def path(geom):
        return ' '.join('M' + ' L'.join(xy(p) for p in ring) + ' Z' for ring in _rings(geom))

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}">', f'<rect width="{width}" height="{height}" fill="white"/>',
           f'<text x="{pad}" y="28" font-family="Helvetica" font-size="20">{title}</text>']
    if outline:
        out.append(f'<path d="{path(outline)}" fill="#eeeeee" stroke="#999999" stroke-width="1" '
                   'fill-rule="evenodd"/>')
    for f in feats:
        no = f['properties']['dp_no']
        out.append(f'<path d="{path(f["geometry"])}" fill="{colour(no)}" fill-opacity="0.85" stroke="white" '
                   'stroke-width="1" fill-rule="evenodd"/>')
    for f in feats:
        if f['properties']['dp_no'] in (marked or ()):
            out.append(f'<path d="{path(f["geometry"])}" fill="none" stroke="#d62728" stroke-width="3" '
                       'stroke-dasharray="6,3"/>')
    for f in feats:
        no = f['properties']['dp_no']
        lp = (label_points or {}).get(no)
        if lp:
            x, y = xy(lp).split(',')
            out.append(f'<text x="{x}" y="{y}" font-family="Helvetica" font-size="13" font-weight="bold" '
                       f'text-anchor="middle" stroke="white" stroke-width="3" paint-order="stroke">{no}</text>')
    out.append('</svg>')
    return '\n'.join(out)


def to_png(svg_text: str, png: Path) -> None:
    src = png.with_suffix('.svg')
    src.write_text(svg_text)
    subprocess.run(['rsvg-convert', '-o', str(png), str(src)], check=True, timeout=300)


def side_by_side(left: Path, right: Path, out: Path, height: int = 1100) -> None:
    subprocess.run(['magick', str(left), str(right), '-resize', f'x{height}', '+append', str(out)], check=True,
                   timeout=300)


def order_map(pdf: Path, page: int, png: Path, width: int = 1000) -> None:
    """The order's own seat map (its last page) as a PNG."""
    prefix = png.with_suffix('')
    subprocess.run(['pdftoppm', '-f', str(page), '-l', str(page), '-png', '-singlefile', '-scale-to-x', str(width),
                    '-scale-to-y', '-1', str(pdf), str(prefix)], check=True, timeout=300)
