#!/usr/bin/env python3
"""Refresh gb_adm1-4 from geoBoundaries' current gbOpen build for India.

The layers were published in May 2026 from a pinned GitHub commit. geoBoundaries
rebuilt India on 6 Nov 2026 (state names without diacritics, 6,820 subdistricts
instead of 6,824, small boundary edits); the weekly source check reported it.
Per level:
  1. read the API record (www.geoboundaries.org/api/current/gbOpen/IND/<ADM>/) and
     check it is India at that level under CC BY 2.5 IN (the licence bharatlas labels)
  2. download its GeoJSON (cached in WORK/<id>/, resumed after a kill)
  3. GeoJSON -> parquet, every feature and property as published plus flat
     xmin/ymin/xmax/ymax in Hilbert order (pipeline.geojson_to_parquet); from the
     parquet the whole-layer GeoJSON, KML and zipped shapefile (bake_formats)
  4. verify: rows = the API's admUnitCount and within 2% of the last version
  5. upload each file to <stem>.<md5[:8]>.<ext> under geoboundaries/ (new keys:
     the old ones stay, so a published URL never breaks; md5-skipped)
  6. patch the layer in catalog.json in place: the new files, rows, fetched_at and
     the source check (the API record's boundaryID and buildDate: the API sends no
     etag, and its last-modified is its cache's fill time)

The map tiles come after, from the new parquet, with the usual checks:
    python3 -u scripts/rebake_tiles.py gb_adm1 gb_adm2 gb_adm3 gb_adm4
then the stats: python3 -u scripts/bake_filter_stats.py

Run (R2 creds in the env: CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY):
    python3 -u scripts/refresh_geoboundaries.py                    # all four levels
    python3 -u scripts/refresh_geoboundaries.py gb_adm1 --no-upload # build + verify only

Idempotent: each step's output is kept (written atomically), the keys are the
files' md5, uploads skip on an md5 match, and a re-run on the same files keeps
the layer's date. The API record is cached with the files it names, so a later
geoBoundaries build needs a fresh WORK/<id>/ (or GEOBOUNDARIES_WORK set to a new folder).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import bake_formats  # noqa: E402
import check_updates  # noqa: E402
from pipeline import (  # noqa: E402
    USER_AGENT, cached, download, file_md5, geojson_to_parquet, log, make_con, patch_json, with_retries, work_dir,
)
from tile_keys import versioned_key  # noqa: E402

CATALOG = ROOT / 'catalog.json'
WORK = work_dir('refresh_geoboundaries', 'GEOBOUNDARIES_WORK', legacy='/tmp/refresh_geoboundaries')
API = 'https://www.geoboundaries.org/api/current/gbOpen/IND/{adm}/'
LEVELS = {'gb_adm1': 'ADM1', 'gb_adm2': 'ADM2', 'gb_adm3': 'ADM3', 'gb_adm4': 'ADM4'}
# the licence each level is labelled with in catalog.json (licence-terms.json: geoboundaries_gb_adm1, geoboundaries_gb_adm2_etc)
LICENCE = {'ADM1': 'CC BY 2.5 IN', 'ADM2': 'Open Database License', 'ADM3': 'Open Database License',
           'ADM4': 'Open Database License'}
EXT = {'geojson': 'geojson', 'parquet': 'parquet', 'kml': 'kml', 'shapefile': 'shp.zip'}
MAX_ROW_CHANGE = 0.02


def r2_key(adm: str, fmt: str, md5: str) -> str:
    return versioned_key(f'geoboundaries/IND_{adm}.{EXT[fmt]}', md5)


def check_meta(adm: str, meta: dict) -> None:
    if meta.get('boundaryID', '').split('-')[:2] != ['IND', adm]:
        raise ValueError(f'{adm}: the API answered {meta.get("boundaryID")!r}')
    if LICENCE[adm] not in meta.get('boundaryLicense', ''):
        raise ValueError(f'{adm}: licence is now {meta.get("boundaryLicense")!r}, not {LICENCE[adm]}: review it first')


def check_rows(layer: dict, features: int, rows: int) -> None:
    if rows != features:
        raise ValueError(f'{layer["id"]}: {rows} rows from {features} GeoJSON features')
    old = layer.get('rows') or rows
    if abs(rows - old) > MAX_ROW_CHANGE * old:
        raise ValueError(f'{layer["id"]}: {old} -> {rows} rows, more than a 2% change: look before publishing')


def patched_layer(layer: dict, meta: dict, files: dict[str, tuple[str, int]], rows: int, check: dict,
                  now: str, r2_public: str) -> dict:
    """The layer with the new files (pmtiles untouched), rows, date and source check."""
    new = copy.deepcopy(layer)
    same = (layer.get('parquet') or {}).get('url') == f'{r2_public}/{files["parquet"][0]}'
    for fmt, (key, size) in files.items():
        new[fmt] = {'url': f'{r2_public}/{key}', 'bytes': size}
    new['geojson'] = {'url': new['geojson']['url'], 'upstream_url': meta['gjDownloadURL'], 'bytes': files['geojson'][1]}
    new['rows'] = rows
    new['fetched_at'] = layer['fetched_at'] if same and layer.get('fetched_at') else now
    new['source_check'] = {**(layer.get('source_check') or {}), **check}
    return new


# ── side-effecting steps ─────────────────────────────────────────────────

def _get(url: str):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    return with_retries(lambda: urllib.request.urlopen(req, timeout=60), 4)


def source_check(adm: str, meta: dict, now: str) -> dict:
    """What the weekly check (check_updates method geoboundaries) will now see in the API record."""
    check = {'method': 'geoboundaries', 'url': API.format(adm=adm)}
    fp, date = check_updates.fingerprint(check, meta)
    return {**check, 'fingerprint': fp, 'checked_at': now, 'changed_at': date}


def build(lid: str, adm: str, layer: dict) -> tuple[dict, dict[str, Path], int]:
    out = WORK / lid
    out.mkdir(parents=True, exist_ok=True)
    meta_path = cached(out / 'meta.json', lambda part: part.write_bytes(_get(API.format(adm=adm)).read()))
    meta = json.loads(meta_path.read_text())
    check_meta(adm, meta)
    src = out / f'{meta["boundaryID"]}.geojson'
    download(meta['gjDownloadURL'], src)
    stem = f'IND_{adm}'
    path = {fmt: out / f'{stem}.{ext}' for fmt, ext in EXT.items()}
    con = make_con()
    cached(path['parquet'], lambda part: geojson_to_parquet(src, part, 'geometry', con))
    rows = con.execute(f"SELECT count(*) FROM read_parquet('{path['parquet']}')").fetchone()[0]
    check_rows(layer, len(json.loads(src.read_text())['features']), rows)
    from bake_extracts import write_kml_from_geojson
    from bake_whole_layer import write_geojson_whole
    cached(path['geojson'], lambda part: write_geojson_whole(con, path['parquet'], part))
    cached(path['kml'], lambda part: write_kml_from_geojson(path['geojson'], lid, part))
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path['parquet']}')").fetchall()
            if r[0] not in ('geometry', *bake_formats.BBOX)]
    if not path['shapefile'].exists():   # written atomically; its members are named after the final file
        bake_formats.shapefile_zip_from_geojson(path['geojson'], path['shapefile'], bake_formats.short_field_names(cols))
    log(f'{lid}: {rows} rows from {meta["boundaryID"]} ({meta["buildDate"]})')
    return meta, path, rows


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('ids', nargs='*', default=list(LEVELS))
    ap.add_argument('--no-upload', action='store_true')
    a = ap.parse_args(argv)
    from pipeline import R2_PUBLIC
    for lid in a.ids:
        adm = LEVELS[lid]
        catalog = json.loads(CATALOG.read_text())
        layer = next(x for x in catalog['layers'] if x['id'] == lid)
        meta, path, rows = build(lid, adm, layer)
        files = {fmt: (r2_key(adm, fmt, file_md5(p)), p.stat().st_size) for fmt, p in path.items()}
        if a.no_upload:
            log(f'{lid}: built, not uploaded: {json.dumps({f: k for f, (k, _) in files.items()})}')
            continue
        from pipeline import r2_client, r2_upload
        s3 = r2_client()
        for fmt, (key, _) in files.items():
            r2_upload(s3, path[fmt], key, new_only=True)
        now = datetime.now(timezone.utc).isoformat()
        check = source_check(adm, meta, check_updates.utc_now())

        def patch(c: dict) -> dict:
            c['layers'] = [patched_layer(x, meta, files, rows, check, now, R2_PUBLIC) if x['id'] == lid else x
                           for x in c['layers']]
            return c

        patch_json(CATALOG, patch)
        log(f'{lid}: uploaded and patched')


if __name__ == '__main__':
    main(sys.argv[1:])
