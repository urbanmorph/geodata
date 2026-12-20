#!/usr/bin/env python3
"""
Bake livingatlas_wards: the ward maps of the towns no other ward map bharatlas publishes holds (Agartala,
Aizawl, Imphal, Kohima, Srinagar, Warangal, Thanjavur and others), from Esri India's Living Atlas as
ramSeraph/indianopenmaps (DataMeet) republishes it (LivingAtlas_Wards, CC0 1.0 from the compiler).

Living Atlas holds about 150 towns' ward maps. Most are towns the all-India ward map (sbm_wards) or a city ward map
already has, often with older wards (built on the 2011 census wards), so only a town whose wards mostly lie
outside every other ward map is taken: fewer than HELD_SHARE of its wards' centres inside another map. The
test is run against the ward maps published when the layer is baked, so a town another map comes to hold
leaves this layer at its next bake. The layer is a multi-town ward map like sbm_wards: the search reads its
towns and wards (scripts/build_town_index.py MULTI_TOWN).

Every row and column of the towns taken stays as published, with the source's own sub-layer name (`layer`).
Each town's map came from a different source, so each fills different columns (town name in townname_1 or
TownName, ward number in sourcewardcode_1, wardcode or SourceWardCode).

Usage:
    python3 -u scripts/bake_livingatlas_wards.py pull       # the release asset, cached with its sha256
    python3 -u scripts/bake_livingatlas_wards.py bake       # pick the towns, write every format
    python3 -u scripts/bake_livingatlas_wards.py upload     # md5-skip uploads to R2
    python3 -u scripts/bake_livingatlas_wards.py register   # patch catalog + manifest

Idempotent: the asset and the compared ward maps are cached, uploads skip on an md5 match and register
patches by layer id.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
from pipeline import log, make_con  # noqa: E402

LAYER_ID = 'livingatlas_wards'
CATEGORY = 'city-wards'
BASENAME = 'LivingAtlas_Wards'
R2_PREFIX = 'boundaries/livingatlas-wards'
RELEASE_API = 'https://api.github.com/repos/ramSeraph/indian_admin_boundaries/releases/tags/urban'
ASSET = 'LivingAtlas_Wards.parquet'
ASSET_URL = f'https://github.com/ramSeraph/indian_admin_boundaries/releases/download/urban/{ASSET}'
RAW = pipeline.work_dir(LAYER_ID, 'LIVINGATLAS_WORK')
CATALOG = ROOT / 'catalog.json'
MANIFEST = ROOT / 'scripts' / 'external-ingested.json'
OUT_DIR = ROOT / 'data' / 'baked' / R2_PREFIX
SUMMARY = ROOT / 'data' / f'{LAYER_ID}.summary.json'
EXT = pipeline.ALL_FORMATS
SOURCE = 'Esri India Living Atlas'
LICENCE = 'CC0-1.0'
ATTRIBUTION = {'name': 'Esri India Living Atlas',
               'url': 'https://www.esri.in/en-in/products/about-arcgis/living-atlas/overview'}
VIA = {'name': 'ramSeraph/indianopenmaps (DataMeet)',
       'url': 'https://github.com/ramSeraph/indian_admin_boundaries/releases/tag/urban'}
HELD_SHARE = 0.2   # a town with this share of its wards' centres inside another ward map is held there
# The columns that name a ward and its town in one source or another: the map's popups and the search read these.
TILE_FIELDS = ('layer', 'townname_1', 'TownName', 'state_1', 'State', 'sourcewardcode_1', 'SourceWardCode', 'wardcode',
               'ward_code', 'sourcewardname_1', 'wardname', 'ward_lgd_name_1', 'wardlgdname', 'Ward_LGD_Name', 'zone',
               'ZoneName')
TOWN = 'coalesce(townname_1, TownName, town_name)'
STATE = 'coalesce(state_1, State)'
BASE_TAGS = ['Living Atlas', 'Esri India', 'ward boundaries', 'municipal wards', 'town wards', 'ulb wards']


# ── pull ─────────────────────────────────────────────────────────────────────

def pull(raw: Path = RAW, now: str | None = None) -> dict:
    """The release asset, fetched once; its updated_at and size from the release, its sha256 from the bytes."""
    asset = next(a for a in pipeline.get_json(RELEASE_API)['assets'] if a['name'] == ASSET)
    path = raw / ASSET
    pipeline.download(ASSET_URL, path)
    got = {'updated_at': asset['updated_at'], 'size': asset['size'], 'path': str(path),
           'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    return pipeline.save_pull_record(raw / 'pull.json', got, now)


# ── which towns ──────────────────────────────────────────────────────────────

def other_ward_maps(catalog: dict) -> list[str]:
    """Every ward map but this one (a city-wards layer with "wards" in its id; not a zone, corporation or planning
    authority boundary, which cover a town without its wards): the maps a town here must not already be on."""
    return [lyr['id'] for lyr in catalog['layers'] if lyr.get('category') == CATEGORY and lyr['id'] != LAYER_ID
            and 'wards' in lyr['id'].split('_')]


def new_towns(cover: dict[str, tuple[int, int]]) -> list[str]:
    """The sub-layers (one per town) whose wards mostly lie outside every other ward map: {layer: (wards,
    wards whose centre another map holds)}."""
    return sorted(lyr for lyr, (n, held) in cover.items() if held < HELD_SHARE * n)


def coverage(con, src: Path, maps: dict[str, Path]) -> dict[str, tuple[int, int]]:
    """Each sub-layer's ward count and how many of its wards' centres lie inside a ward of another map."""
    con.execute('INSTALL spatial; LOAD spatial;')
    # through WKB: the maps tag their coordinates differently (EPSG:4326, EPSG:4979, OGC:CRS84), all lon/lat
    shapes = ' UNION ALL '.join(
        f"SELECT ST_GeomFromWKB(ST_AsWKB({_geom(con, path)})) AS g FROM '{path}'" for path in maps.values())
    con.execute(f"CREATE OR REPLACE TEMP TABLE others AS SELECT g FROM ({shapes}) "
                "WHERE try(ST_Intersects(g, ST_Point(0, 0))) IS NOT NULL")  # a shape GEOS cannot read is left out
    con.execute(f"""CREATE OR REPLACE TEMP TABLE la AS SELECT row_number() OVER () rid, layer,
                    ST_Point((bbox.xmin + bbox.xmax) / 2, (bbox.ymin + bbox.ymax) / 2) p FROM '{src}'""")
    rows = con.execute("""SELECT la.layer, count(*), count(h.rid) FROM la
                          LEFT JOIN (SELECT DISTINCT la.rid FROM la JOIN others o ON ST_Intersects(o.g, la.p)) h
                          USING (rid) GROUP BY 1""").fetchall()
    return {lyr: (n, held) for lyr, n, held in rows}


def _geom(con, path: Path) -> str:
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{path}'").fetchall()]
    return 'geometry' if 'geometry' in cols else 'geom'


def ward_maps(catalog: dict) -> dict[str, Path]:
    """The other ward maps' parquets, fetched once each (by their content-versioned name)."""
    import bake_formats
    out = {}
    for lid in other_ward_maps(catalog):
        layer = next(x for x in catalog['layers'] if x['id'] == lid)
        url = (layer.get('parquet') or {}).get('url')
        if url:
            out[lid] = bake_formats.fetch_layer_file(CATALOG, lid, 'parquet', RAW / 'maps' / Path(url).name)
    return out


# ── bake ─────────────────────────────────────────────────────────────────────

def bake(out_dir: Path = OUT_DIR) -> dict:
    import tempfile

    import bake_formats

    got = json.loads((RAW / 'pull.json').read_text())
    src = Path(got['path'])
    con = make_con()
    cover = coverage(con, src, ward_maps(json.loads(CATALOG.read_text())))
    towns = new_towns(cover)
    log(f'{len(towns)} of {len(cover)} towns on no other ward map')
    out_dir.mkdir(parents=True, exist_ok=True)
    path = {fmt: out_dir / f'{BASENAME}.{ext}' for fmt, ext in EXT.items()}
    picked = ', '.join("'" + t.replace("'", "''") + "'" for t in towns)
    with tempfile.TemporaryDirectory(prefix='livingatlas_') as tmp:
        table = Path(tmp) / 'wards.parquet'
        con.execute(f"COPY (SELECT * FROM '{src}' WHERE layer IN ({picked})) TO '{table}' (FORMAT PARQUET)")
        rows, prop_cols = pipeline.rebake_flatten_bbox(table, path['parquet'])
    by_town = {t: [st, n] for t, st, n in con.execute(
        f"SELECT {TOWN}, any_value({STATE}), count(*) FROM '{path['parquet']}' GROUP BY 1 ORDER BY 1").fetchall()}
    log(f'{rows} wards: {by_town}')
    files = bake_formats.write_all_formats(con, path, LAYER_ID, prop_cols, TILE_FIELDS)
    summary = {'rows': rows, 'towns': by_town, 'source_towns': len(cover),
               'coverage': {t: list(cover[t]) for t in towns}, 'pull': got, **files}
    pipeline.write_json(SUMMARY, summary)
    return summary


# ── register ─────────────────────────────────────────────────────────────────

def description() -> str:
    return ('Ward boundaries of the towns no other ward map here has, among them the capitals Agartala, Aizawl, '
            'Imphal, Itanagar and Kohima, and Srinagar, Warangal and Thanjavur, from Esri India\'s Living Atlas.')


def notes(summ: dict) -> str:
    towns = ', '.join(f'{t} ({n})' for t, (_, n) in sorted(summ['towns'].items()))
    return ('Compiled by Esri India in its Living Atlas and republished by ramSeraph/indianopenmaps (DataMeet) '
            '(LivingAtlas_Wards, CC0 1.0 from the compiler; Esri India states no licence on the release). '
            f'Living Atlas has {summ["source_towns"]} towns\' ward maps; this layer holds the '
            f'{len(summ["towns"])} towns whose wards '
            f'mostly lie on no other ward map here (fewer than {HELD_SHARE:.0%} of their wards inside one), checked '
            'against the ward maps published when it was baked. Many Living Atlas maps are older than the '
            'all-India ward map, built on the 2011 census wards; the towns another map has are left to it. '
            'Each town\'s map came from a different source, so each fills different columns: the town in '
            'townname_1 or TownName, the ward number in sourcewardcode_1, wardcode or SourceWardCode, and the '
            'source\'s sub-layer in layer. Every row and column is as published. '
            f'Towns (wards): {towns}.')


def tags(summ: dict) -> list[str]:
    states = sorted({st for st, _ in summ['towns'].values() if st})
    return [*BASE_TAGS, *sorted(summ['towns']), *states]


def catalog_entry(summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    got = summ['pull']
    entry = {'id': LAYER_ID, 'level': LAYER_ID, 'source': SOURCE, 'rows': summ['rows'],
             **pipeline.format_blocks(EXT, summ['names'], summ['sizes'], f'{r2_public}/{R2_PREFIX}')}
    entry.update({'licence': LICENCE, 'attribution': {'primary': dict(ATTRIBUTION), 'publisher': dict(VIA)},
                  'category': CATEGORY, 'provenance': 'curated', 'notes': notes(summ), 'tags': tags(summ),
                  'fetched_at': got['pulled_at'],
                  'source_check': {'method': 'github_release', 'url': ASSET_URL,
                                   'fingerprint': f'updated_at={got["updated_at"]} size={got["size"]}',
                                   'checked_at': got['pulled_at'], 'changed_at': got['updated_at']}})
    entry['refresh'] = refresh_block(entry, prev, got['pulled_at'])
    return entry


SPEC = pipeline.LayerSpec(LAYER_ID, 'Urban wards, more towns (Esri India Living Atlas)', 'wards', description(),
                          CATEGORY, SOURCE, LICENCE, ATTRIBUTION, BASENAME, R2_PREFIX, BASE_TAGS,
                          source_url=ASSET_URL, source_org='Esri India Living Atlas, via ramSeraph/indianopenmaps',
                          as_built=True)


def register(catalog_path: Path = CATALOG, manifest_path: Path = MANIFEST,
             summary_path: Path = SUMMARY, r2_public: str | None = None) -> None:
    """Patch catalog.json + the manifest in place (never rebuild). Idempotent."""
    def row(summ: dict, _r2: str) -> dict:
        return SPEC.manifest_row(summ, notes(summ), version={'source_version': f'sha256 {summ["pull"]["sha256"][:12]}'})
    SPEC.register(catalog_entry, row, catalog_path, manifest_path, summary_path, r2_public)


def main() -> None:
    pipeline.run_cli(SPEC, {'pull': lambda a: log(json.dumps(pull(), indent=2)), 'bake': lambda a: bake(),
                            'register': lambda a: register()}, doc=__doc__)


if __name__ == '__main__':
    main()
