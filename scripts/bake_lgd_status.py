#!/usr/bin/env python3
"""
Add each unit's standing in LGD's current list to a published LGD boundary layer, beside its source columns,
which stay exactly as published (geometry included).

The boundary layers are NIC Bharatmaps editions (sub-districts: December 2023); LGD's lists change daily. The
added columns say, per unit:
  lgd_status    current (LGD lists this code today) | not_in_lgd (it no longer does) | no_code (0 or empty)
  lgd_name      the unit's name in LGD today
  dist_lgd_now  the district LGD puts it in today (it may differ from dist_lgd: units moved to new districts)
  dtname_now    that district's name
  lgd_date      the date of LGD's list used
so a unit in a district created since can be found under its new district, and a retired one is marked.

Sources: the layer's own parquet (catalog.json), and LGD's daily list (ramSeraph/opendata, release
lgd-parquet-latest, checked against its sha256).

Steps (LAYER is a key of LAYERS, e.g. lgd_subdistricts):
    python3 -u scripts/bake_lgd_status.py LAYER fetch     # the layer's parquet + LGD's list into the work folder
    python3 -u scripts/bake_lgd_status.py LAYER bake      # parquet with the status columns, every format
    python3 -u scripts/bake_lgd_status.py LAYER upload    # new content-versioned keys (md5-skipped)
    python3 -u scripts/bake_lgd_status.py LAYER register  # patch the catalog entry in place

Idempotent: fetch keeps what it has (delete the work folder's lgd/ to take a newer list), bake rewrites the same
files from the same inputs, upload skips unchanged files, register writes the same entry.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from bake_lgd_districts import EXT, LGD_INDEX, curl  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
STATUS_COLUMNS = ['lgd_status', 'lgd_name', 'dist_lgd_now', 'dtname_now', 'lgd_date']
LAYERS = {
    'lgd_subdistricts': {
        'code': 'subdt_lgd', 'dist': 'dist_lgd', 'unit': 'sub-districts', 'edition': 'December 2023',
        'lgd_dataset': 'subdistricts', 'lgd_code': 'subdistrict_code', 'lgd_name': 'subdistrict_name',
        'basename': 'LGD_Subdistricts', 'r2_prefix': 'admin/subdistricts',
        'tile_fields': ['sdtname', 'subdt_lgd', 'dtname', 'dist_lgd', 'stname', 'state_lgd', 'sdtcode11',
                        'dtcode11', 'stcode11', 'lgd_status', 'dist_lgd_now', 'dtname_now'],
    },
}


def work(layer: str) -> Path:
    return pipeline.work_dir(f'lgd_status/{layer}', 'LGD_STATUS_WORK')


# ── the status columns ───────────────────────────────────────────────────────

def status_sql(cfg: dict, src: Path, lgd: Path, out: Path, lgd_date: str) -> str:
    """COPY the layer with the status columns appended; every source row once, every source column as is."""
    code = cfg['code']
    return f"""
        COPY (
          WITH lgd AS (SELECT DISTINCT ON ({cfg['lgd_code']}::BIGINT)
                              {cfg['lgd_code']}::BIGINT AS code, {cfg['lgd_name']} AS name,
                              district_code::INTEGER AS dist, district_name AS dname
                       FROM read_parquet('{lgd}'))
          SELECT s.*,
                 CASE WHEN s.{code} IS NULL OR s.{code} = 0 THEN 'no_code'
                      WHEN l.code IS NULL THEN 'not_in_lgd' ELSE 'current' END AS lgd_status,
                 l.name AS lgd_name, l.dist AS dist_lgd_now, l.dname AS dtname_now,
                 '{lgd_date}' AS lgd_date
          FROM read_parquet('{src}') s
          LEFT JOIN lgd l ON l.code = s.{code} AND s.{code} <> 0
        ) TO '{out}' (FORMAT PARQUET)"""


def stats(con, cfg: dict, out: Path, lgd: Path) -> dict:
    code, dist = cfg['code'], cfg['dist']
    by = dict(con.execute(f"SELECT lgd_status, count(*) FROM '{out}' GROUP BY 1").fetchall())
    missing, total = con.execute(f"""
        SELECT count(*) FILTER (WHERE s.c IS NULL), count(*)
        FROM (SELECT DISTINCT {cfg['lgd_code']}::BIGINT AS code FROM read_parquet('{lgd}')) l
        LEFT JOIN (SELECT DISTINCT {code}::BIGINT AS c FROM '{out}') s ON s.c = l.code""").fetchone()
    moved = con.execute(f"SELECT count(DISTINCT {code}) FROM '{out}' "
                        f"WHERE lgd_status = 'current' AND {dist} <> dist_lgd_now").fetchone()[0]
    rows = con.execute(f"SELECT count(*) FROM '{out}'").fetchone()[0]
    return {'rows': rows, 'current': by.get('current', 0), 'not_in_lgd': by.get('not_in_lgd', 0),
            'no_code': by.get('no_code', 0), 'lgd_missing': missing, 'lgd_total': total, 'moved': moved}


def notes(cfg: dict, s: dict) -> str:
    u = cfg['unit']
    return (f"All {u} (tehsil / taluk / mandal) as NIC Bharatmaps mapped them to LGD codes in {cfg['edition']} "
            f"(compiled by ramSeraph, CC0): {s['rows']:,} shapes, as published. Checked against LGD's list of "
            f"{s['lgd_date']} ({s['lgd_total']:,} {u}): {s['current']:,} shapes are units LGD still lists, "
            f"{s['not_in_lgd']:,} are units it no longer lists and {s['no_code']:,} have no LGD code; "
            f"{s['lgd_missing']:,} {u} created since are not drawn yet, and {s['moved']:,} drawn ones now sit in "
            f"another district (a new one, mostly). Columns from LGD's current list: lgd_status (current, "
            f"not_in_lgd or no_code), lgd_name, dist_lgd_now and dtname_now (the district LGD puts the unit in "
            f"today) and lgd_date. Full LGD code chain for joining to districts, states and finer levels.")


# ── steps ────────────────────────────────────────────────────────────────────

def fetch(layer: str) -> None:
    cfg, w = LAYERS[layer], work(layer)
    import bake_formats
    bake_formats.fetch_layer_file(CATALOG, layer, 'parquet', w / 'src.parquet')
    dest = w / 'lgd' / 'list.parquet'
    if not dest.exists():
        meta = json.loads(curl(LGD_INDEX))['datasets'][cfg['lgd_dataset']]['daily']
        data = curl(meta['file']['url'])
        if hashlib.sha256(data).hexdigest() != meta['file']['sha256']:
            raise RuntimeError(f"LGD's {cfg['lgd_dataset']} list does not match its sha256")
        dest.parent.mkdir(parents=True, exist_ok=True)
        (dest.parent / 'meta.json').write_text(json.dumps(meta))
        tmp = dest.with_suffix('.tmp')
        tmp.write_bytes(data)
        tmp.replace(dest)
    pipeline.log(f'{layer}: fetch done')


def bake(layer: str) -> dict:
    cfg, w = LAYERS[layer], work(layer)
    out = w / 'out'
    out.mkdir(parents=True, exist_ok=True)
    lgd = w / 'lgd' / 'list.parquet'
    lgd_date = json.loads((lgd.parent / 'meta.json').read_text())['observed_on']
    con = pipeline.make_con()
    joined = out / 'joined.parquet'
    con.execute(status_sql(cfg, w / 'src.parquet', lgd, joined, lgd_date))
    path = pipeline.layer_paths(out, cfg['basename'], EXT)
    _, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con)
    s = {**stats(con, cfg, path['parquet'], lgd), 'lgd_date': lgd_date}
    src_rows = con.execute(f"SELECT count(*) FROM '{w / 'src.parquet'}'").fetchone()[0]
    if s['rows'] != src_rows:
        raise RuntimeError(f'{layer}: {s["rows"]} rows out, {src_rows} in')
    import bake_formats
    files = bake_formats.write_all_formats(con, path, layer, prop_cols, cfg['tile_fields'])
    summary = {**s, **files}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k != 'sizes'}, indent=2))
    return summary


def upload(layer: str) -> None:
    cfg, out = LAYERS[layer], work(layer) / 'out'
    names = pipeline.upload_layer(out, cfg['basename'], EXT, cfg['r2_prefix'])
    if names != json.loads((out / 'summary.json').read_text())['names']:
        raise RuntimeError(f'{layer}: uploaded names differ from the bake summary')
    pipeline.log(f'{layer}: uploaded {names}')


def catalog_entry(prev: dict, cfg: dict, s: dict) -> dict:
    """The previous entry with the new files (no upstream_url: bharatlas's bake), rows and notes; everything
    else (source, licence, credit, fetched_at, source_check) as it was."""
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f"{pipeline.R2_PUBLIC}/{cfg['r2_prefix']}")
    return {**{k: v for k, v in prev.items() if k not in EXT}, **blocks, 'rows': s['rows'],
            'notes': notes(cfg, s)}


def register(layer: str) -> None:
    cfg = LAYERS[layer]
    s = json.loads((work(layer) / 'out' / 'summary.json').read_text())
    catalog = json.loads(CATALOG.read_text())
    i = next(n for n, x in enumerate(catalog['layers']) if x['id'] == layer)
    catalog['layers'][i] = pipeline.licence_labelled(catalog_entry(catalog['layers'][i], cfg, s))
    pipeline.write_json(CATALOG, catalog)
    pipeline.log(f'{layer}: catalog entry patched')


if __name__ == '__main__':
    steps = {'fetch': fetch, 'bake': bake, 'upload': upload, 'register': register}
    if len(sys.argv) != 3 or sys.argv[1] not in LAYERS or sys.argv[2] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[2]](sys.argv[1])
