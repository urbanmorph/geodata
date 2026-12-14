#!/usr/bin/env python3
"""
Bake gujarat_dp_seats_2026: the District Panchayat seats of the Gujarat districts marked ready, from both data roots
(data/gujarat_dp/reconciled: 2026 orders; data/gujarat_dp/older/reconciled: older orders kept for 2026), with the
village -> seat table beside it. See scripts/gujarat_dp/layer.py for the columns, notes and entry.

Steps:
    python3 -u scripts/bake_gujarat_dp_seats.py bake      # seats: every format; village table: csv + parquet; verify
    python3 -u scripts/bake_gujarat_dp_seats.py report    # upstream_report.md: source boundary errors, for the owner
    python3 -u scripts/bake_gujarat_dp_seats.py entry     # the entry -> release/catalog_entry.json (catalog untouched)
    python3 -u scripts/bake_gujarat_dp_seats.py upload    # OWNER ONLY: to electoral/gujarat-dp-seats-2026/, new keys
    python3 -u scripts/bake_gujarat_dp_seats.py register  # OWNER ONLY, after upload: patch catalog.json

Outputs go to data/gujarat_dp/release/ (GUJARAT_DP_DATA points elsewhere). Idempotent: bake rewrites the same files
from the same inputs (content-versioned names change only with content); upload skips files already there (md5);
entry and register write the same entry. The bake stops if any file it writes carries a Census figure or a column
it does not list.
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from gujarat_dp import audit, layer  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
DATA = Path(os.environ.get('GUJARAT_DP_DATA', ROOT / 'data' / 'gujarat_dp'))
ROOTS = [(DATA / 'reconciled', False), (DATA / 'older' / 'reconciled', True)]
POLYGONS = DATA / 'cache' / 'gujarat_villages.parquet'
OUT = DATA / 'release'
BASENAME = 'Gujarat_DP_Seats_2026'
VILLAGES = 'Gujarat_DP_Village_Seats_2026'
R2_PREFIX = 'electoral/gujarat-dp-seats-2026'
EXT = {'parquet': 'parquet', 'geojson': 'geojson', 'kml': 'kml', 'shapefile': 'shp.zip', 'pmtiles': 'pmtiles'}
FULL_ZOOM = 3
VILLAGE_EXT = {'village_csv': 'csv', 'village_parquet': 'parquet'}


def polygon_codes() -> set[str]:
    import duckdb
    return {str(c) for (c,) in duckdb.sql(f"SELECT vil_lgd FROM read_parquet('{POLYGONS}')").fetchall()}


def village_paths() -> dict[str, Path]:
    return {k: OUT / f'{VILLAGES}.{ext}' for k, ext in VILLAGE_EXT.items()}


def write_villages(con, rows: list[dict]) -> None:
    paths = village_paths()
    with open(paths['village_csv'], 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=layer.VILLAGE_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    con.execute(f"COPY (SELECT * FROM read_csv('{paths['village_csv']}', header = true, all_varchar = true) "
                f"ORDER BY district, taluka, tp_no::INT, dp_no::INT) TO '{paths['village_parquet']}' (FORMAT PARQUET)")


def decoded_seats(pmtiles: Path, zoom: int) -> int:
    """Distinct seats in the tiles of one zoom, decoded by tippecanoe-decode."""
    got = subprocess.run(['tippecanoe-decode', '-Z', str(zoom), '-z', str(zoom), str(pmtiles)], capture_output=True,
                         text=True, check=True, timeout=600).stdout
    ids = set()
    for tile in json.loads(got)['features']:
        for lyr in tile['features']:
            ids |= {(f['properties']['district'], f['properties']['dp_no']) for f in lyr['features']}
    return len(ids)


def verify(path: dict[str, Path], seats: int) -> dict:
    """Tiles decode to every seat at every zoom; the parquet has flat bbox columns; the first coordinate of the
    downloads is a longitude (Gujarat: lon 68-75, lat 20-25)."""
    import duckdb

    import audit_tiles
    con = duckdb.connect()
    cols = [c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path['parquet']}')").fetchall()]
    h = audit_tiles.parse_header(audit_tiles.file_reader(path['pmtiles'])(0, 127))
    tiles = {z: decoded_seats(path['pmtiles'], z) for z in range(h.min_zoom, h.max_zoom + 1)}
    first = json.loads(path['geojson'].read_text())['features'][0]['geometry']['coordinates']
    while isinstance(first[0], list):
        first = first[0]
    kml = path['kml'].read_text()
    k = kml.index('<coordinates>') + len('<coordinates>')
    kml_first = [float(x) for x in kml[k:k + 60].split()[0].split(',')[:2]]
    out = {'tiles_seats_by_zoom': tiles, 'parquet_bbox_columns': all(c in cols for c in ('xmin', 'ymin', 'xmax', 'ymax')),
           'parquet_rows': pipeline.parquet_rows(path['parquet']), 'geojson_first_coordinate': first[:2],
           'kml_first_coordinate': kml_first}
    # at z0-2 all of Gujarat is a few pixels across and the smallest seats fall below a pixel: from FULL_ZOOM up
    # (the state and anything closer) every seat must be in the tiles
    problems = [f'z{z}: {n} of {seats} seats' for z, n in tiles.items() if n != seats and z >= FULL_ZOOM]
    problems += [] if out['parquet_bbox_columns'] else ['parquet lacks flat bbox columns']
    problems += [] if out['parquet_rows'] == seats else [f"parquet has {out['parquet_rows']} rows"]
    for name, (x, y) in (('geojson', first[:2]), ('kml', kml_first)):
        if not (68 <= x <= 75 and 20 <= y <= 25):
            problems.append(f'{name} first coordinate {x},{y} is not lon,lat in Gujarat')
    out['problems'] = problems
    return out


def census_check(files: list[Path], seat_rows: list[dict], village_rows: list[dict]) -> list:
    found = [x for p in files if p.suffix in ('.csv', '.geojson', '.json') for x in audit.audit_file(p)]
    leaks = (audit.release_leaks(seat_rows, layer.SEAT_COLUMNS)
             + audit.release_leaks(village_rows, layer.VILLAGE_COLUMNS))
    return found + [('release', f'column not listed: {c}') for c in leaks]


def bake() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    polys = polygon_codes()
    feats = layer.seat_features(ROOTS, polys)
    missing = [f['properties']['seat_id'] for f in feats if not f['geometry']]
    if missing:
        raise SystemExit(f'seats without geometry: {missing}')
    vrows = layer.village_rows(ROOTS, polys)
    s = layer.stats(ROOTS, polys)
    if s['seats'] != len(feats):
        raise SystemExit(f"summary seats {s['seats']} != features {len(feats)}")
    src = OUT / 'seats.input.geojson'
    src.write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}, ensure_ascii=False), encoding='utf-8')
    con = pipeline.make_con(temp_dir=OUT / 'tmp')
    path = pipeline.layer_paths(OUT, BASENAME, EXT)
    joined = OUT / 'seats.joined.parquet'
    pipeline.geojson_to_parquet(src, joined, geometry_name='geometry', con=con)
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con=con)
    joined.unlink()
    import bake_formats
    files = bake_formats.write_all_formats(con, path, layer.LAYER, prop_cols, layer.TILE_FIELDS, keep_all=True)
    write_villages(con, vrows)
    vfiles = pipeline.sizes_and_names(village_paths())
    leaks = census_check([path['geojson'], *village_paths().values()], [f['properties'] for f in feats], vrows)
    if leaks:
        raise SystemExit(f'Census or unlisted columns in the release: {leaks[:10]}')
    check = verify(path, len(feats))
    if check['problems']:
        raise SystemExit(f"verify failed: {check['problems']}")
    summary = {'rows': len(feats), 'seats': s['seats'], 'districts': s['included'], 'older': s['older'],
               'preliminary': s['preliminary'], 'checking': s['checking'], 'village_rows': len(vrows),
               'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime()), 'stats': s,
               'verify': check, **files, 'villages': vfiles}
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    layer.write_notes(ROOTS, polys, OUT / 'layer_notes.md')
    src.unlink()
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k not in ('sizes', 'names', 'stats')},
                            ensure_ascii=False, indent=1))
    return summary


UPSTREAM_INTRO = """# Gujarat village boundaries: source errors found while drawing District Panchayat seats

Draft for the owner to send if they choose (nothing has been sent). Each line is an LGD village whose polygon in the
village boundary file (LGD/NIC via ramSeraph/indian_admin_boundaries, LGD_Villages.487fa00b.parquet) does not sit
where the State Election Commission's delimitation order and the neighbouring villages place it. Evidence is the
order's village list, its map where it prints one, and the polygons' neighbours. Population checks used Census 2011
figures, which are not quoted here.

"""


BOOKKEEPING = [r'^(?:supersedes: )?(?:fix \d+ \([^)]*\): )?(?:corrected, drawn with the partner code.s polygon\. )?'
               r'(?:Evidence: )?',
               r'\s*Pair listed in upstream_swaps\.csv for reporting to the source\.?\s*$']


def plain_evidence(text: str) -> str:
    """Evidence for a reader outside the project: Census figures masked, the review's bookkeeping removed."""
    import re

    from gujarat_dp.reconcile import scrub_census
    for pat in BOOKKEEPING:
        text = re.sub(pat, '', text or '')
    return scrub_census(text, strict=True).replace('|', '/').strip()


def report() -> Path:
    """upstream_report.md from every district's source_errors.csv (both roots): swapped pairs and polygons judged
    misplaced; villages left undrawn only because LGD now files them as urban are not source errors."""
    lines = [UPSTREAM_INTRO]
    for root, _ in ROOTS:
        errs = layer._read(root / 'source_errors.csv')
        swaps = layer._read(root / 'upstream_swaps.csv')
        if swaps:
            lines.append(f"## Swapped pairs ({'older orders' if 'older' in str(root) else '2026 orders'})\n")
            lines.append('| District | Code A | Name A | Code B | Name B | Problem | Evidence |\n|---|---|---|---|---|---|---|\n')
            lines += [f"| {layer.NAMES.get(x['district'], x['district'])} | {x['code_a']} | {x['name_a']} | {x['code_b']} "
                      f"| {x['name_b']} | {x['problem']} | {plain_evidence(x['evidence'])} |\n" for x in swaps]
            lines.append('\n')
        single = [e for e in errs if not e.get('swapped_with') and not e.get('evidence', '').startswith('now_urban')]
        if single:
            lines.append(f"## Misplaced or doubtful polygons ({'older orders' if 'older' in str(root) else '2026 orders'})\n")
            lines.append('| District | Code | Name | Problem | Status here | Evidence |\n|---|---|---|---|---|---|\n')
            lines += [f"| {layer.NAMES.get(e['district'], e['district'])} | {e['lgd_code']} | {e['lgd_name']} | "
                      f"{e['problem']} | {e.get('status', '')} | {plain_evidence(e.get('evidence', ''))} |\n"
                      for e in single]
            lines.append('\n')
    path = OUT / 'upstream_report.md'
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(lines), encoding='utf-8')
    leaks = audit.audit_file(path)
    if leaks:
        raise SystemExit(f'Census figure in the report: {leaks[:5]}')
    pipeline.log(f'{path}')
    return path


def with_tables(staged: dict, rows: int) -> dict:
    """The staged entry with the village table as its `tables` (the About panel's downloads; <layer>.villages in
    the API and MCP)."""
    files = staged['village_table']
    return {**staged['entry'],
            'tables': [layer.village_table(files['village_csv'], files['village_parquet'], rows)]}


def entry() -> Path:
    """The entry with the download blocks the upload step will publish -> release/catalog_entry.json."""
    s = json.loads((OUT / 'summary.json').read_text())
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
    staged = {'entry': layer.catalog_entry({**s['stats'], 'fetched_at': s['fetched_at']}, blocks),
              'level_meta': layer.level_meta(s['stats']),
              'village_table': {k: {'url': f"{pipeline.R2_PUBLIC}/{R2_PREFIX}/{s['villages']['names'][k]}",
                                    'bytes': s['villages']['sizes'][k]} for k in VILLAGE_EXT}}
    staged['entry'] = with_tables(staged, s['village_rows'])
    path = OUT / 'catalog_entry.json'
    path.write_text(json.dumps(staged, indent=2, ensure_ascii=False))
    pipeline.log(f'{path}')
    return path


def upload() -> None:
    s3 = pipeline.r2_client()
    names = pipeline.upload_versioned(s3, pipeline.layer_paths(OUT, BASENAME, EXT), R2_PREFIX,
                                      put=lambda c, p, k: pipeline.r2_upload(c, p, k, new_only=True))
    vnames = pipeline.upload_versioned(s3, village_paths(), R2_PREFIX,
                                       put=lambda c, p, k: pipeline.r2_upload(c, p, k, new_only=True))
    s = json.loads((OUT / 'summary.json').read_text())
    if names != s['names'] or vnames != s['villages']['names']:
        raise RuntimeError('uploaded names differ from the bake summary')
    pipeline.log(f'uploaded: {names} {vnames}')


def register() -> None:
    staged = json.loads((OUT / 'catalog_entry.json').read_text())
    rows = json.loads((OUT / 'summary.json').read_text())['village_rows']
    pipeline.patch_json(CATALOG, lambda catalog: pipeline.upsert_layer(catalog, with_tables(staged, rows),
                                                                       staged['level_meta']))
    pipeline.log(f'{layer.LAYER}: catalog entry written')


if __name__ == '__main__':
    steps = {'bake': bake, 'report': report, 'entry': entry, 'upload': upload, 'register': register}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
