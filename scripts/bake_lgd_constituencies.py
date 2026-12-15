#!/usr/bin/env python3
"""
Rebake lgd_assembly and lgd_parliament: the LGD constituency layers as published (mirrored by
yashveeeeeeer/india-geodata), with the corrections an official roster or a newer delimitation calls for:

  both     seats split into several shapes are joined (one row per seat); shapes that are not a seat
           (seat number 0: sea, creeks, the Rann of Kutch, areas outside Indian administration, district
           outlines) are kept and flagged is_seat = false; source and note say what each row is
  Assembly Andhra Pradesh split into Telangana (1-119) and today's Andhra Pradesh numbers (1-175);
           Assam's 126 seats of the 2023 delimitation (ECI results map, 2026); Jammu and Kashmir's 90
           seats of the 2022 delimitation (Shijith P. K., traced from NIC/CEO J&K maps); Indore 1 to 5
           (the source has Indore-1 covering all five; ECI results map, 2023); Tamil Nadu 70 is Gingee;
           Gujarat 44 and 159 say they also cover the Ahmedabad and Surat city seats the source does not split
  Lok Sabha Andhra Pradesh renumbered 1-25; Assam's 14 seats of 2023 and Jammu and Kashmir's 5 and
           Ladakh's 1 of 2022 (Shijith P. K., traced from ECI press-note maps); Dadra and Nagar Haveli and
           Daman and Diu under the merged Union Territory

Usage:
    python3 -u scripts/bake_lgd_constituencies.py pull       # every source, cached in data/raw/constituencies/
    python3 -u scripts/bake_lgd_constituencies.py bake       # local files in data/constituencies/out/
    python3 -u scripts/bake_lgd_constituencies.py upload     # every format to R2 (content-versioned keys)
    python3 -u scripts/bake_lgd_constituencies.py register   # patch catalog.json in place
    python3 -u scripts/bake_lgd_constituencies.py stats      # the Filter panel's stats from the local parquet

Idempotent: sources are pinned by sha256 and fetched once; uploads skip on an md5 match; register patches
by layer id.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import constituency_corrections as cc  # noqa: E402
import pipeline  # noqa: E402

ROOT = HERE.parent
RAW = ROOT / 'data' / 'raw' / 'constituencies'
OUT = ROOT / 'data' / 'constituencies' / 'out'
CATALOG = ROOT / 'catalog.json'
R2_PREFIX = 'electoral/constituencies'
EXT = pipeline.ALL_FORMATS
SHIJITH = 'https://raw.githubusercontent.com/shijithpk/2024_maps_supplement/ea7b72f'
SOURCES = {   # name: (url, sha256)
    'base_ac': (f'{pipeline.R2_PUBLIC}/{R2_PREFIX}/LGD_Assembly_Constituencies.5fdeda70.parquet',
                'd54dc58d1e00adf9fc65fe3fcde653b988d63d4d4af99251329692eb8286a925'),
    'base_pc': (f'{pipeline.R2_PUBLIC}/{R2_PREFIX}/LGD_Parliament_Constituencies.535f5e16.parquet',
                '5925294cf9d8ed4680b1d6c1eecf17f54f1430062c92229c91be00f7c079dd27'),
    'assam_ac_2023.parquet': ('https://github.com/yashveeeeeeer/india-geodata/releases/download/'
                              'electoral-gis-2026-11-29-v4/assam-ac-2023-reference.parquet',
                              'fbb079df4cae64944245cdf491a10430646fccfdb790eef8a3178d6de5bd15cf'),
    'j_and_k_assembly_new_borders.geojson': (f'{SHIJITH}/j_and_k_assembly_new_borders.geojson',
                                             '7a5bc488686e202d03165dd66562180af37e512caa0e515a9e4e2f8e9b2b061a'),
    'j_and_k_ls_new_borders.geojson': (f'{SHIJITH}/j_and_k_ls_new_borders.geojson',
                                       '23f43317c322ba0c44976cffc138d17cc33f31d37586a5b5a32db5894dc431a1'),
    'ladakh_ls_new_borders.geojson': (f'{SHIJITH}/ladakh_ls_new_borders.geojson',
                                      '0bfc151be017cd007131cc28a4462a328d5f82e2083485f60a905da1797bd13b'),
    'assam_ls_new_borders.geojson': (f'{SHIJITH}/assam_ls_new_borders.geojson',
                                     '05b606bafd9c7575418bcbfc19c8b41837c498ee57d866c9fdc95ffdd167ace8'),
    'eci_mp_ac_2023.js': ('https://web.archive.org/web/20231203062055id_/'
                          'https://results.eci.gov.in/AcResultGenDecNew2023/ac/S12.js',
                          '06a0acc32bebf1541e95a665124e18a289d5af149507f886caf8a007a81faa48'),
}
LAYERS = {'lgd_assembly': 'LGD_Assembly_Constituencies', 'lgd_parliament': 'LGD_Parliament_Constituencies'}
TILE_FIELDS = {'lgd_assembly': ['ac_no', 'ac_name', 'st_name', 'dist_name', 'pc_name', 'status', 'is_seat', 'note'],
               'lgd_parliament': ['pc_no', 'pc_name', 'st_name', 'status', 'is_seat', 'note']}
ECI_ASSAM = 'ECI results map (Assam 2026, 2023 delimitation), GeoJSON by saisantoshv3, via india-geodata'
ECI_MP = 'ECI results map (Madhya Pradesh 2023), Wayback Machine copy'
SHIJITH_SRC = 'Shijith P. K., 2024_maps_supplement (Unlicense), traced from NIC, CEO J&K and ECI maps'
# Seats each state must have after the corrections (Sikkim's Sangha seat has no territory; Gujarat's
# Ahmedabad and Surat city seats are not split in the source).
AC_SEATS = {'ASSAM': 126, 'JAMMU & KASHMIR': 90, 'TELANGANA': 119, 'ANDHRA PRADESH': 175, 'MADHYA PRADESH': 230,
            'TAMIL NADU': 234, 'GUJARAT': 162, 'SIKKIM': 31}
PC_SEATS = {'ASSAM': 14, 'JAMMU & KASHMIR': 5, 'LADAKH': 1, 'ANDHRA PRADESH': 25, 'TELANGANA': 17, cc.DNH_DD: 2}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def source(name: str) -> Path:
    url, want = SOURCES[name]
    path = RAW / (name if '.' in name else f'{name}.parquet')
    if not path.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        pipeline.download(url, path)
    if want and sha256(path) != want:
        path.unlink()
        raise ValueError(f'{name}: sha256 is not the pinned {want[:12]}; deleted, re-run pull')
    return path


def pull() -> None:
    for name in SOURCES:
        pipeline.log(f'{name}: {source(name).stat().st_size:,} bytes')


# ── rows ─────────────────────────────────────────────────────────────────────

def read_rows(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def base_rows(con, path: Path) -> tuple[list[dict], list[str]]:
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{path}'").fetchall()
            if r[0] not in ('geometry', 'xmin', 'ymin', 'xmax', 'ymax')]
    sel = ', '.join(f'"{c}"' for c in cols)
    return read_rows(con, f"SELECT {sel}, ST_AsWKB(geometry) AS wkb FROM '{path}'"), cols


def new_row(cols: list[str], **kw) -> dict:
    return {**{c: None for c in cols}, 'is_seat': True, 'note': '', **kw}


def geojson_rows(con, path: Path, text: str | None = None) -> list[dict]:
    """Features of a GeoJSON file (or GeoJSON text) as rows: properties plus wkb."""
    if text is not None:
        path = OUT / f'{path.stem}.geojson'
        path.write_text(text)
    rows = read_rows(con, f"SELECT * EXCLUDE (geom), ST_AsWKB(geom) AS wkb FROM ST_Read('{path}')")
    return rows


def eci_js_text(path: Path) -> str:
    raw = path.read_bytes()
    text = gzip.decompress(raw).decode() if raw[:2] == b'\x1f\x8b' else raw.decode()
    return text[text.index('{'):].rstrip().rstrip(';')


def assembly_rows(con) -> tuple[list[dict], list[str]]:
    rows, cols = base_rows(con, source('base_ac'))
    rows = [cc.correct_assembly_row(r) for r in rows]
    rows = [r for r in rows if not (r['st_name'] in ('ASSAM', 'JAMMU & KASHMIR')
                                    or (r['st_name'] == 'MADHYA PRADESH' and r['ac_no'] == 204))]
    for r in read_rows(con, f"SELECT AC_NO, AC_NAME, ST_AsWKB(geometry) AS wkb "
                            f"FROM '{source('assam_ac_2023.parquet')}' ORDER BY AC_NO"):
        rows.append(new_row(cols, st_code='18', st_name='ASSAM', State_LGD=18, ac_no=r['AC_NO'], ac_name=r['AC_NAME'],
                            AC_ID=cc.ac_id('18', r['AC_NO']), status='2023 delimitation', source=ECI_ASSAM,
                            wkb=r['wkb']))
    for r in geojson_rows(con, source('j_and_k_assembly_new_borders.geojson')):
        seat = int(r['seat_id']) != 9999
        name = (r.get('seat_name_en') or '').strip()
        if seat and r.get('sc_st_gen') in ('SC', 'ST'):
            name = f"{name} ({r['sc_st_gen']})"
        rows.append(new_row(cols, st_code='01', st_name='JAMMU & KASHMIR', State_LGD=1,
                            ac_no=int(r['seat_id']) if seat else 0, ac_name=name if seat else ' ',
                            dist_name=(r.get('seat_district_en') or '').strip() or None,
                            AC_ID=cc.ac_id('01', int(r['seat_id'])) if seat else None,
                            status='2022 delimitation', source=SHIJITH_SRC, is_seat=seat, wkb=r['wkb'],
                            note='' if seat else 'unnamed shape in the source (seat 9999), outside the 90 seats: '
                                                 'not a constituency'))
    indore = next(r for r in base_rows(con, source('base_ac'))[0] if r['st_name'] == 'MADHYA PRADESH'
                  and r['ac_no'] == 204)
    mp = OUT / 'eci_mp_ac_2023.geojson'
    OUT.mkdir(parents=True, exist_ok=True)
    mp.write_text(eci_js_text(source('eci_mp_ac_2023.js')))
    for r in geojson_rows(con, mp):
        if int(r['AC_NO']) in range(204, 209):
            rows.append(new_row(cols, st_code=indore['st_code'], st_name='MADHYA PRADESH', State_LGD=indore['State_LGD'],
                                dt_code=indore['dt_code'], dist_name=indore['dist_name'], ac_no=int(r['AC_NO']),
                                ac_name=r['AC_NAME'], pc_no=indore['pc_no'], pc_name=indore['pc_name'],
                                pc_id=indore['pc_id'], AC_ID=cc.ac_id(indore['st_code'], int(r['AC_NO'])),
                                status=' ', source=ECI_MP, wkb=r['wkb'],
                                note='the source has Indore-1 covering Indore 1 to 5; these are ECI\'s five seats'))
    return rows, cols


def parliament_rows(con) -> tuple[list[dict], list[str]]:
    rows, cols = base_rows(con, source('base_pc'))
    rows = [cc.correct_parliament_row(r) for r in rows]
    rows = [r for r in rows if r['st_name'] not in ('ASSAM', 'JAMMU & KASHMIR')]
    for f, st, code, lgd, status in (('assam_ls_new_borders.geojson', 'ASSAM', '18', 18, '2023 delimitation'),
                                     ('j_and_k_ls_new_borders.geojson', 'JAMMU & KASHMIR', '01', 1, '2022 delimitation'),
                                     ('ladakh_ls_new_borders.geojson', 'LADAKH', '38', 37, '2022 delimitation')):
        for r in geojson_rows(con, source(f)):
            no = int(r['ls_seat_code'])
            seat = no != 999
            rows.append(new_row(cols, st_code=code, st_name=st, State_LGD=lgd, pc_no=no if seat else 0,
                                pc_name=r['ls_seat_name'] if seat else ' ', pc_id=cc.pc_id(code, no) if seat else None,
                                status=status, source=SHIJITH_SRC, is_seat=seat, wkb=r['wkb'],
                                note='' if seat else f"shape the source labels {r['ls_seat_name']!r}: not a constituency"))
    return rows, cols


# ── geometry steps ───────────────────────────────────────────────────────────

def to_table(con, name: str, rows: list[dict], cols: list[str]) -> None:
    path = OUT / f'{name}.rows.jsonl'
    keep = cols + ['is_seat', 'source', 'note']
    with path.open('w') as fh:
        for i, r in enumerate(rows):
            fh.write(json.dumps({**{c: r.get(c) for c in keep}, '_i': i, 'wkb': bytes(r['wkb']).hex()},
                                default=str) + '\n')
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * EXCLUDE (wkb), ST_GeomFromHEXWKB(wkb) AS geometry "
                f"FROM read_json_auto('{path}', format='newline_delimited', maximum_object_size=200000000)")


def join_pieces(con, name: str, key: str, rows: list[dict]) -> list[dict]:
    """One row per seat: a seat in several shapes (same state and number) becomes one, its attributes
    from the first piece, its areas and lengths summed."""
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        if r['is_seat']:
            groups[(r['st_name'], r[key])].append(i)
    split = {k: v for k, v in groups.items() if len(v) > 1}
    drop = set()
    for (st, no), idx in split.items():
        ids = ', '.join(map(str, idx))
        wkb = con.execute(f"SELECT ST_AsWKB(ST_Union_Agg(ST_MakeValid(geometry))) FROM {name} "
                          f"WHERE _i IN ({ids})").fetchone()[0]
        first = rows[idx[0]]
        for c in ('Shape_Length', 'Shape_Area', 'st_area_sh', 'st_length_'):
            if c in first:
                first[c] = sum(rows[i][c] or 0 for i in idx)
        first['wkb'] = wkb
        first['note'] = '; '.join(x for x in (first['note'], f'joined from {len(idx)} shapes in the source') if x)
        drop |= set(idx[1:])
    return [r for i, r in enumerate(rows) if i not in drop]


def assign_parliament(con, ac: list[dict], states: tuple[str, ...]) -> None:
    """New Assembly seats get the Lok Sabha seat they overlap most (the new sources do not name it)."""
    for i, r in enumerate(ac):
        if r['st_name'] in states and r['is_seat']:
            hit = con.execute(
                "SELECT p.pc_no, p.pc_name, p.pc_id FROM pc p, ac a WHERE a._i = ? AND p.st_name = ? AND p.is_seat "
                "ORDER BY ST_Area(ST_Intersection(ST_MakeValid(a.geometry), ST_MakeValid(p.geometry))) DESC LIMIT 1",
                [i, r['st_name']]).fetchone()
            if hit:
                r['pc_no'], r['pc_name'], r['pc_id'] = hit
                r['note'] = '; '.join(x for x in (r['note'], 'Lok Sabha seat by largest overlap') if x)


def check_seats(rows: list[dict], key: str, want: dict) -> dict:
    got = Counter(r['st_name'] for r in rows if r['is_seat'])
    numbers = defaultdict(set)
    for r in rows:
        if r['is_seat']:
            numbers[r['st_name']].add(r[key])
    bad = {st: (got[st], n) for st, n in want.items() if got[st] != n or len(numbers[st]) != n}
    if bad:
        raise ValueError(f'seats per state not as expected (got, want): {bad}')
    return dict(got)


def write_layer(con, layer_id: str, rows: list[dict], cols: list[str]) -> dict:
    import bake_formats
    to_table(con, f'final_{layer_id}', rows, cols)
    joined = OUT / f'{layer_id}.joined.parquet'
    con.execute(f"COPY (SELECT * EXCLUDE (_i) FROM final_{layer_id} ORDER BY _i) TO '{joined}' (FORMAT PARQUET)")
    path = pipeline.layer_paths(OUT, LAYERS[layer_id], EXT)
    n, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'])
    files = bake_formats.write_all_formats(con, path, layer_id, prop_cols, TILE_FIELDS[layer_id])
    return {'rows': n, **files}


def bake() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    con = pipeline.make_con()
    con.execute('INSTALL spatial; LOAD spatial;')
    pc, pc_cols = parliament_rows(con)
    to_table(con, 'pc', pc, pc_cols)
    pc = join_pieces(con, 'pc', 'pc_no', pc)
    to_table(con, 'pc', pc, pc_cols)
    ac, ac_cols = assembly_rows(con)
    to_table(con, 'ac', ac, ac_cols)
    ac = join_pieces(con, 'ac', 'ac_no', ac)
    to_table(con, 'ac', ac, ac_cols)
    assign_parliament(con, ac, ('ASSAM', 'JAMMU & KASHMIR'))
    summary = {'lgd_assembly': {'seats': check_seats(ac, 'ac_no', AC_SEATS)},
               'lgd_parliament': {'seats': check_seats(pc, 'pc_no', PC_SEATS)}}
    for lid, rows, cols in (('lgd_assembly', ac, ac_cols), ('lgd_parliament', pc, pc_cols)):
        summary[lid].update(write_layer(con, lid, rows, cols))
        summary[lid]['not_seats'] = sum(not r['is_seat'] for r in rows)
        summary[lid]['corrected'] = sum(bool(r['note']) for r in rows)
    pipeline.write_json(OUT / 'summary.json', summary)
    pipeline.log(json.dumps({k: {x: v[x] for x in ('rows', 'not_seats', 'corrected')} for k, v in summary.items()}))
    return summary


# ── catalog ──────────────────────────────────────────────────────────────────

def notes(layer_id: str, s: dict) -> str:
    seats = sum(s['seats'].values()) if layer_id == 'lgd_parliament' else None
    if layer_id == 'lgd_assembly':
        return (
            'State legislative assembly constituencies from the Local Government Directory (LGD), as mirrored by '
            'yashveeeeeeer/india-geodata, with corrections where ECI\'s rosters or a newer delimitation show it out '
            'of date (source and note on each row say what changed): Andhra Pradesh\'s pre-2014 seats split into '
            'Telangana (1 to 119) and today\'s Andhra Pradesh numbers (1 to 175); Assam\'s 126 seats of the 2023 '
            'delimitation, from ECI\'s 2026 results map (GeoJSON by saisantoshv3, via india-geodata); Jammu and '
            'Kashmir\'s 90 seats of the 2022 delimitation (Shijith P. K., 2024_maps_supplement, Unlicense, traced '
            'from NIC and CEO J&K maps; Lok Sabha seat by largest overlap); Indore 1 to 5 from ECI\'s 2023 results '
            'map (the source has Indore-1 covering all five); Tamil Nadu 70 named Gingee. Gujarat\'s Ahmedabad (45 '
            'to 56) and Surat (160 to 167) city seats are not split in any open source: Ellisbridge (44) and Surat '
            'East (159) each cover them, and say so. Seats the source draws in several shapes are joined, one row '
            f"per seat; {s['not_seats']} shapes that are not a seat (sea, creeks, the Rann of Kutch, areas outside "
            'Indian administration, district outlines) are kept with is_seat false. status "Pre delimitation" marks '
            'states whose 2008 delimitation was deferred (Arunachal Pradesh, Jharkhand, Manipur, Nagaland). The ECI '
            'and traced shapes are approximate map references, not surveys, and may overlap LGD\'s neighbouring '
            'seats slightly at the seams.')
    return (
        'Lok Sabha constituencies from the Local Government Directory (LGD), as mirrored by '
        'yashveeeeeeer/india-geodata, with corrections (source and note on each row say what changed): Andhra '
        'Pradesh\'s seats renumbered 1 to 25 from the pre-2014 18 to 42; Assam\'s 14 seats of the 2023 delimitation '
        'and Jammu and Kashmir\'s 5 and Ladakh\'s 1 of the 2022 delimitation (Shijith P. K., 2024_maps_supplement, '
        'Unlicense, traced from ECI press-note maps); Dadra and Nagar Haveli and Daman and Diu under the Union '
        f"Territory merged in 2020. {seats:,} seats; {s['not_seats']} shapes that are not a seat (areas outside "
        'Indian administration) are kept with is_seat false. The traced shapes are approximate map references, not '
        'surveys.')


def upload() -> None:
    for layer_id, basename in LAYERS.items():
        pipeline.upload_layer(OUT, basename, EXT, R2_PREFIX)


def register() -> None:
    summary = json.loads((OUT / 'summary.json').read_text())

    def patch(catalog: dict) -> dict:
        for layer_id in LAYERS:
            s = summary[layer_id]
            entry = next(x for x in catalog['layers'] if x['id'] == layer_id)
            blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX}')
            for fmt, block in blocks.items():
                upstream = (entry.get(fmt) or {}).get('upstream_url')
                entry[fmt] = {**block, **({'upstream_url': upstream} if upstream else {})}
            entry.update(rows=s['rows'], notes=notes(layer_id, s), fetched_at=pipeline.now_iso())
        return catalog
    pipeline.patch_json(CATALOG, patch)


def stats() -> None:
    import bake_filter_stats
    catalog = json.loads(CATALOG.read_text())
    for layer_id, basename in LAYERS.items():
        layer = next(x for x in catalog['layers'] if x['id'] == layer_id)
        if not bake_filter_stats.bake_layer(layer, read=OUT / f'{basename}.parquet'):
            raise RuntimeError(f'{layer_id}: no complete filter stats')


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    steps = {'pull': pull, 'bake': bake, 'upload': upload, 'register': register, 'stats': stats}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
