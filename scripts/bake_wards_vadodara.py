#!/usr/bin/env python3
"""
Bake wards_vadodara from the Vadodara Municipal Corporation's own map of its 19 election wards ("New Administrative
Ward - 19"). Replaces the DataMeet layer (the 12 administrative wards the city had before it grew in 2020).

The corporation publishes the map only as a PDF, but the PDF is a drawing, not a picture: the ward lines are there as
lines (layer "02 Adm Ward boundary"), so they are read as drawn, not traced. The drawing carries no coordinates. It is
placed on the ground by one scale, one turn and one shift (no stretching), chosen so that the city's outer edge follows
the village boundaries of our lgd_villages layer, which most of it runs along. The bake refuses a fit that does not.

Added by bharatlas: villages, the LGD villages a ward holds a real part of. The map names no areas.

Steps:
    python3 -u scripts/bake_wards_vadodara.py fetch     # the map PDF and the villages around the city, cached
    python3 -u scripts/bake_wards_vadodara.py bake      # read, place, check, write every format
    python3 -u scripts/bake_wards_vadodara.py upload    # admin/wards-vadodara/, new content-versioned keys
    python3 -u scripts/bake_wards_vadodara.py register  # patch catalog.json's wards_vadodara entry in place

Needs PyMuPDF (pip install pymupdf) for `bake`. Idempotent: fetch keeps what it has (delete the work folder to fetch
afresh), bake rewrites the same files, upload skips unchanged files, register writes the same entry.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from shapely import from_wkb
from shapely.geometry import LineString, Point, mapping
from shapely.ops import polygonize, transform, unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from bake_lgd_districts import EXT  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
LAYER = BASENAME = 'wards_vadodara'
WORK = pipeline.work_dir(LAYER, 'WARDS_VADODARA_WORK')
R2_PREFIX = 'admin/wards-vadodara'
MAP_URL = 'https://vmc.gov.in/pdf/2022/new%20Election%202022.pdf'
WARD_LINES = '02 Adm Ward boundary'      # the PDF layer that holds the ward outlines
WARDS = list(range(1, 20))
TILE_FIELDS = ['ward_no', 'villages']
# Owner, 2026-12-06: data taken straight from a government source is CC BY 4.0, crediting the source.
LICENCE = 'CC-BY-4.0'
AROUND = (73.03, 22.15, 73.33, 22.45)    # the villages the city's edge is compared with
LON0, LAT0 = 73.2, 22.3                  # centre of the local grid
# Where the fit starts: metres per PDF point (the drawing is close to 1:27,000) and the city's centre.
START_SCALE = 9.5
START_CENTRE = (73.19, 22.305)
NEAR_M = (400, 200, 120, 80, 50, 40)     # edge points further than this from a village line are left out, in turn
MEDIAN_MAX_M, WITHIN_50_MIN = 35, 0.75   # a fit worse than this is refused
VILLAGE_PART, WARD_PART = 0.1, 0.05      # a ward lists a village if it holds this share of it, or is this share made of it


# ── reading the drawing ──────────────────────────────────────────────────────

def curve(p0, p1, p2, p3, n: int = 8) -> list[tuple[float, float]]:
    """A Bezier curve of the drawing as `n` points."""
    t = np.linspace(0, 1, n)[:, None]
    p = [np.array(tuple(q), float) for q in (p0, p1, p2, p3)]
    pts = (1 - t) ** 3 * p[0] + 3 * (1 - t) ** 2 * t * p[1] + 3 * (1 - t) * t ** 2 * p[2] + t ** 3 * p[3]
    return [tuple(q) for q in pts]


def read_map(pdf: Path) -> tuple[list[LineString], list[tuple[str, Point]]]:
    """The ward lines and the WARD labels of the map PDF, y pointing up."""
    import fitz
    page = fitz.open(pdf)[0]
    lines = []
    for d in page.get_drawings():
        if d.get('layer') != WARD_LINES or d['type'] != 's':
            continue
        for item in d['items']:
            pts = curve(*item[1:5]) if item[0] == 'c' else [tuple(item[1]), tuple(item[2])] if item[0] == 'l' else []
            if len(set(pts)) > 1:
                lines.append(LineString([(x, -y) for x, y in pts]))
    labels = []
    for block in page.get_text('dict')['blocks']:
        for line in block.get('lines', []):
            text = ' '.join(''.join(s['text'] for s in line['spans']).split())
            if text.upper().startswith('WARD'):
                x0, y0, x1, y1 = line['bbox']
                labels.append((text, Point((x0 + x1) / 2, -(y0 + y1) / 2)))
    return lines, labels


def wards_from_lines(lines: list, labels: list) -> dict:
    """{ward number: shape}: the closed shape each label stands in; wards 1 to 19 once each, or refused."""
    shapes = list(polygonize(unary_union(lines)))
    out = {}
    for text, at in labels:
        no = re.search(r'\d+', text)
        inside = [s for s in shapes if s.contains(at)]
        if no and inside:
            out[int(no[0])] = inside[0]
    if sorted(out) != WARDS:
        raise ValueError(f'wards {sorted(out)}, not 1 to 19')
    if len({s.wkb for s in out.values()}) != len(out):
        raise ValueError('two ward labels stand in the same shape')
    return out


# ── placing it on the ground ─────────────────────────────────────────────────

EARTH = 6371008.8 * np.cos(np.radians(LAT0))


def _north(lat):
    return np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def to_metres(lon, lat, z=None):
    """Longitude and latitude to metres on a Mercator grid true at the city (keeps shapes; off by under 0.1%)."""
    return EARTH * np.radians(np.asarray(lon) - LON0), EARTH * (_north(np.asarray(lat)) - _north(LAT0))


def to_lonlat(x, y, z=None):
    return (LON0 + np.degrees(np.asarray(x) / EARTH),
            np.degrees(2 * np.arctan(np.exp(np.asarray(y) / EARTH + _north(LAT0))) - np.pi / 2))


def place(pts: np.ndarray, k: complex, shift: complex) -> np.ndarray:
    """Points of the drawing on the ground: k holds the scale and the turn."""
    z = k * (pts[:, 0] + 1j * pts[:, 1]) + shift
    return np.c_[z.real, z.imag]


def best_place(page: np.ndarray, ground: np.ndarray) -> tuple[complex, complex]:
    """The scale, turn and shift that bring paired points closest (least squares)."""
    p, g = page @ [1, 1j], ground @ [1, 1j]
    a, c = p - p.mean(), g - g.mean()
    k = (a.conj() * c).sum() / (abs(a) ** 2).sum()
    return k, g.mean() - k * p.mean()


def fit(edge: np.ndarray, ground: np.ndarray, k: complex, shift: complex) -> tuple[complex, complex, np.ndarray]:
    """Bring the drawing's outer edge onto the nearest village lines, step by step, leaving out the parts of the
    edge that follow none (it runs along roads in places). Returns the place and each edge point's distance in m."""
    tree = cKDTree(ground)
    for near in NEAR_M:
        for _ in range(60):
            d, i = tree.query(place(edge, k, shift))
            use = d < near
            if use.mean() < 0.3:         # too far off yet for this distance: take the nearest half
                use = d <= np.median(d)
            k2, shift2 = best_place(edge[use], ground[i[use]])
            done = abs(k2 - k) < 1e-7 and abs(shift2 - shift) < 1e-3
            k, shift = k2, shift2
            if done:
                break
    return k, shift, tree.query(place(edge, k, shift))[0]


def check_fit(d: np.ndarray) -> dict:
    out = {'median_m': round(float(np.median(d))), 'p90_m': round(float(np.quantile(d, 0.9))),
           'max_m': round(float(d.max())), 'within_50_m': round(float((d < 50).mean()), 2)}
    if out['median_m'] > MEDIAN_MAX_M or out['within_50_m'] < WITHIN_50_MIN:
        raise ValueError(f'the city edge does not follow the village lines: {out}')
    return out


def along(line, step: float) -> np.ndarray:
    return np.array([line.interpolate(s).coords[0] for s in np.arange(0, line.length, step)])


def on_the_ground(wards: dict, villages: list) -> tuple[dict, dict]:
    """The wards in metres on the local grid, and how well the city's edge follows the village lines."""
    city = max(getattr(u := unary_union(list(wards.values())), 'geoms', [u]), key=lambda g: g.area)
    ground = np.concatenate([along(v.boundary, 20) for _, v in villages])
    k = complex(START_SCALE, 0)
    centre = complex(*(float(v) for v in to_metres(*START_CENTRE)))
    k, shift, d = fit(along(city.exterior, 2), ground, k, centre - k * complex(*city.centroid.coords[0]))

    def move(x, y, z=None):
        return tuple(place(np.c_[np.atleast_1d(x), np.atleast_1d(y)], k, shift).T)
    turn = float(np.degrees(np.angle(k)))
    return {n: transform(move, w) for n, w in wards.items()}, {**check_fit(d), 'm_per_point': round(float(abs(k)), 4),
                                                               'turn_degrees': round(turn, 3)}


def villages_of(wards: dict, villages: list) -> dict[int, list[str]]:
    """{ward: the villages it holds a real part of, the largest part first}."""
    out = {}
    for no, w in wards.items():
        parts = [(w.intersection(v).area, v.area, name) for name, v in villages if name and w.intersects(v)]
        out[no] = [name for a, whole, name in sorted(parts, key=lambda p: -p[0])
                   if a > VILLAGE_PART * whole or a > WARD_PART * w.area]
    return out


def features(wards: dict, villages: dict) -> list[dict]:
    return [{'type': 'Feature', 'properties': {'ward_no': n, 'villages': ', '.join(villages.get(n, [])) or None},
             'geometry': mapping(transform(to_lonlat, wards[n]))} for n in sorted(wards)]


# ── steps ────────────────────────────────────────────────────────────────────

def fetch() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    pipeline.download(MAP_URL, WORK / 'map.pdf')
    near = WORK / 'villages.parquet'
    if not near.exists():
        url = next(x for x in json.loads(CATALOG.read_text())['layers'] if x['id'] == 'lgd_villages')['parquet']['url']
        x0, y0, x1, y1 = AROUND
        con = pipeline.make_con()
        con.execute('INSTALL httpfs; LOAD httpfs')
        tmp = near.with_suffix('.tmp')
        con.execute(f"COPY (SELECT vilnam_soi AS name, ST_AsWKB(geometry) AS wkb FROM '{url}' WHERE xmax > {x0} "
                    f"AND xmin < {x1} AND ymax > {y0} AND ymin < {y1}) TO '{tmp}' (FORMAT PARQUET)")
        tmp.replace(near)
    pipeline.log('fetch done')


def bake() -> dict:
    con = pipeline.make_con()
    villages = [(name, transform(to_metres, from_wkb(bytes(wkb))).buffer(0)) for name, wkb in
                con.execute(f"SELECT name, wkb FROM '{WORK / 'villages.parquet'}' ORDER BY name, md5(wkb)").fetchall()]
    wards, how = on_the_ground(wards_from_lines(*read_map(WORK / 'map.pdf')), villages)
    pipeline.log(f'placed: {how}')
    feats = features(wards, villages_of(wards, villages))
    out = WORK / 'out'
    out.mkdir(parents=True, exist_ok=True)
    src = out / 'features.geojson'
    src.write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}))
    joined = out / 'joined.parquet'
    con.execute(f"COPY (SELECT * EXCLUDE (geom, OGC_FID), geom AS geometry FROM ST_Read('{src}')) "
                f"TO '{joined}' (FORMAT PARQUET)")
    path = pipeline.layer_paths(out, BASENAME, EXT)
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con)
    import bake_formats
    files = bake_formats.write_all_formats(con, path, LAYER, prop_cols, TILE_FIELDS, max_zoom=12)
    fetched = (WORK / 'map.pdf').stat().st_mtime
    summary = {'rows': len(feats), 'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(fetched)),
               'fit': how, **files}
    pipeline.write_json(out / 'summary.json', summary)
    return summary


def upload() -> None:
    out = WORK / 'out'
    names = pipeline.upload_layer(out, BASENAME, EXT, R2_PREFIX)
    if names != json.loads((out / 'summary.json').read_text())['names']:
        raise RuntimeError('uploaded names differ from the bake summary')
    pipeline.log(f'uploaded {names}')


def notes(how: dict) -> str:
    return ("Vadodara's 19 election wards, from the Vadodara Municipal Corporation's own ward map (published 2022). They "
            "follow the State Election Commission's order of October 2020, after villages including Bhayli, Sevasi, Bil, "
            'Vemali, Karodiya, Undera and Vadadla joined the city. The areas in the polling station lists for the 2026 '
            'city election match these wards. '
            'The map is a PDF without coordinates: bharatlas read its ward lines as drawn and placed them by the '
            f"village boundaries that the city's edge follows. Half of the edge is within {how['median_m']} m of a "
            f"village boundary and nine tenths within {how['p90_m']} m, so near a ward line, check with the corporation. "
            'villages is added by bharatlas: the villages (LGD) that a ward covers a real part of, the largest part '
            'first. Replaces the 12 older administrative wards. Licence: CC BY 4.0, credit Vadodara Municipal '
            'Corporation.')


def level_meta() -> dict:
    return {'label': 'Vadodara (VMC) Wards', 'unit': 'wards',
            'description': "Vadodara Municipal Corporation: the city's 19 election wards.",
            'source_url': MAP_URL, 'source_org': 'Vadodara Municipal Corporation', 'notes': '',
            'seo_title': 'Vadodara Ward Map: 19 wards (VMC)',
            'seo_description': 'Map of all 19 election wards of Vadodara (VMC), with the areas in each. Find your ward, '
                               'and download as GeoJSON, KML or Parquet.'}


def catalog_entry(prev: dict, s: dict) -> dict:
    keep = {k: prev[k] for k in ('id', 'level', 'category', 'provenance', 'tags', 'refresh', 'requested_by',
                                 'supported_by') if k in prev}
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
    return {**keep, 'source': 'Vadodara Municipal Corporation', 'rows': s['rows'], **blocks, 'licence': LICENCE,
            'attribution': {'primary': {'name': 'Vadodara Municipal Corporation', 'url': MAP_URL}, 'publisher': None},
            'fetched_at': s['fetched_at'], 'notes': notes(s['fit']),
            'source_check': {'method': 'manual', 'url': MAP_URL,
                             'reason': 'a map PDF; check again when the city redraws its wards'}}


def register() -> None:
    s = json.loads((WORK / 'out' / 'summary.json').read_text())

    def patch(catalog: dict) -> dict:
        prev = next(x for x in catalog['layers'] if x['id'] == LAYER)
        return pipeline.upsert_as_built(catalog, catalog_entry(prev, s), level_meta(), level=LAYER)

    pipeline.patch_json(CATALOG, patch)
    pipeline.log(f'{LAYER}: catalog entry patched')


if __name__ == '__main__':
    steps = {'fetch': fetch, 'bake': bake, 'upload': upload, 'register': register}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
