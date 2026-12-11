#!/usr/bin/env python3
"""
Add a location_check column to a published point layer. It says whether each point lies in India and in the
state its own row names, or sits on a coordinate that many rows share. The source columns stay exactly as
published, geometry included: nothing is moved, dropped or cleaned. The new column is the only change.

  location_check   ok             inside India and inside the state the row names
                   outside_state  inside India, in another state (or in no state polygon)
                   outside_india  not within India's outline
                   city_centre    CITY_CENTRE_MIN or more rows share exactly this coordinate (geocoded to a
                                  town or locality, not the building)
                   state_unknown  the row's state name matches no LGD state (listed in the summary), so its
                                  state cannot be checked
Precedence, when several apply: outside_india > outside_state > city_centre > state_unknown > ok. The worst
fault wins: a wrong state is a bigger error than an approximate point in the right state.

CITY_CENTRE_MIN = 5, from the nhp_hospitals data (December 2026). Stacks of identical coordinates fall about
threefold per step from 2 to 4 (706, 222, 104 stacks), then flatten into a long tail (42, 30, 40, 16, 19, 20 ...
up to 68 hospitals on one point): the mark of place-name geocodes. From 5 up, two thirds or more of stacks span
several PIN codes. Pairs and triples are often one campus or street.

Spatial tests use LGD state polygons (lgd_states) and India's outline (india_boundary), both from the
catalog. State names are matched after normalising case, '&' and punctuation, with explicit aliases for
renamed, merged and split states (ALIASES).

Steps (LAYER is a key of LAYERS):
    python3 -u scripts/bake_location_check.py LAYER fetch     # source parquet, states, outline into the work folder
    python3 -u scripts/bake_location_check.py LAYER bake      # parquet with location_check, every format, tiles
    python3 -u scripts/bake_location_check.py LAYER upload    # new content-versioned keys (md5-skipped)
    python3 -u scripts/bake_location_check.py LAYER register  # patch the catalog entry and level_meta in place
A fresh ingest of the layer (ingest_ramseraph.py) is followed by these four steps again.

Idempotent: fetch keeps what it has, bake rewrites the same files from the same inputs (a parquet that
already has location_check gets it replaced, not duplicated), upload skips unchanged files, register writes
the same entry.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
MANIFEST = HERE / 'external-ingested.json'
COLUMN = 'location_check'
VALUES = ('ok', 'outside_state', 'outside_india', 'city_centre', 'state_unknown')
CITY_CENTRE_MIN = 5
EXT = {'parquet': 'parquet', 'geojson': 'geojson', 'kml': 'kml', 'shapefile': 'shp.zip', 'pmtiles': 'pmtiles'}

# Normalised source name -> normalised LGD names a row with it may lie in.
_DNH_DD = ('dadra nagar haveli daman and diu',)
ALIASES: dict[str, tuple[str, ...]] = {
    'andaman and nicobar islands': ('andaman and nicobar',),
    'dadra and nagar haveli': _DNH_DD,            # merged with Daman and Diu in 2020
    'daman and diu': _DNH_DD,
    'dadra and nagar haveli and daman and diu': _DNH_DD,
    'jammu and kashmir': ('jammu and kashmir', 'ladakh'),        # Ladakh split from J&K in 2019
    'andhra pradesh': ('andhra pradesh', 'telangana'),           # Telangana split in 2014; Hyderabad rows say AP
    'orissa': ('odisha',),
    'pondicherry': ('puducherry',),
    'uttaranchal': ('uttarakhand',),
    'nct of delhi': ('delhi',),
    'national capital territory of delhi': ('delhi',),
}

DESCRIPTION = ('Hospitals listed in the National Health Portal directory, with category, care type, system of '
               'medicine, address and phone numbers. Each hospital has a location_check: ok, outside_state, '
               'outside_india or city_centre (a point shared by 5 or more hospitals, so the location is only '
               'approximate). Only states from Andaman and Nicobar to Maharashtra are in the source.')

LAYERS = {
    'nhp_hospitals': {
        'state_col': 'State', 'unit': 'hospitals', 'basename': 'NHP_Hospital_Directory_2025',
        'r2_prefix': 'healthcare/nhp-hospitals', 'description': DESCRIPTION,
        'tile_fields': ['Hospital_Name', 'Hospital_Category', 'Hospital_Care_Type', 'Discipline_Systems_of_Medicine',
                        'Address_Original_First_Line', 'State', 'District', 'Town', 'Pincode', 'Telephone',
                        'Emergency_Num', COLUMN],
    },
}


# ── state names ──────────────────────────────────────────────────────────────

def norm(name: str | None) -> str:
    """Lower case, '&' as 'and', punctuation as spaces, spaces collapsed."""
    text = (name or '').lower().replace('&', ' and ')
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text).split())


def lgd_states_for(name: str | None, lgd_names: list[str]) -> set[str] | None:
    """The normalised LGD state names a row naming `name` may lie in, or None when it matches none."""
    lgd = {norm(n) for n in lgd_names}
    n = norm(name)
    found = {s for s in ALIASES.get(n, (n,)) if s in lgd}
    return found or None


# ── classification ───────────────────────────────────────────────────────────

def classify(in_india: bool, point_states: set[str], row_states: set[str] | None, stack: int) -> str:
    """One row's location_check; precedence outside_india > outside_state > city_centre > state_unknown > ok."""
    if not in_india:
        return 'outside_india'
    if row_states is not None and not (point_states & row_states):
        return 'outside_state'
    if stack >= CITY_CENTRE_MIN:
        return 'city_centre'
    if row_states is None:
        return 'state_unknown'
    return 'ok'


def plain(geom: str) -> str:
    """The geometry without its CRS tag (sources tag OGC:CRS84 or EPSG:4326, both lon,lat)."""
    return f'ST_GeomFromWKB(ST_AsWKB({geom}))'


def add_location_check(con, src: Path, states: Path, india: Path, out: Path, state_col: str = 'State') -> dict:
    """Write `src` with location_check appended to `out`: every row once, every source column as is (an
    earlier location_check is replaced). Returns the summary: rows, counts per value, unmatched names."""
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{src}')").fetchall()]
    keep = ', '.join(f'"{c}"' for c in cols if c != COLUMN)
    con.execute(f"CREATE OR REPLACE TEMP TABLE _st AS SELECT STNAME, {plain('geometry')} AS g "
                f"FROM read_parquet('{states}')")
    con.execute(f"CREATE OR REPLACE TEMP TABLE _in AS SELECT ST_Union_Agg({plain('geometry')}) AS g "
                f"FROM read_parquet('{india}')")
    facts = con.execute(f"""
        WITH p AS (SELECT file_row_number AS rn, "{state_col}" AS state, {plain('geometry')} AS g,
                          count(*) OVER (PARTITION BY ST_X(geometry), ST_Y(geometry)) AS stack
                   FROM read_parquet('{src}', file_row_number = true))
        SELECT rn, state, coalesce((SELECT ST_Intersects(_in.g, p.g) FROM _in), false),
               (SELECT list(STNAME) FROM _st WHERE ST_Intersects(_st.g, p.g)), stack
        FROM p ORDER BY rn""").fetchall()
    lgd_names = [r[0] for r in con.execute('SELECT STNAME FROM _st').fetchall()]
    match = {name: lgd_states_for(name, lgd_names) for name in {f[1] for f in facts}}
    checks = [classify(in_india, {norm(s) for s in pst or []}, match[state], stack)
              for _, state, in_india, pst, stack in facts]
    con.execute(f'CREATE OR REPLACE TEMP TABLE _lc AS SELECT unnest(?::BIGINT[]) AS rn, unnest(?::VARCHAR[]) AS {COLUMN}',
                [[f[0] for f in facts], checks])
    con.execute(f"""COPY (SELECT {keep}, _lc.{COLUMN}
                          FROM read_parquet('{src}', file_row_number = true) s JOIN _lc ON _lc.rn = s.file_row_number
                          ORDER BY s.file_row_number) TO '{out}' (FORMAT PARQUET)""")
    counts = Counter(checks)
    unmatched = Counter(f[1] for f in facts if match[f[1]] is None)
    return {'rows': len(facts), 'counts': {v: counts.get(v, 0) for v in VALUES},
            'unmatched_states': dict(sorted(unmatched.items(), key=lambda kv: str(kv[0])))}


# ── the note ─────────────────────────────────────────────────────────────────

def note(s: dict) -> str:
    c = s['counts']
    parts = [f"ok ({c['ok']:,}): inside India and in the state the row names",
             f"outside_state ({c['outside_state']:,}): in India but in another state",
             f"outside_india ({c['outside_india']:,}): the coordinates fall outside India",
             f"city_centre ({c['city_centre']:,}): {CITY_CENTRE_MIN} or more hospitals share exactly this point, "
             f"so it marks a town or locality, not the building"]
    if c.get('state_unknown'):
        parts.append(f"state_unknown ({c['state_unknown']:,}): the state name matches no state, so it was not checked")
    return (f"Each of the {s['rows']:,} rows has a location_check column, tested against LGD state boundaries and "
            f"India's outline: " + '; '.join(parts) + '. Where several apply, outside_india comes first, then '
            'outside_state, then city_centre. Points are as published, not moved or '
            'corrected: for "near me" use, prefer rows marked ok.')


def notes(prev_notes: str, s: dict) -> str:
    """The layer's notes with the location_check paragraph replaced (or added) at the end."""
    head = (prev_notes or '').split(' Each of the ')[0].rstrip()
    return f'{head} {note(s)}'.strip()


# ── steps ────────────────────────────────────────────────────────────────────

def work(layer: str) -> Path:
    return pipeline.work_dir(f'location_check/{layer}', 'LOCATION_CHECK_WORK')


def source_url(layer: str) -> str:
    """The layer as its compiler publishes it (ingest_ramseraph's Dataset), so a re-bake starts from the source
    and never from a parquet that already carries location_check."""
    import ingest_ramseraph
    return next(d.parquet_url for d in ingest_ramseraph.DATASETS if d.id == layer)


def fetch(layer: str) -> None:
    import bake_formats
    w = work(layer)
    pipeline.download(source_url(layer), w / 'src.parquet')
    bake_formats.fetch_layer_file(CATALOG, 'lgd_states', 'parquet', w / 'states.parquet')
    bake_formats.fetch_layer_file(CATALOG, 'india_boundary', 'parquet', w / 'india.parquet')
    pipeline.log(f'{layer}: fetch done')


def bake(layer: str) -> dict:
    import bake_formats
    cfg, w = LAYERS[layer], work(layer)
    out = w / 'out'
    out.mkdir(parents=True, exist_ok=True)
    con = pipeline.make_con(temp_dir=w / 'tmp')
    checked = out / 'checked.parquet'
    s = add_location_check(con, w / 'src.parquet', w / 'states.parquet', w / 'india.parquet', checked,
                           cfg['state_col'])
    path = pipeline.layer_paths(out, cfg['basename'], EXT)
    rows, prop_cols = pipeline.rebake_flatten_bbox(checked, path['parquet'], con)
    src_rows = pipeline.parquet_rows(w / 'src.parquet')
    if rows != src_rows or s['rows'] != src_rows:
        raise RuntimeError(f'{layer}: {rows} rows out, {src_rows} in')
    files = bake_formats.write_all_formats(con, path, layer, prop_cols, cfg['tile_fields'], keep_all=True,
                                           max_zoom=10)
    summary = {**s, **files}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2))
    pipeline.log(json.dumps({k: v for k, v in summary.items() if k != 'sizes'}, indent=2))
    return summary


def upload(layer: str) -> None:
    cfg, out = LAYERS[layer], work(layer) / 'out'
    names = pipeline.upload_layer(out, cfg['basename'], EXT, cfg['r2_prefix'])
    if names != pipeline.summary_names(json.loads((out / 'summary.json').read_text())):
        raise RuntimeError(f'{layer}: uploaded names differ from the bake summary')
    pipeline.log(f'{layer}: uploaded {names}')


def catalog_entry(prev: dict, cfg: dict, s: dict) -> dict:
    """The previous entry with the files this bake wrote (no upstream_url: bharatlas's bake) and the notes;
    everything else (source, licence, fetched_at, source_check, tags) as it was."""
    names = pipeline.summary_names(s)
    blocks = pipeline.format_blocks(EXT, names, s['sizes'], f"{pipeline.R2_PUBLIC}/{cfg['r2_prefix']}")
    return {**prev, **blocks, 'rows': s['rows'], 'notes': notes(prev.get('notes', ''), s)}


def register(layer: str) -> None:
    cfg = LAYERS[layer]
    s = json.loads((work(layer) / 'out' / 'summary.json').read_text())
    catalog = json.loads(CATALOG.read_text())
    i = next(n for n, x in enumerate(catalog['layers']) if x['id'] == layer)
    prev = catalog['layers'][i]
    catalog['layers'][i] = pipeline.licence_labelled(catalog_entry(prev, cfg, s))
    level = prev.get('level') or layer
    catalog['level_meta'][level] = {**catalog['level_meta'].get(level, {}), 'description': cfg['description']}
    pipeline.write_json(CATALOG, catalog)
    # build_catalog.py rebuilds ingested layers from the manifest: keep it in step.
    rows = json.loads(MANIFEST.read_text())
    for r in rows:
        if r.get('id') == layer:
            r.update(pipeline.manifest_files(pipeline.summary_names(s), s['sizes']), features=s['rows'],
                     description=cfg['description'])
    pipeline.write_json(MANIFEST, rows)
    pipeline.log(f'{layer}: catalog entry and manifest patched')


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    steps = {'fetch': fetch, 'bake': bake, 'upload': upload, 'register': register}
    if len(sys.argv) != 3 or sys.argv[1] not in LAYERS or sys.argv[2] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[2]](sys.argv[1])
