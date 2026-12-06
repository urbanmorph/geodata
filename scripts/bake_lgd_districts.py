#!/usr/bin/env python3
"""
Bake lgd_districts from NIC Bharatmaps' current district map: the map LGD's own GIS view draws (checked
2026-12-06: LGD's map of East Delhi and NIC's open layer are the same shape, to the metre).

One feature per district NIC draws, with every field as NIC publishes it (including the two areas it draws
with dist_lgd 0, Mirpur and Muzaffarabad). Each district on LGD's list that NIC does not draw yet (the 2026
Ladakh districts) is a row without geometry, named from LGD, whose `note` says why; NIC's rows have no note.

Sources:
  NIC  https://mapservice.gov.in/gismapservice/rest/services/BharatMapService/Admin_Boundary_District/MapServer/1
       (open: no login, no token), 20 features per request
  LGD  the daily district list, ramSeraph/opendata release lgd-parquet-latest (checked against its sha256)

Steps:
    python3 -u scripts/bake_lgd_districts.py fetch     # NIC pages + the LGD list into the work folder
    python3 -u scripts/bake_lgd_districts.py bake      # the layer's parquet and every download format
    python3 -u scripts/bake_lgd_districts.py upload    # to admin/districts/, new content-versioned keys
    python3 -u scripts/bake_lgd_districts.py register  # patch catalog.json's lgd_districts entry in place

Restartable and idempotent: each NIC page is saved as it arrives (atomically) and never fetched again; a
re-run of fetch refetches nothing, of bake rewrites the same files, of upload skips unchanged files (md5),
of register writes the same entry. Delete the work folder (LGD_DISTRICTS_WORK) to fetch afresh.
Uses curl for NIC: its server leaves out its intermediate certificate, which Python's TLS will not fetch
and curl verifies through the system store.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
WORK = pipeline.work_dir('lgd_districts', 'LGD_DISTRICTS_WORK')
NIC_PAGES = WORK / 'nic'
LGD_DIR = WORK / 'lgd'
OUT = WORK / 'out'
LAYER = 'lgd_districts'
BASENAME = 'LGD_Districts'
R2_PREFIX = 'admin/districts'
EXT = {'parquet': 'parquet', 'geojson': 'geojson', 'kml': 'kml', 'shapefile': 'shp.zip', 'pmtiles': 'pmtiles'}
NIC_LAYER = ('https://mapservice.gov.in/gismapservice/rest/services/BharatMapService/'
             'Admin_Boundary_District/MapServer/1')
LGD_INDEX = 'https://github.com/ramSeraph/opendata/releases/download/lgd-parquet-latest/metadata.json'
USER_AGENT = 'bharatlas-data-check'
# The map's popup and locate fields; every column stays in the parquet and downloads.
TILE_FIELDS = ['dtname', 'stname', 'dist_lgd', 'state_lgd', 'dtcode11', 'stcode11', 'year_stat', 'note']
# Owner, 2026-12-06: data taken straight from a government source (LGD, NIC, GSDL) is published CC BY 4.0, crediting
# the source. LGD's copyright policy allows any use with credit, reproduced accurately and not misleadingly; what
# bharatlas adds (the districts listed without a shape, the notes) is CC0.
LICENCE = 'CC-BY-4.0'
NOT_DRAWN = {
    '37': ("In LGD's list but not drawn: Ladakh's districts created on 27 April 2026 (S.O. 180) are not on "
           "NIC Bharatmaps yet, which still draws Ladakh as Leh and Kargil, as LGD's own map does."),
}
NOT_DRAWN_ANY = "In LGD's list but not drawn: NIC Bharatmaps, whose map LGD shows, does not draw this district yet."


# ── rows ─────────────────────────────────────────────────────────────────────

def layer_features(nic: list[dict], lgd: list[dict]) -> list[dict]:
    """NIC's features as published (plus note: None), then one feature without geometry for each LGD district
    NIC does not draw, in LGD code order. A code NIC draws twice, or one LGD does not list, is refused."""
    listed = {r['district_code']: r for r in lgd}
    seen: set[str] = set()
    out = []
    for f in nic:
        code = str(f['properties']['dist_lgd'])
        if code != '0':
            if code in seen:
                raise ValueError(f'NIC draws district {code} twice')
            if code not in listed:
                raise ValueError(f'NIC draws district {code} ({f["properties"]["dtname"]}), which is not in LGD')
            seen.add(code)
        out.append({'type': 'Feature', 'properties': {**f['properties'], 'note': None}, 'geometry': f['geometry']})
    columns = list(out[0]['properties']) if out else []
    by_state = {str(f['properties']['state_lgd']): f['properties'] for f in nic}
    for code in sorted(set(listed) - seen, key=int):
        r = listed[code]
        state = by_state.get(r['state_code'], {})
        props = dict.fromkeys(columns)
        props.update({'dtname': r['district_name'], 'stname': state.get('stname', r['state_name']),
                      'stcode11': state.get('stcode11'), 'dist_lgd': int(code), 'state_lgd': int(r['state_code']),
                      'note': NOT_DRAWN.get(r['state_code'], NOT_DRAWN_ANY)})
        out.append({'type': 'Feature', 'properties': props, 'geometry': None})
    return out


# ── fetch ────────────────────────────────────────────────────────────────────

def curl(url: str, timeout: int = 300, tries: int = 5) -> bytes:
    for i in range(tries):
        try:
            return pipeline.run(['curl', '-sSfL', '-m', str(timeout), '-A', USER_AGENT, url],
                                timeout=timeout + 30).stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            pipeline.log(f'  retry {i + 1}: {e}')
            time.sleep(5 * (i + 1))
    raise RuntimeError(f'failed after {tries} tries: {url}')


def nic_get(params: dict) -> dict:
    return json.loads(curl(f'{NIC_LAYER}/query?{urllib.parse.urlencode(params)}'))


def pages(ids: list[int], step: int) -> list[list[int]]:
    return [ids[i:i + step] for i in range(0, len(ids), step)]


def fetch_pages(out: Path, ids: list[int], get: Callable[[dict], dict], step: int = 20, pause: float = 2) -> None:
    """Each page of `step` object ids to out/page_<first index>.geojson, unless already there; a page with fewer
    features than ids asked is not saved."""
    out.mkdir(parents=True, exist_ok=True)
    for n, chunk in enumerate(pages(ids, step)):
        p = out / f'page_{n * step:05d}.geojson'
        if p.exists():
            continue
        d = get({'objectIds': ','.join(map(str, chunk)), 'outFields': '*', 'outSR': '4326',
                 'returnGeometry': 'true', 'f': 'geojson'})
        got = len(d.get('features', []))
        if got != len(chunk):
            raise RuntimeError(f'page {n}: NIC returned {got} of {len(chunk)} features')
        tmp = p.with_suffix('.tmp')
        tmp.write_text(json.dumps(d))
        tmp.replace(p)
        pipeline.log(f'  page {n + 1} of {len(pages(ids, step))}')
        time.sleep(pause)


def read_pages(out: Path) -> list[dict]:
    feats = [f for p in sorted(out.glob('page_*.geojson')) for f in json.loads(p.read_text())['features']]
    return sorted(feats, key=lambda f: f['properties']['OBJECTID'])


def fetch() -> None:
    ids_f = NIC_PAGES / 'ids.json'
    if not ids_f.exists():
        NIC_PAGES.mkdir(parents=True, exist_ok=True)
        ids = sorted(nic_get({'where': '1=1', 'returnIdsOnly': 'true', 'f': 'json'})['objectIds'])
        ids_f.write_text(json.dumps(ids))
    ids = json.loads(ids_f.read_text())
    pipeline.log(f'NIC: {len(ids)} features')
    fetch_pages(NIC_PAGES, ids, nic_get)
    lgd_file = LGD_DIR / 'districts.parquet'
    if not lgd_file.exists():
        import hashlib
        meta = json.loads(curl(LGD_INDEX))['datasets']['districts']['daily']
        data = curl(meta['file']['url'])
        if hashlib.sha256(data).hexdigest() != meta['file']['sha256']:
            raise RuntimeError('the LGD district list does not match its sha256')
        LGD_DIR.mkdir(parents=True, exist_ok=True)
        (LGD_DIR / 'meta.json').write_text(json.dumps(meta))
        tmp = lgd_file.with_suffix('.tmp')
        tmp.write_bytes(data)
        tmp.replace(lgd_file)
    pipeline.log('fetch done')


# ── bake ─────────────────────────────────────────────────────────────────────

def lgd_rows(con) -> list[dict]:
    cur = con.execute(f"SELECT * FROM '{LGD_DIR / 'districts.parquet'}'")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def bake() -> dict:
    con = pipeline.make_con()
    nic = read_pages(NIC_PAGES)
    lgd = lgd_rows(con)
    feats = layer_features(nic, lgd)
    OUT.mkdir(parents=True, exist_ok=True)
    src = OUT / 'features.geojson'
    src.write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}))
    joined = OUT / 'joined.parquet'
    con.execute(f"COPY (SELECT * EXCLUDE (geom, OGC_FID), geom AS geometry FROM ST_Read('{src}')) "
                f"TO '{joined}' (FORMAT PARQUET)")
    path = pipeline.layer_paths(OUT, BASENAME, EXT)
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'])
    import bake_formats
    files = bake_formats.write_all_formats(con, path, LAYER, prop_cols, TILE_FIELDS)
    meta = json.loads((LGD_DIR / 'meta.json').read_text())
    not_drawn = [f['properties']['dtname'] for f in feats if f['geometry'] is None]
    fetched = (NIC_PAGES / 'ids.json').stat().st_mtime
    summary = {'rows': len(feats), 'drawn': len(feats) - len(not_drawn), 'not_drawn': not_drawn,
               'lgd_date': meta['observed_on'],
               'fetched_on': time.strftime('%Y-%m-%d', time.gmtime(fetched)),
               'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(fetched)),
               **files}
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k != 'sizes'}, indent=2))
    return summary


# ── publish ──────────────────────────────────────────────────────────────────

def upload() -> None:
    names = pipeline.upload_layer(OUT, BASENAME, EXT, R2_PREFIX)
    summary = json.loads((OUT / 'summary.json').read_text())
    if names != summary['names']:
        raise RuntimeError(f'uploaded names {names} differ from the bake summary {summary["names"]}')
    pipeline.log(f'uploaded: {names}')


def notes(s: dict) -> str:
    return (f"Every district in India as NIC Bharatmaps draws it today, the map LGD's own website shows, with LGD "
            f"codes. {s['drawn']:,} districts drawn (fetched {s['fetched_on']}), checked against LGD's list of "
            f"{s['lgd_date']}. Districts on LGD's list that NIC does not draw yet are listed without a shape, with a "
            f"note saying why: {', '.join(s['not_drawn'])}. Their area is still drawn inside the districts they "
            "came from. Fields as NIC publishes them; joins to states, subdistricts, blocks and villages by "
            "state_lgd and dist_lgd. Licence: CC BY 4.0; credit LGD and NIC Bharatmaps (LGD also asks that its "
            "material be reproduced accurately and not in a misleading context). What bharatlas adds (the districts "
            "listed without a shape and their notes) is CC0.")


def catalog_entry(prev: dict, s: dict, fetched_at: str) -> dict:
    """The layer's entry: the previous one's identity (id, level, category, tags, refresh) and credits (requested_by,
    supported_by) with the new files,
    rows, source and notes. No upstream_url: the files are bharatlas's own bake."""
    keep = {k: prev[k] for k in ('id', 'level', 'category', 'provenance', 'tags', 'refresh',
                                       'requested_by', 'supported_by') if k in prev}
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
    return {**keep, 'source': 'LGD', 'rows': s['rows'], **blocks,
            'licence': LICENCE,
            'attribution': {'primary': {'name': 'Local Government Directory (LGD) map, NIC Bharatmaps',
                                        'url': NIC_LAYER}, 'publisher': None},
            'fetched_at': fetched_at, 'notes': notes(s),
            'source_check': {'method': 'manual', 'url': NIC_LAYER,
                             'reason': 'an ArcGIS map service with no change date; re-fetch and compare. '
                                       'A monthly ops check watches for the 2026 Ladakh districts'}}


def register() -> None:
    s = json.loads((OUT / 'summary.json').read_text())
    catalog = json.loads(CATALOG.read_text())
    i = next(n for n, x in enumerate(catalog['layers']) if x['id'] == LAYER)
    catalog['layers'][i] = pipeline.licence_labelled(catalog_entry(catalog['layers'][i], s, s['fetched_at']))
    pipeline.write_json(CATALOG, catalog)
    pipeline.log(f'{LAYER}: catalog entry patched')


if __name__ == '__main__':
    steps = {'fetch': fetch, 'bake': bake, 'upload': upload, 'register': register}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
