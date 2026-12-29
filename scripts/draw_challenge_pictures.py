#!/usr/bin/env python3
"""Draw the six map pictures on /challenge from our own layers: orange and green show the answer to each question.

    python3 -u scripts/draw_challenge_pictures.py [folder]   # the fetched areas are kept there and used again

Writes web/public/challenge-media/<name>.<md5>.webp. The words beside each are in web/scripts/challenge-page.mjs.
"""
import glob
import hashlib
import io
import json
import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import duckdb
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = f'{ROOT}/web/public/challenge-media'

D = (sys.argv[1] if len(sys.argv) > 1 else '/tmp/challenge-pictures').rstrip('/') + '/'
LAYERS = {lyr['id']: lyr for lyr in json.load(open(f'{ROOT}/catalog.json'))['layers']}


def fetch(name, sql, layer):
    """One small area of a layer, kept as a local file."""
    path, url = f'{D}{name}.parquet', LAYERS[layer]['parquet']['url']
    done = f'{path}.{hashlib.md5((url + sql).encode()).hexdigest()[:8]}'  # a refreshed layer has a new address
    if os.path.exists(path) and os.path.exists(done):
        return
    con = duckdb.connect()
    con.execute('INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs')
    con.execute(f"COPY ({sql.format(t=repr(url))}) TO '{path}.part' (FORMAT parquet)")
    os.replace(f'{path}.part', path)
    open(done, 'w').close()
    print('fetched', name, flush=True)


def box(w, s, e, n):
    return f'xmax >= {w} and xmin <= {e} and ymax >= {s} and ymin <= {n}'


P = '(xmin + xmax) / 2 x, (ymin + ymax) / 2 y'
G = 'ST_AsWKB(geometry) g'
TRIBAL, PARKS = box(84.9, 21.9, 86.9, 24.0), box(78.8, 21.3, 81.4, 23.0)
JOBS = [
    ('tanks', f'select {P}, ref_water_body_in_use_id_name u from {{t}} where {box(77.8, 12.75, 78.6, 13.45)}',
     'wbc1_water_bodies'),
    ('wells', f'select {P}, premonsoon_trend_m_per_yr v from {{t}} where v is not null and {box(74, 11.5, 79, 18.6)}',
     'wris_groundwater_levels'),
    ('quality', f'select {P}, "F (mg/L)" f, location_check l from {{t}} where {box(77, 15.7, 81.5, 20)}', 'gw_quality_cgwb_2023'),
    ('soil', f'select {P}, OC from {{t}} where {box(77.2, 14.9, 79.4, 16.3)}', 'slusi_soil_health'),
    ('sched', f'select {G} from {{t}} where {TRIBAL}', 'scheduled_areas_fifth'),
    ('dajgua', f'select {G} from {{t}} where {TRIBAL}', 'dajgua_villages'),
    ('parks', f'select {G} from {{t}} where {PARKS}', 'gs_wildlife'),
    ('vill', f'select {P} from {{t}} where {PARKS}', 'lgd_villages'),
    ('states', f'select {G} from {{t}}', 'lgd_states'),
    ('dist', f'select {G} from {{t}} where {box(74, 11.5, 87, 24.2)}', 'lgd_districts'),
]
os.makedirs(D, exist_ok=True)
os.makedirs(OUT, exist_ok=True)
with ThreadPoolExecutor(5) as pool:
    list(pool.map(lambda j: fetch(*j), JOBS))
c = duckdb.connect()
c.execute('LOAD spatial')
W, H, K = 720, 480, 3  # drawn K times larger, then made smaller, so that edges are smooth
GROUND, LINE, EDGE, GREY, PALE = '#EEF3EC', '#B9C4BE', '#0B1B3F', '#8A97A0', '#A9D3BB'
ORANGE, GREEN = '#F28C28', '#12804A'


def rows(sql):
    return c.execute(sql).fetchall()


def rings(g):
    """The outer ring of each polygon in a GeoJSON geometry."""
    if g['type'] == 'GeometryCollection':
        return [r for x in g['geometries'] for r in rings(x)]
    parts = {'Polygon': [g.get('coordinates')], 'MultiPolygon': g.get('coordinates')}.get(g['type'], [])
    return [part[0] for part in parts]


class Pic:
    def __init__(self, cx, cy, span):
        """A picture centred on cx, cy that covers `span` degrees of latitude."""
        self.cx, self.cy, self.ky = cx, cy, H * K / span
        self.kx = self.ky * math.cos(math.radians(cy))
        self.im = Image.new('RGB', (W * K, H * K), GROUND)
        self.d = ImageDraw.Draw(self.im)

    def at(self, x, y):
        return W * K / 2 + (x - self.cx) * self.kx, H * K / 2 - (y - self.cy) * self.ky

    def poly(self, file, fill=None, line=None, w=1.2):
        for (g,) in rows(f"select ST_AsGeoJSON(ST_GeomFromWKB(g)) from '{D}{file}.parquet'"):
            for ring in rings(json.loads(g)):
                pts = [self.at(*q[:2]) for q in ring]
                if fill and len(pts) > 2:
                    self.d.polygon(pts, fill=fill)
                if line:
                    self.d.line(pts, fill=line, width=int(w * K), joint='curve')

    def dots(self, sql, colour, r):
        pts = [self.at(*q) for q in rows(sql)]
        for a, b in pts:
            for q, col in ((r * K + K * .7, '#FFFFFF'), (r * K, colour)):
                self.d.ellipse((a - q, b - q, a + q, b + q), fill=col)

    def save(self, name):
        b = io.BytesIO()
        self.im.resize((W, H), Image.LANCZOS).save(b, 'WEBP', quality=72, method=6)
        for old in glob.glob(f'{OUT}/{name}.*.webp'):
            os.remove(old)
        with open(f'{OUT}/{name}.{hashlib.md5(b.getvalue()).hexdigest()[:8]}.webp', 'wb') as f:
            f.write(b.getvalue())
        print(name, len(b.getvalue()) // 1024, 'KB', flush=True)


def dots_picture(name, view, borders, groups):
    """`groups`: (condition, colour, radius) over the rows of the area of the same name."""
    p = Pic(*view)
    p.poly(borders, line=LINE)
    for where, colour, r in groups:
        p.dots(f"select x, y from '{D}{name}.parquet' where {where}", colour, r)
    p.save(name)


dots_picture('tanks', (78.2, 13.1, .5), 'dist', [("u = 'Yes'", GREEN, 3.4), ("u = 'No'", ORANGE, 3.4)])
# The trend is of depth below ground, so more than zero means the water is getting deeper.
dots_picture('wells', (76.5, 14.9, 3.15), 'states', [('abs(v) <= .1', GREY, 2.4), ('v < -.1', GREEN, 3), ('v > .1', ORANGE, 3)])
# 1.5 mg/L of fluoride is the most that the Indian drinking water standard allows (IS 10500).
FL = "l like 'ok%' and try_cast(f as double)"
dots_picture('quality', (79.25, 17.8, 2.8), 'states', [(f'{FL} <= 1.5', GREEN, 2.8), (f'{FL} > 1.5', ORANGE, 3.4)])
# Below 0.5 % organic carbon is "low" on the Soil Health Card.
OC = 'try_cast(OC as double)'
dots_picture('soil', (78.3, 15.6, 1.3), 'dist', [(f'{OC} >= .5', GREEN, 1.7), (f'{OC} > 0 and {OC} < .5', ORANGE, 1.7)])

p = Pic(85.9, 22.9, 1.2)
p.poly('sched', fill=PALE)
p.poly('dajgua', fill=ORANGE)
p.poly('dist', line=EDGE, w=.8)
p.save('sched')

p = Pic(80.1, 22.15, 1.55)
p.poly('parks', fill=GREEN)
p.poly('dist', line=LINE)
c.execute('SET geometry_always_xy = true')
c.execute(f"""create table v as select v.x, v.y, exists(select 1 from '{D}parks.parquet' k where
    ST_Distance(ST_GeomFromWKB(k.g), ST_Point(v.x, v.y)) <= .047) near from '{D}vill.parquet' v""")
p.dots('select x, y from v where not near', GREY, 1)
p.dots('select x, y from v where near', ORANGE, 2)  # .047 degrees is about 5 km here
p.save('parks')
