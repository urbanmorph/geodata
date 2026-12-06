#!/usr/bin/env python3
"""
Add each unit's standing in LGD's current list to a published LGD boundary layer, beside its source columns,
which stay exactly as published (geometry included).

The boundary layers are NIC Bharatmaps editions (sub-districts, blocks, gram panchayats: December 2023;
villages: December 2024), compiled by ramSeraph; LGD's lists change daily. The added columns say, per unit:
  lgd_status    current (LGD lists this code today) | not_in_lgd (it no longer does) | no_code (0 or empty)
  lgd_name      the unit's name in LGD today
  dist_lgd_now  the district LGD puts it in today (it may differ from the layer's own district column: units moved
                to new districts)
  dtname_now    that district's name
  lgd_date      the date of LGD's list used
so a unit in a district created since can be found under its new district, and a retired one is marked.

Sources: the layer's own parquet (catalog.json), and LGD's daily lists (ramSeraph/opendata, release
lgd-parquet-latest, each checked against its sha256). Gram panchayats: LGD's village-level panchayats
(pri_local_bodies), their district from LGD's village-to-panchayat list (gp_mapping).

Steps (LAYER is a key of LAYERS):
    python3 -u scripts/bake_lgd_status.py LAYER fetch     # the layer's parquet + LGD's lists into the work folder
    python3 -u scripts/bake_lgd_status.py LAYER bake      # parquet with the status columns, and the layer's formats
    python3 -u scripts/bake_lgd_status.py LAYER upload    # new content-versioned keys (md5-skipped)
    python3 -u scripts/bake_lgd_status.py LAYER register  # patch the catalog entry in place
Layers whose tiles are not baked here (tiles: 'rebake') then get them from the new parquet with
    python3 -u scripts/rebake_tiles.py LAYER             # popup fields: rebake_tiles.POPUP_FIELDS

Idempotent: fetch keeps what it has (delete the work folder's lgd/ to take newer lists), bake rewrites the same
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
STATUS_TILE_FIELDS = ['lgd_status', 'lgd_name', 'dist_lgd_now', 'dtname_now']
RAMSERAPH = 'https://github.com/ramSeraph/indian_admin_boundaries/releases/tag/'
VILLAGE_LEVEL_PANCHAYATS = ('gram panchayat', 'village panchayat', 'grama panchayat', 'halqa panchayat',
                            'gaon panchayat', 'mandal panchayat', 'commune panchayat')


def credit(tag: str) -> dict:
    return {'primary': {'name': 'Local Government Directory (LGD), boundaries from NIC Bharatmaps',
                        'url': 'https://bharatmaps.gov.in/'},
            'publisher': {'name': 'ramSeraph/indian_admin_boundaries', 'url': RAMSERAPH + tag}}


def plain_list(dataset: str, code: str, name: str) -> str:
    """An LGD list with its own district columns, as (code, name, dist, dname, state)."""
    return (f"SELECT DISTINCT ON ({code}::BIGINT) {code}::BIGINT AS code, {name} AS name, "
            f"district_code::INTEGER AS dist, district_name AS dname, state_name AS state FROM read_parquet('{{{dataset}}}')")


LAYERS = {
    'lgd_subdistricts': {
        'code': 'subdt_lgd', 'dist': 'dist_lgd', 'unit': 'sub-districts', 'what': 'tehsil / taluk / mandal',
        'edition': 'December 2023', 'lists': ['subdistricts'],
        'lgd_sql': plain_list('subdistricts', 'subdistrict_code', 'subdistrict_name'),
        'basename': 'LGD_Subdistricts', 'r2_prefix': 'admin/subdistricts', 'formats': list(EXT), 'tiles': 'own',
        'tile_fields': ['sdtname', 'subdt_lgd', 'dtname', 'dist_lgd', 'stname', 'state_lgd', 'sdtcode11',
                        'dtcode11', 'stcode11', 'lgd_status', 'dist_lgd_now', 'dtname_now'],
        'attribution': credit('subdistricts'),
    },
    'lgd_blocks': {
        'code': 'block_lgd', 'dist': 'dist_lgd', 'unit': 'blocks', 'what': 'community development blocks',
        'edition': 'December 2023', 'lists': ['blocks'],
        'lgd_sql': plain_list('blocks', 'block_code', 'block_name'),
        'basename': 'LGD_Blocks', 'r2_prefix': 'admin/blocks', 'formats': ['parquet', 'geojson', 'kml', 'shapefile'],
        'tiles': 'rebake', 'attribution': credit('blocks'),
    },
    'lgd_panchayats': {
        'code': 'gp_code', 'dist': 'dt_lgd', 'unit': 'gram panchayats', 'what': 'village-level panchayats',
        'edition': 'December 2023', 'lists': ['pri_local_bodies', 'gp_mapping'],
        'lgd_sql': ("SELECT p.local_body_code::BIGINT AS code, any_value(p.local_body_name) AS name, "
                    "mode(m.district_code::INTEGER) AS dist, mode(m.district_name) AS dname, "
                    "any_value(p.state_name) AS state "
                    "FROM read_parquet('{pri_local_bodies}') p "
                    "LEFT JOIN read_parquet('{gp_mapping}') m ON m.local_body_code = p.local_body_code "
                    "WHERE lower(p.local_body_type_name) IN ("
                    + ', '.join(f"'{t}'" for t in VILLAGE_LEVEL_PANCHAYATS) + ") GROUP BY 1"),
        'basename': 'LGD_panchayats', 'r2_prefix': 'admin/panchayats', 'formats': ['parquet', 'shapefile'],
        'tiles': 'rebake', 'attribution': credit('panchayats'),
    },
    'lgd_villages': {
        'code': 'vil_lgd', 'dist': 'dist_lgd', 'unit': 'villages', 'what': 'revenue villages',
        'edition': 'December 2024', 'lists': ['villages'],
        'lgd_sql': plain_list('villages', 'village_code', 'village_name'),
        'basename': 'LGD_Villages', 'r2_prefix': 'admin/villages', 'formats': ['parquet', 'shapefile'],
        'tiles': 'rebake', 'attribution': credit('villages'),
    },
}


def work(layer: str) -> Path:
    return pipeline.work_dir(f'lgd_status/{layer}', 'LGD_STATUS_WORK')


def list_paths(layer: str) -> dict[str, Path]:
    return {name: work(layer) / 'lgd' / f'{name}.parquet' for name in LAYERS[layer]['lists']}


# ── the status columns ───────────────────────────────────────────────────────

def lgd_cte(cfg: dict, lists: dict[str, Path]) -> str:
    return cfg['lgd_sql'].format(**{k: str(v) for k, v in lists.items()})


def status_sql(cfg: dict, src: Path, lists: dict[str, Path], out: Path, lgd_date: str) -> str:
    """COPY the layer with the status columns appended; every source row once, every source column as is. The
    layer's code may be a number or text ('' or 0: no code)."""
    code = f"TRY_CAST(s.{cfg['code']} AS BIGINT)"
    return f"""
        COPY (
          WITH lgd AS ({lgd_cte(cfg, lists)})
          SELECT s.*,
                 CASE WHEN {code} IS NULL OR {code} = 0 THEN 'no_code'
                      WHEN l.code IS NULL THEN 'not_in_lgd' ELSE 'current' END AS lgd_status,
                 l.name AS lgd_name, l.dist AS dist_lgd_now, l.dname AS dtname_now,
                 '{lgd_date}' AS lgd_date
          FROM read_parquet('{src}') s
          LEFT JOIN lgd l ON l.code = {code} AND {code} <> 0
        ) TO '{out}' (FORMAT PARQUET)"""


def stats(con, cfg: dict, out: Path, lists: dict[str, Path]) -> dict:
    code, dist = f"TRY_CAST({cfg['code']} AS BIGINT)", cfg['dist']
    by = dict(con.execute(f"SELECT lgd_status, count(*) FROM '{out}' GROUP BY 1").fetchall())
    cte = lgd_cte(cfg, lists)
    missing, total = con.execute(f"""
        WITH lgd AS ({cte}) SELECT count(*) FILTER (WHERE s.c IS NULL), count(*)
        FROM (SELECT DISTINCT code FROM lgd) l LEFT JOIN (SELECT DISTINCT {code} AS c FROM '{out}') s ON s.c = l.code
        """).fetchone()
    moved = con.execute(f"SELECT count(DISTINCT {code}) FROM '{out}' "
                        f"WHERE lgd_status = 'current' AND {dist} <> dist_lgd_now").fetchone()[0]
    not_drawn = [r[0] for r in con.execute(f"""
        WITH lgd AS ({cte}) SELECT l.state FROM lgd l
        LEFT JOIN (SELECT DISTINCT {code} AS c FROM '{out}') s ON s.c = l.code
        GROUP BY l.state HAVING count(s.c) = 0 ORDER BY l.state""").fetchall()]
    rows = con.execute(f"SELECT count(*) FROM '{out}'").fetchone()[0]
    return {'rows': rows, 'current': by.get('current', 0), 'not_in_lgd': by.get('not_in_lgd', 0),
            'no_code': by.get('no_code', 0), 'lgd_missing': missing, 'lgd_total': total, 'moved': moved,
            'states_not_drawn': not_drawn}


def joined(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def notes(cfg: dict, s: dict) -> str:
    u = cfg['unit']
    gaps = (f" None are drawn for {joined(s['states_not_drawn'])}." if s.get('states_not_drawn') else '')
    return (f"All {u} ({cfg['what']}) as NIC Bharatmaps mapped them to LGD codes in {cfg['edition']} "
            f"(compiled by ramSeraph, CC0): {s['rows']:,} shapes, as published. Checked against LGD's list of "
            f"{s['lgd_date']} ({s['lgd_total']:,} {u}): {s['current']:,} shapes are units LGD still lists, "
            f"{s['not_in_lgd']:,} are units it no longer lists and {s['no_code']:,} have no LGD code; "
            f"{s['lgd_missing']:,} {u} on LGD's list are not drawn, and {s['moved']:,} drawn ones now sit in "
            f"another district (a new one, mostly).{gaps} Columns from LGD's current list: lgd_status (current, "
            f"not_in_lgd or no_code), lgd_name, dist_lgd_now and dtname_now (the district LGD puts the unit in "
            f"today) and lgd_date. Full LGD code chain for joining to districts, states and other levels.")


# ── steps ────────────────────────────────────────────────────────────────────

def fetch(layer: str) -> None:
    w = work(layer)
    import bake_formats
    bake_formats.fetch_layer_file(CATALOG, layer, 'parquet', w / 'src.parquet')
    index = None
    for name, dest in list_paths(layer).items():
        if dest.exists():
            continue
        index = index or json.loads(curl(LGD_INDEX))
        meta = index['datasets'][name]['daily']
        data = curl(meta['file']['url'])
        if hashlib.sha256(data).hexdigest() != meta['file']['sha256']:
            raise RuntimeError(f"LGD's {name} list does not match its sha256")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.with_suffix('.meta.json').write_text(json.dumps(meta))
        tmp = dest.with_suffix('.tmp')
        tmp.write_bytes(data)
        tmp.replace(dest)
    pipeline.log(f'{layer}: fetch done')


def bake(layer: str) -> dict:
    cfg, w = LAYERS[layer], work(layer)
    out = w / 'out'
    out.mkdir(parents=True, exist_ok=True)
    lists = list_paths(layer)
    lgd_date = min(json.loads(p.with_suffix('.meta.json').read_text())['observed_on'] for p in lists.values())
    con = pipeline.make_con(temp_dir=str(w / 'tmp'))
    tmp_joined = out / 'joined.parquet'
    con.execute(status_sql(cfg, w / 'src.parquet', lists, tmp_joined, lgd_date))
    path = pipeline.layer_paths(out, cfg['basename'], EXT)
    _, prop_cols = pipeline.rebake_flatten_bbox(tmp_joined, path['parquet'], con)
    s = {**stats(con, cfg, path['parquet'], lists), 'lgd_date': lgd_date}
    src_rows = con.execute(f"SELECT count(*) FROM '{w / 'src.parquet'}'").fetchone()[0]
    if s['rows'] != src_rows:
        raise RuntimeError(f'{layer}: {s["rows"]} rows out, {src_rows} in')
    files = write_formats(con, cfg, path, prop_cols, layer)
    summary = {**s, **files}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k != 'sizes'}, indent=2))
    return summary


def write_formats(con, cfg: dict, path: dict[str, Path], prop_cols: list[str], layer: str) -> dict:
    """The layer's download formats (and its tiles when baked here). GeoJSON is written as the shapefile's
    source even where it is not published."""
    import bake_formats
    if cfg['tiles'] == 'own':
        return bake_formats.write_all_formats(con, path, layer, prop_cols, cfg['tile_fields'])
    from bake_extracts import write_kml_from_geojson
    from bake_whole_layer import write_geojson_whole
    pipeline.log(f'  {layer}: geojson')
    write_geojson_whole(con, path['parquet'], path['geojson'])
    if 'kml' in cfg['formats']:
        pipeline.log(f'  {layer}: kml')
        write_kml_from_geojson(path['geojson'], layer, path['kml'])
    pipeline.log(f'  {layer}: shapefile')
    bake_formats.shapefile_zip_from_geojson(path['geojson'], path['shapefile'],
                                            bake_formats.short_field_names(prop_cols))
    return pipeline.sizes_and_names({f: path[f] for f in cfg['formats']})


def published(cfg: dict) -> dict[str, str]:
    return {f: EXT[f] for f in (list(EXT) if cfg['tiles'] == 'own' else cfg['formats'])}


def upload(layer: str) -> None:
    cfg, out = LAYERS[layer], work(layer) / 'out'
    names = pipeline.upload_layer(out, cfg['basename'], published(cfg), cfg['r2_prefix'])
    if names != json.loads((out / 'summary.json').read_text())['names']:
        raise RuntimeError(f'{layer}: uploaded names differ from the bake summary')
    pipeline.log(f'{layer}: uploaded {names}')


def catalog_entry(prev: dict, cfg: dict, s: dict) -> dict:
    """The previous entry with the files this bake wrote (no upstream_url: bharatlas's bake), rows, notes and
    the credit to NIC via ramSeraph; formats it did not write (tiles rebaked separately, downloads not
    published) and everything else (source, licence, fetched_at, source_check) as they were."""
    baked = set(s['names'])
    blocks = pipeline.format_blocks(EXT, s['names'], s['sizes'], f"{pipeline.R2_PUBLIC}/{cfg['r2_prefix']}")
    return {**{k: v for k, v in prev.items() if k not in baked}, **blocks, 'rows': s['rows'],
            'attribution': cfg['attribution'], 'notes': notes(cfg, s)}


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
