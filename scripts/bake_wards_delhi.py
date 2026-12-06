#!/usr/bin/env python3
"""
Bake wards_delhi from Geospatial Delhi Ltd (GSDL, Govt of NCT of Delhi): the 250 Municipal Corporation of Delhi
wards of the 2022 delimitation, as GSDL publishes them on its open map server, plus New Delhi Municipal Council and
Delhi Cantonment Board as single areas (GSDL publishes no current NDMC charges or cantonment wards).

Replaces the DataMeet layer (pre-2022 layout: 272 MCD wards plus NDMC charges and cantonment wards).

Sources (open ArcGIS REST, no login or token):
  wards  https://gsdl.org.in/arcgis/rest/services/MCD/MCD_data/MapServer/5   (Ward_Boundry_2022, 250 features)
  areas  https://gsdl.org.in/arcgis/rest/services/MCD/MCD_data/MapServer/8   (MCD_Zone_Boundry_2022: NDMC, Cantt)

Every field as GSDL publishes it; coordinates lose only their Z and M values (always 0 and empty). Added by
bharatlas: local_body (which corporation or board the area belongs to).

Steps:
    python3 -u scripts/bake_wards_delhi.py fetch     # both layers, one request each, cached
    python3 -u scripts/bake_wards_delhi.py bake      # parquet and every format
    python3 -u scripts/bake_wards_delhi.py upload    # admin/wards-delhi/, new content-versioned keys
    python3 -u scripts/bake_wards_delhi.py register  # patch catalog.json's wards_delhi entry in place

Idempotent: fetch keeps what it has (delete the work folder to fetch afresh), bake rewrites the same files,
upload skips unchanged files, register writes the same entry.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from bake_lgd_districts import EXT, curl  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
WORK = pipeline.work_dir('wards_delhi', 'WARDS_DELHI_WORK')
LAYER = 'wards_delhi'
BASENAME = 'wards_delhi'
R2_PREFIX = 'admin/wards-delhi'
SERVICE = 'https://gsdl.org.in/arcgis/rest/services/MCD/MCD_data/MapServer'
WARDS, AREAS = f'{SERVICE}/5', f'{SERVICE}/8'
MCD = 'Municipal Corporation of Delhi'
BODIES = {'NEW DELHI': 'New Delhi Municipal Council', 'DELHI CANTT': 'Delhi Cantonment Board'}
TILE_FIELDS = ['Ward_No', 'WardName', 'Zone2022', 'AC_No', 'AC_Name', 'local_body']
# Owner, 2026-12-06: data taken straight from a government source is CC BY 4.0, crediting the source.
LICENCE = 'CC-BY-4.0'


def flat(coords):
    """Coordinates without their Z and M values."""
    return [flat(c) for c in coords] if isinstance(coords[0], list) else list(coords[:2])


def feature(props: dict, geometry: dict) -> dict:
    return {'type': 'Feature', 'properties': props,
            'geometry': {'type': geometry['type'], 'coordinates': flat(geometry['coordinates'])}}


def layer_features(wards: list[dict], areas: list[dict]) -> list[dict]:
    """The 250 wards in ward order, then NDMC and Delhi Cantonment from the areas layer; every ward 1 to 250
    exactly once, and both areas present, or refused."""
    nos = [f['properties']['Ward_No'] for f in wards]
    twice = sorted({n for n in nos if nos.count(n) > 1})
    if twice:
        raise ValueError(f'wards drawn twice: {twice}')
    if sorted(nos) != list(range(1, 251)):
        raise ValueError(f'{len(nos)} wards, not 1 to 250')
    out = [feature({**f['properties'], 'local_body': MCD}, f['geometry'])
           for f in sorted(wards, key=lambda f: f['properties']['Ward_No'])]
    columns = list(out[0]['properties'])
    for name, body in BODIES.items():
        a = [f for f in areas if f['properties'].get('Zone_2022') == name]
        if len(a) != 1:
            raise ValueError(f'{len(a)} {name} areas in the zones layer, not 1')
        props = dict.fromkeys(columns)
        props.update({'Zone2022': name, 'local_body': body})
        out.append(feature(props, a[0]['geometry']))
    return out


# ── steps ────────────────────────────────────────────────────────────────────

def fetch() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    for name, url in (('wards', WARDS), ('areas', AREAS)):
        dest = WORK / f'{name}.geojson'
        if dest.exists():
            continue
        q = urllib.parse.urlencode({'where': '1=1', 'outFields': '*', 'outSR': '4326', 'f': 'geojson'})
        d = json.loads(curl(f'{url}/query?{q}'))
        if d.get('exceededTransferLimit'):
            raise RuntimeError(f'{name}: the server cut the answer short')
        tmp = dest.with_suffix('.tmp')
        tmp.write_text(json.dumps(d))
        tmp.replace(dest)
        pipeline.log(f'{name}: {len(d["features"])} features')
    pipeline.log('fetch done')


def bake() -> dict:
    wards = json.loads((WORK / 'wards.geojson').read_text())['features']
    areas = json.loads((WORK / 'areas.geojson').read_text())['features']
    feats = layer_features(wards, areas)
    out = WORK / 'out'
    out.mkdir(parents=True, exist_ok=True)
    src = out / 'features.geojson'
    src.write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}))
    con = pipeline.make_con()
    joined = out / 'joined.parquet'
    con.execute(f"COPY (SELECT * EXCLUDE (geom, OGC_FID), geom AS geometry FROM ST_Read('{src}')) "
                f"TO '{joined}' (FORMAT PARQUET)")
    path = pipeline.layer_paths(out, BASENAME, EXT)
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con)
    import bake_formats
    files = bake_formats.write_all_formats(con, path, LAYER, prop_cols, TILE_FIELDS, max_zoom=12)
    fetched = (WORK / 'wards.geojson').stat().st_mtime
    summary = {'rows': len(feats), 'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(fetched)),
               **files}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k != 'sizes'}, indent=2))
    return summary


def upload() -> None:
    out = WORK / 'out'
    names = pipeline.upload_layer(out, BASENAME, EXT, R2_PREFIX)
    if names != json.loads((out / 'summary.json').read_text())['names']:
        raise RuntimeError('uploaded names differ from the bake summary')
    pipeline.log(f'uploaded {names}')


NOTES = ("Delhi's 250 Municipal Corporation of Delhi wards from the 2022 delimitation (in force since the December "
         "2022 MCD election), as Geospatial Delhi Ltd (GSDL, Govt of NCT of Delhi) publishes them: ward number and "
         "name, zone, assembly constituency, and the population GSDL gives. New Delhi Municipal Council (NDMC) and "
         "Delhi Cantonment Board are shown as one area each: GSDL publishes no current boundaries for NDMC's charges "
         "or the Cantonment's wards. Replaces the older layout (272 MCD wards before the 2022 delimitation). Delhi's "
         "13 districts of December 2025 are defined twice, by revenue villages and by MCD wards; the districts layer "
         "shows NIC's lines, which do not always follow ward boundaries, so a ward can cross a district line there. "
         "Licence: CC BY 4.0, credit GSDL; local_body is added by bharatlas (CC0).")


def level_meta() -> dict:
    """The ward level's card and search text (catalog.json level_meta), replacing DataMeet's 290-ward text."""
    return {'label': 'Delhi Wards (2022)', 'unit': 'wards',
            'description': 'Municipal Corporation of Delhi: 250 wards from the 2022 delimitation, with NDMC and Delhi '
                           'Cantonment as one area each.',
            'source_url': WARDS, 'source_org': 'Geospatial Delhi Ltd (GSDL), Govt of NCT of Delhi', 'notes': '',
            'seo_title': 'Delhi Ward Map: 250 MCD wards (2022)',
            'seo_description': 'Map of all 250 Delhi MCD wards (2022 delimitation) with NDMC and Cantonment. View '
                               'ward boundaries and names; download as GeoJSON, KML or Parquet.'}


def catalog_entry(prev: dict, s: dict) -> dict:
    keep = {k: prev[k] for k in ('id', 'level', 'category', 'provenance', 'tags', 'refresh', 'requested_by',
                                 'supported_by') if k in prev}
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
    return {**keep, 'source': 'GSDL', 'rows': s['rows'], **blocks, 'licence': LICENCE,
            'attribution': {'primary': {'name': 'Geospatial Delhi Ltd (GSDL), Govt of NCT of Delhi', 'url': WARDS},
                            'publisher': None},
            'fetched_at': s['fetched_at'], 'notes': NOTES,
            'source_check': {'method': 'manual', 'url': WARDS,
                             'reason': 'an ArcGIS map service with no change date; re-fetch and compare'}}


def register() -> None:
    s = json.loads((WORK / 'out' / 'summary.json').read_text())
    catalog = json.loads(CATALOG.read_text())
    i = next(n for n, x in enumerate(catalog['layers']) if x['id'] == LAYER)
    catalog['layers'][i] = pipeline.licence_labelled(catalog_entry(catalog['layers'][i], s))
    catalog['level_meta'][LAYER] = level_meta()
    pipeline.write_json(CATALOG, catalog)
    pipeline.log(f'{LAYER}: catalog entry patched')


if __name__ == '__main__':
    steps = {'fetch': fetch, 'bake': bake, 'upload': upload, 'register': register}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
