#!/usr/bin/env python3
"""
Publish bengaluru_lake_drain_buffers: the one layer bake_bengaluru_buffers.py makes, in every download format.

    python3 -u scripts/bake_bengaluru_buffers.py              # first: the data, into data/work/bengaluru_buffers
    python3 -u scripts/publish_bengaluru_buffers.py bake      # parquet (flat bbox, Hilbert order), downloads, map tiles
    python3 -u scripts/publish_bengaluru_buffers.py register  # patch catalog.json and the manifest in place
    python3 -u scripts/publish_bengaluru_buffers.py upload    # md5-skip uploads to R2 (R2 creds in env)

Idempotent: a file newer than what it is made from is not made again, uploads skip on an md5 match, and register
patches by layer id. COURTS_CHECKED is the day someone last looked for a court order on either rule: look again, and
change it, before each release.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_bengaluru_buffers as buffers  # noqa: E402
import bake_filter_stats  # noqa: E402
import pipeline  # noqa: E402
from ingest_ramseraph import reviewed_terms  # noqa: E402

LAYER_ID = 'bengaluru_lake_drain_buffers'
SOURCE = 'K-GIS, KSRSAC, KLCDA/EMPRI'
COURTS_CHECKED = '25 December 2026'
FORMATS = ('parquet', 'pmtiles', 'geojson', 'kml', 'shapefile')
MAX_ZOOM = 15       # a tile step of about 30 cm: the narrowest buffer is 1 m
# What a pop-up shows and a lookup by place answers with, most useful first (a pop-up lists ten)
TILE_FIELDS = ['kind', 'name', 'buffer_m', 'check_m', 'sure', 'why', 'drain_class', 'acres', 'recorded_acres',
               'survey_numbers']
CHOROPLETH = {
    'column': 'kind', 'label': 'What is here',
    'classes': [{'value': 'Lake', 'color': '#2B6CB0'}, {'value': 'Drain', 'color': '#6B3FA0'},
                {'value': 'Lake buffer', 'color': '#F28C28'}, {'value': 'Drain buffer', 'color': '#B0479E'},
                {'value': 'Possible drain buffer', 'label': 'Possible drain buffer: no survey plot found',
                 'color': '#DDB3D6'},
                {'value': 'Get it checked', 'label': 'Get it checked: a buffer, or a wider one, may apply',
                 'color': '#F2D16B'},
                {'value': 'Not known', 'label': 'Not known: ask the survey office'}],
}
TAGS = ['bangalore', 'bengaluru', 'buffer zone', 'lake buffer', 'rajakaluve', 'raja kaluve', 'storm water drain',
        'stormwater drain', 'nala', 'kere', 'tank', 'no construction zone', 'setback', 'KTCDA', 'BBMP', 'GBA', 'BDA',
        'ಕೆರೆ', 'ರಾಜಕಾಲುವೆ']
SPEC = pipeline.LayerSpec(
    LAYER_ID, 'Lake and drain buffers, Bengaluru (2026)', 'areas',
    'Lakes and storm water drains (rajakaluve) of Bengaluru Urban with the no-build buffer the law sets for each, and '
    'where a wider one may apply or the answer is not known. A guide, not proof.',
    'water', SOURCE, reviewed_terms(LAYER_ID)[0],
    {'name': 'K-GIS and KSRSAC, Government of Karnataka; KLCDA/EMPRI and OpenCity; India-WRIS',
     'url': 'https://kgis.ksrsac.in/kgis/'},
    'Bengaluru_Lake_Drain_Buffers', 'water/bengaluru-lake-drain-buffers', TAGS, as_built=True)


def bake(made: Path | None = None, out_dir: Path | None = None) -> dict:
    from bake_formats import write_all_formats
    made = made or buffers.WORK / 'layer.parquet'
    path = pipeline.layer_paths(out_dir or SPEC.out_dir, SPEC.basename, SPEC.exts)
    path['parquet'].parent.mkdir(parents=True, exist_ok=True)
    con = pipeline.make_con()
    if not all(pipeline.is_fresh(p, made, Path(__file__)) for p in path.values()):
        with pipeline.atomic_output(path['parquet']) as part:
            pipeline.rebake_flatten_bbox(made, part)
        columns = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{path['parquet']}'").fetchall()
                   if 'GEOMETRY' not in r[1] and r[0] not in ('xmin', 'ymin', 'xmax', 'ymax')]
        write_all_formats(con, path, LAYER_ID, columns, TILE_FIELDS, max_zoom=MAX_ZOOM)
    kinds = dict(con.execute(f"SELECT kind, count(*) FROM '{path['parquet']}' GROUP BY 1 ORDER BY 1").fetchall())
    no_class = con.execute(f"SELECT count(*) FROM '{path['parquet']}' WHERE kind = 'Drain' AND buffer_m IS NULL"
                           ).fetchone()[0]
    published = {f: p for f, p in path.items() if not pipeline.over_format_limit(f, p.stat().st_size)}
    prev = json.loads(SPEC.summary.read_text()) if SPEC.summary.exists() else {}
    summary = {'rows': sum(kinds.values()), 'kinds': kinds, 'no_class': no_class, **pipeline.sizes_and_names(published)}
    same = prev.get('names') == summary['names']
    summary['baked_at'] = prev['baked_at'] if same else pipeline.now_iso()
    layer = {'id': LAYER_ID, 'rows': summary['rows'], 'parquet': {
        'url': f"{pipeline.R2_PUBLIC}/{SPEC.r2_prefix}/{summary['names']['parquet']}",
        'bytes': summary['sizes']['parquet']}}
    if not bake_filter_stats.is_fresh(bake_filter_stats.STATS_DIR / f'{LAYER_ID}.json', layer):
        if not bake_filter_stats.bake_layer(layer, read=path['parquet']):
            raise RuntimeError('no complete filter stats; run the bake again')
    pipeline.write_json(SPEC.summary, summary)
    pipeline.log(json.dumps(summary, indent=1))
    return summary


def notes(summ: dict) -> str:
    n = summ['kinds']
    return ' '.join([
        'A guide, not proof. A licensed surveyor and the survey office have the final word on any plot.',
        f'{n["Lake"]:,} lakes and {n["Drain"]:,} drain plots of Bengaluru Urban district.',
        'How to read it: check the whole plot, not one point. "Lake buffer" and "Drain buffer" are drawn from survey '
        'plots, by the widths in the rules. The rules allow no building there, except public works with approval. '
        '"Possible drain buffer" is beside a drain on the 2022 map that has no survey plot. The drain rule speaks of '
        'drains in the revenue records, so it may not apply there. "Get it checked" is where a buffer, or a wider one, '
        f'may apply. {summ["no_class"]:,} of the {n["Drain"]:,} drain plots have no known class, mostly because the 2022 '
        'map covers only the city, so no buffer is drawn beside them, only "Get it checked" up to 15 m. "Not known" is '
        'where survey plots are missing, a recorded lake or mapped water is not drawn, or a river runs. A place with none '
        'of these is not proved safe.',
        'Lakes: Karnataka Act 19 of 2026, in force from 18 February 2026, sets the buffer by the area of the lake in the '
        'revenue records: none up to 0.05, 1 m up to 0.10, 3 m up to 1, 6 m up to 10, 12 m up to 25, 24 m up to 100 and '
        '30 m above that. The Act gives these sizes "in acre/gunta" and does not explain it; they are read as acres here, '
        'which never gives a narrower buffer.',
        'Drains: notification UDD 468 MNJ 2025(E) of 15 October 2025 sets 15 m on each side of a primary drain, 10 m for '
        'a secondary and 5 m for a tertiary one, from the edge of the drain in the revenue records.',
        f'Both rules have been challenged in court. When last checked, on {COURTS_CHECKED}, no order stopping either was '
        'found.',
        'How it is made: lakes and drains are the plots marked as tank, stream or canal in the K-GIS survey maps (copy by '
        'ramSeraph/indian_cadastrals). The class of a drain is from the KSRSAC storm water drains map of 2022, and the '
        'recorded areas and names of lakes are from the lake inventory of KLCDA/EMPRI (2018), both on OpenCity as public '
        'domain. Where the drawn and recorded areas of a lake differ, the wider buffer is used. For 16 lakes the official '
        'area on the 2015 lake survey sheets of the Survey Department is used. Mapped water is from India-WRIS.',
        'Columns: buffer_m is the buffer drawn and check_m the widest that may apply, in metres from the edge drawn. sure '
        'is how sure the answer is (good, fair or doubtful) and why gives the reason. acres is measured from the plots; '
        'for "Not known" it is the recorded area of the lake or the area of the mapped water. survey_numbers gives the '
        'LGD village code and survey number of each plot. A drain with basis "mapped line" has no survey plot: its buffer '
        'starts from the middle of the drain, so it may be too narrow, and its check_m adds half the likely width of the '
        'drain. Edges are kept to within 10 cm.',
        'K-GIS allows no commercial use of its data, so this layer is for non-commercial use only.',
    ])


def catalog_entry(summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    entry = {
        'id': LAYER_ID, 'level': SPEC.level_key, 'source': SOURCE, 'rows': summ['rows'],
        **pipeline.format_blocks(FORMATS, summ['names'], summ['sizes'], f'{r2_public}/{SPEC.r2_prefix}'),
        'licence': SPEC.licence,
        'attribution': {'primary': dict(SPEC.attribution),
                        'publisher': {'name': 'bharatlas', 'url': 'https://bharatlas.com'}},
        'category': SPEC.category, 'provenance': 'curated', 'fetched_at': summ['baked_at'], 'notes': notes(summ),
        'tags': list(TAGS), 'choropleth': CHOROPLETH, 'requested_by': {'name': 'Subbaiah TS'},
        'source_check': {'method': 'manual', 'url': 'https://data.opencity.in/dataset/bengaluru-stormwater-drains-maps',
                         'reason': 'data.opencity.in answers scripts with a Cloudflare challenge', 'fingerprint': None,
                         'checked_at': None, 'changed_at': None}}
    entry['refresh'] = refresh_block(entry, prev, summ['baked_at'])
    return entry


def register(catalog: Path = pipeline.CATALOG_PATH, manifest: Path = pipeline.MANIFEST_PATH,
             summary: Path | None = None) -> None:
    SPEC.register(catalog_entry, lambda summ, _r2: SPEC.manifest_row(summ, notes(summ)), catalog, manifest, summary)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    pipeline.run_cli(SPEC, {'bake': lambda _a: bake(), 'register': lambda _a: register()}, doc=__doc__)
