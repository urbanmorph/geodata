#!/usr/bin/env python3
"""
Bake four water-quality station layers from India's National Water Data Portal
(NWDP, a CKAN catalogue run by NWIC, Ministry of Jal Shakti, nwdp.nwic.gov.in):

  cwc_river_water_quality       CWC river stations, 2021-2025 (chemical, physical, biological)
  cpcb_surface_water_quality    CPCB stations, the NWDP "2021-2025" files (chemical, physical, biological)
  tn_groundwater_quality        Tamil Nadu groundwater quality (state ground water department), non-commercial
  wb_groundwater_quality        West Bengal groundwater quality (state ground water department), non-commercial

Pull: each dataset's CKAN record (package_show) is read and its licence field
checked against the one the owner reviewed (LAYERS[...]['licence_id']); a
different licence stops the pull for that layer. Each chosen CSV resource is
downloaded once into the work folder (pipeline.download: resumable, written
whole or not at all) and recorded in pull.json with its md5, sha256 and the
CKAN resource's last_modified and size. A re-run fetches only a resource whose
CKAN last_modified or size changed. The raw CSVs are kept for mirroring
(`mirror_list` lists them).

Bake: every published row is a sample (the per-sample "long" parquet keeps all
of them, every column as published). The map layer is one point per station:
the station's published fields and, for each parameter, its latest published
value with that value's sample time. Values stay as published (text when a
column holds any non-number), the point is the station's published Longitude
and Latitude.

Usage:
    python3 -u scripts/bake_nwdp_water_quality.py pull [--layer ID]
    python3 -u scripts/bake_nwdp_water_quality.py bake [--layer ID]
    python3 -u scripts/bake_nwdp_water_quality.py upload [--layer ID]      # md5-skip uploads to R2
    python3 -u scripts/bake_nwdp_water_quality.py register [--layer ID]    # patch catalog + manifest
    python3 -u scripts/bake_nwdp_water_quality.py upload_sources [--layer ID]  # mirror the raw CSVs to R2
    python3 -u scripts/bake_nwdp_water_quality.py mirror_list              # the raw files and their mirror keys
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sys
import urllib.parse
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import location_fix  # noqa: E402
from check_updates import ckan_files_fingerprint  # noqa: E402
import pipeline  # noqa: E402
from pipeline import log  # noqa: E402

NWDP = 'https://nwdp.nwic.gov.in'
PACKAGE_SHOW = f'{NWDP}/api/3/action/package_show?id='
RAW = pipeline.work_dir('nwdp_water_quality', 'NWDP_WORK')
# A layer's own files: the CPCB chemical dataset also carries a CWC biological file (all its rows are in CWC's
# own biological dataset), and the 2026_2030 files hold only a header so far.
CWC_FILES = r'_cwc_[a-z]{2}_2021_2025\.csv$'
CPCB_FILES = r'_cpcb_[a-z]{2}_2021_2025\.csv$'
SURFACE_STATION = ['Station', 'Agency', 'State LGD Code', 'State', 'District LGD Code', 'District', 'Tehsil', 'Block',
                   'Village', 'River', 'Basin', 'Tributary', 'Subtributary', 'SubSubtributary', 'Local River',
                   'Latitude', 'Longitude']

# Each layer: its NWDP datasets ({part: CKAN package name}), the resources to take (a regex on the file name) and
# the licence id the owner reviewed (12 Dec 2026).
LAYERS: dict[str, dict] = {
    'cwc_river_water_quality': {
        'packages': {
            'chemical': 'surface-water-quality-manual-chemical-parameters-andhra-pradesh-central-water-commission-cwc',
            'physical': 'surface-water-quality-manual-physical-parameters-central-water-commission-cwc',
            'biological': 'surface-water-quality-manual-biological-parameters-cwc'},
        'files': CWC_FILES, 'licence_id': 'other-open', 'state': 'State', 'district': 'District',
        'station': SURFACE_STATION, 'time': 'Data Acquisition Time', 'row_id': 'SlNo'},
    'cpcb_surface_water_quality': {
        'packages': {
            'chemical': 'surface-water-quality-manual-chemical-parameters-cpcb',
            'physical': 'surface-water-quality-manual-physical-parameters-cpcb',
            'biological': 'surface-water-quality-manual-biological-parameters-cpcb'},
        'files': CPCB_FILES, 'licence_id': 'other-open', 'state': 'State', 'district': 'District',
        'station': SURFACE_STATION, 'time': 'Data Acquisition Time', 'row_id': 'SlNo'},
    'tn_groundwater_quality': {
        'packages': {'quality': 'graund-water-qualiy-manual-half-yearly-tamil-nadu'},
        'files': r'\.csv$', 'licence_id': 'other-nc', 'state': 'State', 'district': 'District',
        'station': ['Station Code', 'Station Name', 'Agency Name', 'State', 'District', 'Tahsil_Name', 'Block',
                    'Latitude', 'Longitude'], 'time': 'Sample Collection Date', 'row_id': None},
    # West Bengal names no station and its sites' names and coordinates vary between the two rounds of 2024,
    # so each published sample is its own point (no separate samples file).
    'wb_groundwater_quality': {
        'packages': {'quality': 'ground-water-quality-manual-west-bengal'},
        'files': r'\.csv$', 'licence_id': 'other-nc', 'samples': False,
        'state': 'State Name (as per LGD)', 'district': 'District Name (as per LGD)',
        'station': ['State Name (as per LGD)', 'District Name (as per LGD)', 'Block Name (as per LGD)',
                    'Village (as per LGD, if available)', 'Latitude', 'Longitude', 'Site Name'],
        'time': 'Date of Monitoring', 'row_id': 'S. No.'},
}


class LicenceDiffers(RuntimeError):
    """A dataset's CKAN licence is not the one the owner reviewed: stop and ask."""


# ── pull ─────────────────────────────────────────────────────────────────────

def file_hashes(path: Path) -> dict:
    md5, sha = hashlib.md5(), hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(1 << 20):
            md5.update(chunk)
            sha.update(chunk)
    return {'md5': md5.hexdigest(), 'sha256': sha.hexdigest(), 'bytes': path.stat().st_size}


def chosen_resources(package: dict, pattern: str) -> list[dict]:
    """The package's CSV resources whose file name matches `pattern`, by file name."""
    out = [r for r in package['resources'] if re.search(pattern, r['url'].rsplit('/', 1)[-1])]
    return sorted(out, key=lambda r: r['url'].rsplit('/', 1)[-1])


def check_licence(layer_id: str, part: str, package: dict, want: str) -> dict:
    """The dataset's licence fields as CKAN states them; LicenceDiffers when its id is not `want`."""
    got = {'license_id': package.get('license_id'), 'license_title': package.get('license_title'),
           'license_url': package.get('license_url')}
    if got['license_id'] != want:
        raise LicenceDiffers(f'{layer_id} ({part}): {package["name"]} now reads licence '
                             f'{got["license_id"]!r} ({got["license_title"]!r}), reviewed as {want!r}: '
                             'stop and ask the owner')
    return got


def pull_layer(layer_id: str, raw: Path, get_json: Callable[[str], dict],
               download: Callable[[str, Path], None], prev: dict | None = None) -> dict:
    """{part: {package, licence, metadata_modified, resources: [...]}} for one layer, each resource on disk."""
    cfg, prev = LAYERS[layer_id], prev or {}
    out = {}
    for part, name in cfg['packages'].items():
        package = get_json(PACKAGE_SHOW + urllib.parse.quote(name))['result']
        licence = check_licence(layer_id, part, package, cfg['licence_id'])
        before = {r['id']: r for r in (prev.get(part) or {}).get('resources', [])}
        resources = []
        chosen = chosen_resources(package, cfg['files'])
        log(f'{layer_id} {part}: {len(chosen)} file(s), licence {licence["license_title"]}')
        for res in chosen:
            fname = res['url'].rsplit('/', 1)[-1]
            dest = raw / package['name'] / fname
            seen = {'last_modified': res.get('last_modified'), 'size': res.get('size')}
            old = before.get(res['id'])
            if dest.exists() and old and {k: old.get(k) for k in seen} != seen:
                log(f'  {fname}: changed upstream ({old.get("last_modified")} -> {seen["last_modified"]}), refetching')
                dest.unlink()
            if dest.exists() and old:
                resources.append(old)
                continue
            download(res['url'], dest)
            resources.append({'id': res['id'], 'name': res.get('name'), 'url': res['url'], 'file': fname,
                              **seen, **file_hashes(dest)})
        out[part] = {'package': package['name'], 'package_id': package['id'],
                     'organization': (package.get('organization') or {}).get('title'),
                     'title': package.get('title'), 'metadata_modified': package.get('metadata_modified'),
                     'fingerprint': ckan_files_fingerprint(package), 'licence': licence, 'resources': resources}
    return out


def pull(layers: list[str], raw: Path = RAW, get_json: Callable[[str], dict] = pipeline.get_json,
         download: Callable[[str, Path], None] = lambda url, dest: pipeline.download(url, dest),
         now: str | None = None) -> dict[str, dict]:
    """Pull each layer into raw/<layer>/pull.json (kept as it was while nothing changed)."""
    done = {}
    for lid in layers:
        record = raw / lid / 'pull.json'
        prev = json.loads(record.read_text()) if record.exists() else {}
        got = pull_layer(lid, raw, get_json, download, prev.get('parts'))
        done[lid] = pipeline.save_pull_record(record, {'layer': lid, 'parts': got}, now, stable=file_checksums)
        n = sum(len(p['resources']) for p in got.values())
        log(f'{lid}: {n} file(s) on disk, {sum(r["bytes"] for p in got.values() for r in p["resources"]):,} bytes')
    return done


def file_checksums(record: dict) -> list[str]:
    """What dates a pull: its files' md5s (a portal's metadata_modified changes almost daily without them)."""
    return sorted(r['md5'] for p in record['parts'].values() for r in p['resources'])


def mirror_list(layers: list[str], raw: Path = RAW) -> list[dict]:
    """The raw source files to mirror: {layer, path, bytes, md5, url, part, key} (key: pipeline.source_key)."""
    out = []
    for lid in layers:
        rec = json.loads((raw / lid / 'pull.json').read_text())
        for name, part in rec['parts'].items():
            for r in part['resources']:
                path = raw / part['package'] / r['file']
                out.append({'layer': lid, 'path': str(path), 'bytes': r['bytes'], 'md5': r['md5'], 'url': r['url'],
                            'part': name, 'key': pipeline.source_key(SPECS[lid].r2_prefix, path, name, r['md5'])})
    return out


def upload_sources(lid: str, raw: Path = RAW) -> list[str]:
    """Mirror the layer's raw CSVs to R2 under <prefix>/source/<part>/ (md5-versioned names; re-runs skip)."""
    files = mirror_list([lid], raw)
    for f in files:
        if pipeline.file_md5(Path(f['path'])) != f['md5']:
            raise ValueError(f'{f["path"]} no longer matches its pull record: pull again first')
    return pipeline.mirror_sources([(Path(f['path']), f['part']) for f in files], SPECS[lid].r2_prefix)


# ── reading the CSVs ─────────────────────────────────────────────────────────

NO_VALUE = re.compile(r'^[\s\-_]*$')        # blank, or only dashes / underscores: the files' "no value" marks
NA_TEXT = ('NA', 'NULL')
TIME_FORMATS = ('%d-%m-%Y %H:%M', '%d-%m-%Y', '%d-%b-%y', '%B,%Y', '%b,%Y')
COORDS = ('Latitude', 'Longitude')


def clean_name(name: str) -> str:
    """A column name with its line breaks and repeated spaces made one space (West Bengal wraps its headers)."""
    return re.sub(r'\s+', ' ', name).strip()


def read_csv(path: Path) -> tuple[list[str], list[dict]]:
    """(header, rows as {column: text}) exactly as published, without a byte order mark. A row with a different
    number of cells than the header stops the bake: nothing is guessed."""
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        header = [clean_name(h) for h in next(reader)]
        if len(set(header)) != len(header):
            raise ValueError(f'{path.name}: repeated column names {header}')
        rows = []
        for n, cells in enumerate(reader, start=2):
            if len(cells) != len(header):
                raise ValueError(f'{path.name} line {n}: {len(cells)} cells for {len(header)} columns')
            rows.append(dict(zip(header, cells)))
    return header, rows


def sample_time(text: str | None) -> datetime | None:
    """A sample's time in any of the forms the files use ("02-01-2021 08:00", "07-01-2015", "08-Jan-21",
    "April,2024"), else None. A month alone is its first day."""
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime((text or '').strip(), fmt)
        except ValueError:
            continue
    return None


def has_value(value: str | None) -> bool:
    return value is not None and not NO_VALUE.match(value) and value.strip().upper() not in NA_TEXT


def _coord(value: str | None):
    """A coordinate as a number when it is one (so "85.615" and "85.61500000" are one place), else its text."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return value
    return x if math.isfinite(x) else value


def station_key(row: dict, cols: list[str]) -> tuple:
    return tuple(_coord(row.get(c)) if c in COORDS else row.get(c) for c in cols)


def stations(rows: list[dict], station_cols: list[str], time_col: str, params: list[str]) -> list[dict]:
    """One record per station (its published station columns, coordinates compared as numbers), in first-seen
    order: the station columns as its latest sample gives them, `samples` (distinct sample times),
    `first_sample` and `last_sample` (ISO times), and each parameter's value at the last sample time, from any
    dataset part's row at that time (a blank or a dash there is no value: older values are not carried
    forward). Rows at one time that both hold a value: the one published later."""
    groups: dict[tuple, list[tuple[datetime, int, dict]]] = {}
    for i, r in enumerate(rows):
        groups.setdefault(station_key(r, station_cols), []).append((sample_time(r.get(time_col)) or datetime.min, i, r))
    out = []
    for group in groups.values():
        group.sort(key=lambda g: (g[0], g[1]))
        times = [t for t, _, _ in group if t != datetime.min]
        latest = group[-1][2]
        rec = {c: latest.get(c) for c in station_cols}
        rec.update(samples=len({t if t != datetime.min else r.get(time_col) for t, _, r in group}),
                   first_sample=min(times).isoformat() if times else None,
                   last_sample=max(times).isoformat() if times else None)
        last = [r for t, _, r in group if t == group[-1][0]]
        for p in params:
            rec[p] = next((r[p] for r in reversed(last) if has_value(r.get(p))), None)
        out.append(rec)
    return out


# ── tables ───────────────────────────────────────────────────────────────────

XY = ('__x', '__y')       # a record's checked point (location_fix), never written as columns


def _sql_name(c: str) -> str:
    return c.replace("'", "''")


def write_table(con, recs: list[dict], cols: list[str], out: Path, point: bool = False,
                timestamps: tuple[str, ...] = ()) -> int:
    """recs as a parquet with `cols` in order: a column whose every value is a number becomes a number (blank and
    NA are null), any other stays text as published; `timestamps` become TIMESTAMP. With `point`, a geometry
    from each record's checked location (`__x`, `__y`: location_fix.check), none where those are empty. Returns
    the row count."""
    from bake_wbc1_water_bodies import NumericTracker, cast_sql
    nums = NumericTracker([c for c in cols if c not in timestamps])
    for r in recs:
        nums.add(r)
    types = nums.types()
    out.parent.mkdir(parents=True, exist_ok=True)
    ndjson = out.with_suffix('.ndjson')
    with ndjson.open('w') as f:
        for r in recs:
            f.write(json.dumps({c: r.get(c) for c in (*cols, *XY)} if point else {c: r.get(c) for c in cols}) + '\n')
    con.execute('INSTALL spatial; LOAD spatial;')
    schema = '{' + ', '.join([*(f"'{_sql_name(c)}': 'VARCHAR'" for c in cols),
                              *(f"'{c}': 'DOUBLE'" for c in XY if point)]) + '}'
    sel = [f'CAST("{c}" AS TIMESTAMP) AS "{c}"' if c in timestamps else cast_sql(c, types.get(c)) for c in cols]
    if point:
        sel.append('CASE WHEN __x IS NOT NULL AND __y IS NOT NULL THEN ST_Point(__x, __y) END AS geometry')
    try:
        con.execute(f"""COPY (SELECT {', '.join(sel)} FROM read_json('{ndjson}', format = 'newline_delimited',
                                                                        columns = {schema}))
                        TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    finally:
        ndjson.unlink(missing_ok=True)
    return con.execute(f"SELECT count(*) FROM '{out}'").fetchone()[0]


def read_layer(lid: str, rec: dict, raw: Path) -> tuple[list[str], list[dict]]:
    """(every published column in first-seen order, every row tagged with its dataset part and file)."""
    header: list[str] = []
    rows: list[dict] = []
    for part, p in rec['parts'].items():
        for res in p['resources']:
            cols, got = read_csv(raw / p['package'] / res['file'])
            header += [c for c in cols if c not in header]
            rows += [{'dataset': part, 'source_file': res['file'], **r} for r in got]
            log(f'  {lid}: {res["file"]} {len(got):,} rows')
    return header, rows


def build_tables(lid: str, rec: dict, raw: Path, stations_out: Path, samples_out: Path | None,
                 places=None) -> dict:
    """The layer's point table (Hilbert-sorted, flat bbox, a location_check per point, the checked point as its
    geometry) at stations_out and, for station layers, every published sample at samples_out. `places`: the
    LGD states (location_fix.load_places by default). Returns the counts and the point table's columns."""
    import tempfile

    import location_fix
    places = places or location_fix.load_places(pipeline.CATALOG_PATH)
    cfg = LAYERS[lid]
    state_col, district_col = cfg['state'], cfg['district']
    header, rows = read_layer(lid, rec, raw)
    con = pipeline.make_con()
    time_col, station_cols = cfg['time'], cfg['station']
    params = [c for c in header if c not in (*station_cols, time_col, cfg['row_id'])]
    stations_out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='nwdp_') as tmp:
        table = Path(tmp) / 'points.parquet'
        if cfg.get('samples', True):
            recs = stations(rows, station_cols, time_col, params)
            located = location_fix.locate_records(recs, places, 'Latitude', 'Longitude', state_col, district_col)
            write_table(con, recs, [*station_cols, 'samples', 'first_sample', 'last_sample', location_fix.COLUMN,
                                    *params], table, point=True)
            for r in rows:
                t = sample_time(r.get(time_col))
                r['sampled_at'] = t.isoformat() if t else None
            n_samples = write_table(con, rows, ['dataset', 'source_file', *header, 'sampled_at'], samples_out,
                                    timestamps=('sampled_at',))
        else:
            located = location_fix.locate_records(rows, places, 'Latitude', 'Longitude', state_col, district_col)
            write_table(con, rows, [*header, location_fix.COLUMN], table, point=True)
            n_samples = len(rows)
        n, prop_cols = pipeline.rebake_flatten_bbox(table, stations_out, con)
    by_year = Counter(t.year if (t := sample_time(r.get(time_col))) else None for r in rows)
    years = sorted(y for y in by_year if y is not None)
    counts = {'shared_points': con.execute(f"""
        SELECT count(*) FROM (SELECT xmin, ymin FROM '{stations_out}' WHERE geometry IS NOT NULL
                              GROUP BY 1, 2 HAVING count(*) > 1)""").fetchone()[0], 'location': located}
    counts.update(stations=n, samples=n_samples, first_year=years[0] if years else None,
                  last_year=years[-1] if years else None,
                  undated=by_year[None], samples_by_year={str(y): by_year[y] for y in years},
                  states=len({r.get(state_col) for r in rows}),
                  empty_columns=[c for c in params if not any(has_value(r.get(c)) for r in rows)])
    return {**counts, 'prop_cols': prop_cols}


# ── layers: what each publishes ──────────────────────────────────────────────

CATEGORY = 'water'
VIA = 'via NWIC National Water Data Portal'
NC_LICENCE = 'NWDP Other (Non-Commercial)'
POLICY = ('NWDP lists it as "Other (Open)"; the National Water Data Policy 2026 (s.4.4.1-4.4.2) treats water '
          'quality data as unclassified, free to download, with credit to the data producer, so bharatlas '
          'publishes it under CC BY 4.0 with that credit.')
NC_NOTE = ('NWDP lists this dataset as "Other (Non-Commercial)": use it for non-commercial purposes only, with '
           'credit to the department and NWIC.')
SURFACE_TILES = ('Station', 'River', 'District', 'State', 'last_sample', 'Potential of Hydrogen (pH)',
                 'Dissolved oxygen (mg/L)', 'Biochemical Oxygen Demand (mg/L)', 'Electric Conductivity (μS/cm)',
                 'Nitrate N (mgN/L)', 'location_check')
# Each layer's search tags (the words people type that its title lacks): this bake owns them.
TAGS = {
    'cwc_river_water_quality': [
        'river water quality', 'surface water quality', 'water quality', 'water pollution', 'river pollution',
        'CWC', 'Central Water Commission', 'rivers', 'BOD', 'dissolved oxygen', 'coliform', 'nitrate',
        'ammonia', 'arsenic', 'heavy metals', 'pH', 'TDS', 'conductivity', 'turbidity', 'NWDP',
        'National Water Data Portal', 'NWIC'],
    'cpcb_surface_water_quality': [
        'surface water quality', 'river water quality', 'lake water quality', 'water quality', 'water pollution',
        'river pollution', 'CPCB', 'Central Pollution Control Board', 'NWMP', 'BOD', 'dissolved oxygen',
        'coliform', 'nitrate', 'pH', 'TDS', 'conductivity', 'rivers', 'lakes', 'NWDP',
        'National Water Data Portal', 'NWIC'],
    'tn_groundwater_quality': [
        'groundwater quality', 'water quality', 'fluoride', 'nitrate', 'salinity', 'TDS', 'conductivity',
        'chloride', 'hardness', 'SAR', 'drinking water quality', 'water contamination', 'wells', 'Tamil Nadu',
        'NWDP', 'National Water Data Portal', 'NWIC'],
    'wb_groundwater_quality': [
        'groundwater quality', 'water quality', 'arsenic', 'fluoride', 'nitrate', 'iron', 'TDS', 'conductivity',
        'drinking water quality', 'water contamination', 'wells', 'West Bengal', 'NWDP',
        'National Water Data Portal', 'NWIC'],
}


def dataset_url(name: str) -> str:
    return f'{NWDP}/dataset/{name}'


def _spec(lid: str, label: str, unit: str, description: str, source: str, licence: str, credit: str,
          basename: str, prefix: str, org: str) -> pipeline.LayerSpec:
    first = next(iter(LAYERS[lid]['packages'].values()))
    return pipeline.LayerSpec(lid, label, unit, description, CATEGORY, source, licence,
                              {'name': f'{credit}, {VIA}', 'url': dataset_url(first)}, basename, prefix,
                              TAGS[lid], source_url=dataset_url(first), source_org=org, as_built=True)


SPECS: dict[str, pipeline.LayerSpec] = {
    'cwc_river_water_quality': _spec(
        'cwc_river_water_quality', 'River water quality stations, CWC (2021-2025)', 'stations',
        'About 850 Central Water Commission river water quality stations, each with the latest of its samples '
        'from 2021 to mid-2025: chemistry (pH, dissolved oxygen, nitrate, ammonia, arsenic, heavy metals), '
        'physical (conductivity, turbidity, temperature) and biological (BOD, coliform) parameters.',
        'CWC water quality (NWDP)', 'CC-BY-4.0', 'Central Water Commission (CWC)', 'CWC_River_Water_Quality',
        'water/cwc-river-water-quality',
        'Central Water Commission (CWC), via NWIC National Water Data Portal'),
    'cpcb_surface_water_quality': _spec(
        'cpcb_surface_water_quality', 'Water quality stations, CPCB (2021)', 'stations',
        'About 3,800 Central Pollution Control Board water quality monitoring stations on rivers, lakes, '
        'canals, drains and some groundwater wells, with the latest of their 2021 samples: chemistry, physical '
        'and biological (BOD, coliform) parameters.',
        'CPCB water quality (NWDP)', 'CC-BY-4.0', 'Central Pollution Control Board (CPCB)',
        'CPCB_Surface_Water_Quality', 'water/cpcb-surface-water-quality',
        'Central Pollution Control Board (CPCB), via NWIC National Water Data Portal'),
    'tn_groundwater_quality': _spec(
        'tn_groundwater_quality', 'Groundwater quality, Tamil Nadu wells (1972-2025)', 'wells',
        'About 3,800 Tamil Nadu groundwater monitoring wells sampled twice a year from 1972 to 2025, each with '
        'its latest published values of conductivity, TDS, pH, nitrate, fluoride, chloride, hardness and '
        'major ions. Non-commercial use only.',
        'Tamil Nadu groundwater quality (NWDP)', NC_LICENCE,
        'State Ground and Surface Water Resources Data Centre (SG&SWRDC), Water Resources Department, Tamil Nadu',
        'TN_Groundwater_Quality', 'water/tn-groundwater-quality',
        'SG&SWRDC, Water Resources Department, Tamil Nadu (NWDP organisation "Tamil Nadu GW SF"), via NWIC'),
    'wb_groundwater_quality': _spec(
        'wb_groundwater_quality', 'Groundwater quality, West Bengal (2024)', 'samples',
        'About 4,300 groundwater samples from some 3,100 sites in West Bengal, taken in April and November '
        '2024: pH, conductivity, TDS, nitrate, fluoride, iron, arsenic and major ions. Non-commercial use only.',
        'West Bengal groundwater quality (NWDP)', NC_LICENCE,
        'State Water Investigation Directorate (SWID), Water Resources Investigation and Development Department, '
        'West Bengal',
        'WB_Groundwater_Quality', 'water/wb-groundwater-quality',
        'SWID, Water Resources Investigation and Development Department, West Bengal (NWDP organisation '
        '"West Bengal GW SF"), via NWIC'),
}
TILE_FIELDS: dict[str, tuple] = {
    'cwc_river_water_quality': SURFACE_TILES,
    'cpcb_surface_water_quality': SURFACE_TILES,
    'tn_groundwater_quality': ('Station Code', 'Station Name', 'District', 'last_sample',
                               'Electric Conductivity (EC_GEN)', 'Total Dissolved Solids (TDS)', 'Nitrate (NO3)',
                               'Fluoride (F)', 'location_check'),
    'wb_groundwater_quality': ('Site Name', 'District Name (as per LGD)', 'Block Name (as per LGD)',
                               'Date of Monitoring', 'EC (µ S-cm at 25 ° C)', 'NO3 (mg/L)', 'F (mg/L)', 'As (ppb)',
                               'location_check'),
}

# What each layer's notes say about its data beyond the counts (traps found 12 Dec 2026).
TRAPS: dict[str, str] = {
    'cwc_river_water_quality': (
        'Jharkhand\'s biological samples are published twice, under two file names; both copies are kept '
        'in the samples file and counted once per station. One station (Chilla Gaon/ Hindon Cut, Delhi) '
        'publishes latitude 38.59; its point uses 28.59 (fixed_typo).'),
    'cpcb_surface_water_quality': (
        'Every published row is dated 2021: NWDP\'s CPCB files for 2022 to 2025 hold no rows yet. The set '
        'includes groundwater stations (bore wells and tube wells, named so in the Station column) with no '
        'column for the kind of water body; they are kept as published. Some distinct stations share one '
        'published coordinate, kept as published. The rows of Dadra and Nagar Haveli and Daman and Diu appear '
        'in two files; both copies are in the samples file. Some cells hold two numbers run together (a pH of '
        '"7.47.5"), kept as published, so those columns are text. The CPCB chemical dataset on NWDP also holds a '
        'CWC biological file for Meghalaya; its rows are all in CWC\'s own dataset, so it is left out here.'),
    'tn_groundwater_quality': (
        'Sample dates are mostly day-month-year; a few 2021 rows give "08-Jan-21" and are read the same way. '
        'Many older samples have no fluoride or nitrate value.'),
    'wb_groundwater_quality': (
        'The file names no station, and a site\'s name and coordinates can differ between the April and '
        'November rounds, so each point is one published sample. Some rows publish coordinates as degrees and '
        'minutes or as "-", some swap latitude and longitude or lose the decimal point; the Latitude and '
        'Longitude columns keep that text, and location_check says which points were read or fixed and which '
        'have none. "_" (not measured) and '
        '"BDL" (below detection limit) are kept as published. Column names are the published headers with '
        'their line breaks made spaces.'),
}


def samples_basename(lid: str) -> str:
    return f'{SPECS[lid].basename}_Samples'


def samples_url(lid: str, summ: dict, r2_public: str) -> str:
    return f'{r2_public}/{SPECS[lid].r2_prefix}/{summ["names"]["samples"]}'


def _count(n: int, one: str, many: str) -> str:
    return f'{n:,} {one if n == 1 else many}'


def notes(lid: str, summ: dict, r2_public: str) -> str:
    c, cfg = summ['counts'], LAYERS[lid]
    datasets = '; '.join(f'"{p["package"]}" ({part})' for part, p in summ['pull']['parts'].items())
    licence = NC_NOTE if cfg['licence_id'] == 'other-nc' else POLICY
    years = str(c['first_year']) if c['first_year'] == c['last_year'] else f'{c["first_year"]} to {c["last_year"]}'
    out = [f'From the National Water Data Portal (NWDP, NWIC, Ministry of Jal Shakti), datasets {datasets}.']
    if cfg.get('samples', True):
        out.append(f'{c["stations"]:,} stations from {c["samples"]:,} published samples dated {years}. Each point '
                   f'is one station: its published station columns (as its latest sample gives them) and the values '
                   f'of its last sample (last_sample), from every dataset part sampled at that time; a parameter not '
                   f'measured then is blank, and older values are in the samples file. samples, first_sample, '
                   f'last_sample and location_check are added by bharatlas. Values, units and column names are as '
                   f'published.')
    else:
        out.append(f'{c["samples"]:,} published samples dated {years}, one point each, every column as published.')
    if c.get('empty_columns'):
        out.append(f'These published columns hold no value in any row: {", ".join(c["empty_columns"])}.')
    loc = c['location']
    out.append(location_fix.note(loc, 'Latitude', 'Longitude'))
    ap = loc['outside_state_pairs'].get('Andhra Pradesh -> telangana')
    if ap:
        out.append(f'{_count(ap, "station", "stations")} labelled Andhra Pradesh lie in Telangana: outside_state as '
                   f'published, the label most likely from before Telangana was formed in 2014.')
    out += [TRAPS[lid], licence]
    if cfg.get('samples', True):
        out.append(f'Every published sample, with every column, its dataset and file, is a separate Parquet '
                   f'download: {samples_url(lid, summ, r2_public)}')
    return ' '.join(out)


def catalog_entry(lid: str, summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    from populate_source_check import override
    spec, got = SPECS[lid], summ['pull']
    first = next(iter(got['parts'].values()))
    entry = {'id': lid, 'level': spec.level_key, 'source': spec.source, 'rows': summ['rows'],
             **pipeline.format_blocks(spec.exts, summ['names'], summ['sizes'], f'{r2_public}/{spec.r2_prefix}')}
    entry.update({'licence': spec.licence, 'attribution': {'primary': dict(spec.attribution), 'publisher': None},
                  'category': CATEGORY, 'provenance': 'curated', 'notes': notes(lid, summ, r2_public),
                  'tags': list(spec.tags), 'fetched_at': got['pulled_at'],
                  'source_check': {**override(lid),
                                   'fingerprint': first['fingerprint'],  # what check_updates.py reads
                                   'checked_at': got['pulled_at'], 'changed_at': None}})
    if spec.licence == NC_LICENCE:
        entry['non_commercial'] = True
    entry['refresh'] = refresh_block(entry, prev, got['pulled_at'])
    return entry


# ── steps ────────────────────────────────────────────────────────────────────

def paths(lid: str, out_dir: Path | None = None) -> dict[str, Path]:
    spec = SPECS[lid]
    out = pipeline.layer_paths(out_dir or spec.out_dir, spec.basename, spec.exts)
    if LAYERS[lid].get('samples', True):
        out['samples'] = (out_dir or spec.out_dir) / f'{samples_basename(lid)}.parquet'
    return out


def bake(lid: str, raw: Path = RAW, out_dir: Path | None = None) -> dict:
    import bake_formats
    spec = SPECS[lid]
    got = json.loads((raw / lid / 'pull.json').read_text())
    path = paths(lid, out_dir)
    log(f'{lid}: building the tables')
    counts = build_tables(lid, got, raw, path['parquet'], path.get('samples'))
    prop_cols = counts.pop('prop_cols')
    log(f'{lid}: {json.dumps(counts)}')
    con = pipeline.make_con()
    files = bake_formats.write_all_formats(con, {f: p for f, p in path.items() if f != 'samples'}, lid, prop_cols,
                                           TILE_FIELDS[lid], keep_all=True)
    if 'samples' in path:
        extra = pipeline.sizes_and_names({'samples': path['samples']})
        files = {k: {**files[k], **extra[k]} for k in files}
    summary = {'rows': counts['stations'], 'counts': counts, 'pull': got, **files}
    pipeline.write_json(spec.summary, summary)
    log(json.dumps({k: v for k, v in summary.items() if k != 'pull'}, indent=2))
    return summary


def upload(lid: str) -> dict[str, str]:
    """Every file, the samples parquet too, to its content-versioned key (md5-skipped)."""
    p = paths(lid)
    return SPECS[lid].upload(extra={'samples': p['samples']} if 'samples' in p else None)


def register(lid: str, catalog_path: Path = pipeline.CATALOG_PATH, manifest_path: Path = pipeline.MANIFEST_PATH,
             summary_path: Path | None = None, r2_public: str | None = None) -> None:
    """Patch catalog.json + the manifest in place (never rebuild). Idempotent."""
    spec = SPECS[lid]

    def row(summ: dict, r2: str) -> dict:
        names, sizes = summ['names'], summ['sizes']
        files = {'samples_file': names['samples'], 'samples_bytes': sizes['samples']} if 'samples' in names else None
        return spec.manifest_row(summ, notes(lid, summ, r2), files=files,
                                 version={'source_version': f'pulled {summ["pull"]["pulled_at"][:10]}'})
    spec.register(lambda summ, prev, r2: catalog_entry(lid, summ, prev, r2), row, catalog_path, manifest_path,
                  summary_path, r2_public)


def main() -> None:
    def chosen(a) -> list[str]:
        return [a.layer] if a.layer else list(LAYERS)

    def pull_step(a) -> None:
        with pipeline.cache_backup(RAW, 'nwdp_water_quality'):
            log(json.dumps({k: {p: v['licence'] for p, v in r['parts'].items()} for k, r in pull(chosen(a)).items()},
                           indent=2))

    def each(fn: Callable[[str], object]) -> Callable:
        return lambda a: [fn(lid) for lid in chosen(a)]

    pipeline.step_cli(__doc__, {
        'pull': pull_step, 'bake': each(bake), 'upload': each(upload), 'upload_sources': each(upload_sources),
        'register': each(register),
        'mirror_list': lambda a: print(json.dumps(mirror_list(chosen(a)), indent=1)),
    }, ('--layer', {'choices': list(LAYERS)}))


if __name__ == '__main__':
    main()
