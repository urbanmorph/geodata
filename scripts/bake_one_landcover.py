#!/usr/bin/env python3
"""
Bake one_landcover_blocks: India's Open Natural Ecosystems (ONE) land cover,
summarised to LGD blocks.

Source: Pradeep Koulgi and M.D. Madhusudan (2024), "Mapping landcover in
India's Open Natural Ecosystems (ONEs)", https://github.com/mapping-place/one7types
(MIT), published under the India Open LandCover Network (github.com/openlandcover).
The map is the Earth Engine image ASSET: 30 m, EPSG:4326, imagery mostly
2019-2021 pooled, 18 non-Himalayan states. Band l2LabelNum holds the winning
class (1..12, CLASSES), probL2Label its probability (0..10000). Pixels outside
the map are masked (never 0).

Method: for every lgd_blocks polygon (keyed by its unique OBJECTID), Earth
Engine sums the pixel area of each class at the image's own 30 m grid (crs and
crsTransform of the asset: its pyramids are SAMPLE, so a coarser scale would
bias small classes), plus the area whose winning probability is under 50%
(low_conf) and the probability-weighted area (prob_area, for the mean).
Zonation uses the block boundaries made valid and simplified by ~11 m; the
published geometry is the original lgd_blocks geometry.

Steps (each short and resumable; Earth Engine calls run in child processes
with hard time limits, because the client can hang forever on a stale socket):
    python3 -u scripts/bake_one_landcover.py probe              # which states the map covers (coarse)
    python3 -u scripts/bake_one_landcover.py launch --states TELANGANA   # the trial
    python3 -u scripts/bake_one_landcover.py poll               # status, EECU, budget guard, fetch results
    python3 -u scripts/bake_one_landcover.py launch --states ALL         # refuses if the projection is > 300 EECU-h
    python3 -u scripts/bake_one_landcover.py bake
    python3 -u scripts/bake_one_landcover.py upload             # md5-skipped uploads to R2
    python3 -u scripts/bake_one_landcover.py register           # patch catalog + manifest in place

Cache: data/work/one_landcover_blocks/ holds the plan of every export batch and
each batch's result CSV as it arrives; the exported tables also stay in the
Earth Engine project (EE_FOLDER), so a lost local cache comes back by
re-downloading them. A re-run launches and downloads only what is missing.
With --r2-cache, the result CSVs are also backed up to R2 under cache/.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
from pipeline import log, make_con  # noqa: E402

LAYER_ID = 'one_landcover_blocks'
CATEGORY = 'agriculture'
R2_PREFIX = 'agriculture/one-landcover-blocks'
BASENAME = 'ONE_Landcover_Blocks_2019_21'
IMAGERY_YEARS = '2019-2021'
EXT = pipeline.ALL_FORMATS
WORK = pipeline.work_dir(LAYER_ID, 'ONE_WORK')
RESULTS = WORK / 'results'
PLANS = WORK / 'plans'
CATALOG = ROOT / 'catalog.json'
MANIFEST = ROOT / 'scripts' / 'external-ingested.json'
SUMMARY = ROOT / 'data' / f'{LAYER_ID}.summary.json'

ASSET = 'projects/ee-open-natural-ecosystems/assets/publish/onesWith7Classes/landcover_hier'
ASSET_UPDATE_TIME = '2024-03-30T11:47:55.632399Z'
ASSET_SIZE = 98642620628
ASSET_URL = f'https://code.earthengine.google.com/?asset={ASSET}'
REPO_URL = 'https://github.com/mapping-place/one7types'
EE_PROJECT = 'thinking-cacao-499011-d6'
EE_FOLDER = f'projects/{EE_PROJECT}/assets/one_landcover_blocks'
TASK_PREFIX = 'one_blocks_'

# l2LabelNum code -> column stem, and the source's own label (README band table).
CLASSES: dict[int, str] = {
    1: 'agri_high_biomass', 2: 'agri_low_biomass', 3: 'bare', 4: 'built', 5: 'dune', 6: 'forest',
    7: 'ravine', 8: 'saline', 9: 'savanna_open', 10: 'savanna_shrub', 11: 'savanna_woodland',
    12: 'water_wetland',
}
SOURCE_LABELS: dict[int, str] = {
    1: 'agri_hiBiomass', 2: 'agri_loBiomass', 3: 'bare', 4: 'built', 5: 'dune', 6: 'forest', 7: 'ravine',
    8: 'saline', 9: 'savanna_open', 10: 'savanna_shrub', 11: 'savanna_woodland', 12: 'water_wetland',
}
ONE_CODES = (3, 5, 7, 8, 9, 10, 11)     # the seven open natural ecosystem classes (l1LabelNum 200)
AGRI_CODES = (1, 2)
LOW_PROB = 5000                         # probL2Label is probability x 10000: "low confidence" is under 0.5
CLASS_BANDS = [f'c{c}' for c in CLASSES]
EXTRA_BANDS = ['low_conf', 'prob_area', 'l1_one']   # l1_one: level-1 ONE area, a cross-check only
BANDS = CLASS_BANDS + EXTRA_BANDS

KEY_COLUMNS = ['block_lgd', 'block_name', 'dist_lgd', 'district', 'state_lgd', 'state', 'imagery_years']
OUTPUT_COLUMNS = (
    KEY_COLUMNS
    + ['block_area_ha', 'mapped_ha', 'mapped_pct']
    + [f'{s}_ha' for s in CLASSES.values()]
    + ['one_ha', 'agri_ha', 'one_pct', 'agri_pct']
    + [f'{s}_pct' for s in CLASSES.values()]
    + ['mean_prob_pct', 'low_conf_ha']
)

SHORT = {'agri_high_biomass': 'agrhi', 'agri_low_biomass': 'agrlo', 'bare': 'bare', 'built': 'built',
         'dune': 'dune', 'forest': 'forest', 'ravine': 'ravine', 'saline': 'saline', 'savanna_open': 'svopen',
         'savanna_shrub': 'svshrb', 'savanna_woodland': 'svwood', 'water_wetland': 'water',
         'one': 'one', 'agri': 'agri'}
SHP_NAMES: dict[str, str] = {
    'block_lgd': 'block_lgd', 'block_name': 'block_name', 'dist_lgd': 'dist_lgd', 'district': 'district',
    'state_lgd': 'state_lgd', 'state': 'state', 'imagery_years': 'img_years',
    'block_area_ha': 'blk_ha', 'mapped_ha': 'mapped_ha', 'mapped_pct': 'mapped_pct',
    **{f'{s}_ha': f'{SHORT[s]}_ha' for s in [*CLASSES.values(), 'one', 'agri']},
    **{f'{s}_pct': f'{SHORT[s]}_pct' for s in [*CLASSES.values(), 'one', 'agri']},
    'mean_prob_pct': 'prob_pct', 'low_conf_ha': 'lowconf_ha',
}

# Map tiles carry the click-popup fields only (feedback_verify_tiles_by_decoding).
TILE_FIELDS = ('block_name', 'district', 'state', 'mapped_pct', 'one_pct', 'one_ha', 'agri_pct', 'forest_pct',
               'savanna_open_pct', 'savanna_shrub_pct', 'savanna_woodland_pct', 'mean_prob_pct')

# Earth Engine limits and the budget (reference_earth_engine_ops)
MAX_BATCH_BYTES = 4_000_000     # GeoJSON per export: EE's own serialisation is ~2x, the request cap 10 MB
HARD_MAX_BYTES = 4_500_000
STOP_PROJECTION_H = 300         # launch the rest only below this projected total
BUDGET_CAP_H = 350              # poll cancels this layer's queued and running tasks above this
PILOT_FACTOR = 2.0              # small pilots underestimate per-km² cost
SIMPLIFY_DEG = 0.0001           # ~11 m: zonation copy only
PROBE_SIMPLIFY_DEG = 0.002
PROBE_SCALE_M = 1000
EE_TIMEOUT_S = 300
MAIN_STATE_PCT = 50             # a state at least this mapped is one the map covers; below, an edge state
MIN_MAPPED_PCT = 1              # blocks with less of their area mapped (slivers along the map's border) are left out

SOURCE = 'ONE (Koulgi and Madhusudan 2024)'
LICENCE = 'MIT'
ATTRIBUTION = {'name': 'Pradeep Koulgi and M.D. Madhusudan (2024), India Open LandCover Network', 'url': REPO_URL}
TAGS = ['open natural ecosystems', 'ONE', 'grassland', 'grasslands', 'savanna', 'savannah', 'scrubland',
        'shrubland', 'wasteland', 'grazing land', 'pasture', 'commons', 'ravine', 'sand dune', 'saline',
        'Rann of Kutch', 'land cover', 'LULC', 'semi-arid', 'habitat', 'India Open LandCover Network', 'IOLN',
        'block']
CHOROPLETH = {'column': 'one_pct', 'label': 'Open natural ecosystems, 2019-2021', 'unit': '% of mapped land',
              'breaks': [2, 5, 15, 30]}


# ── pure: rows ───────────────────────────────────────────────────────────────

def _share(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 2) if whole > 0 else None


def derive_row(sums_m2: dict[str, float], block_area_ha: float) -> dict:
    """Output columns for one block from its Earth Engine sums (m², keys BANDS).
    Raises on any unknown band so a changed export never loses area silently."""
    unknown = set(sums_m2) - set(BANDS)
    if unknown:
        raise ValueError(f'unexpected Earth Engine band(s) {sorted(unknown)}')
    ha = {c: sums_m2.get(f'c{c}', 0.0) / 1e4 for c in CLASSES}
    mapped = sum(ha.values())
    one_ha = sum(ha[c] for c in ONE_CODES)
    agri_ha = sum(ha[c] for c in AGRI_CODES)
    mapped_pct = _share(mapped, block_area_ha)
    row = {'block_area_ha': round(block_area_ha, 2), 'mapped_ha': round(mapped, 2),
           'mapped_pct': min(mapped_pct, 100.0) if mapped_pct is not None else None}
    row.update({f'{s}_ha': round(ha[c], 2) for c, s in CLASSES.items()})
    row.update({'one_ha': round(one_ha, 2), 'agri_ha': round(agri_ha, 2),
                'one_pct': _share(one_ha, mapped), 'agri_pct': _share(agri_ha, mapped)})
    row.update({f'{s}_pct': _share(ha[c], mapped) for c, s in CLASSES.items()})
    row['mean_prob_pct'] = _share(sums_m2.get('prob_area', 0.0) / 1e4, mapped)
    row['low_conf_ha'] = round(sums_m2.get('low_conf', 0.0) / 1e4, 2)
    return row


def is_mapped(row: dict) -> bool:
    """Blocks the map does not reach, or reaches on under MIN_MAPPED_PCT of their area (slivers along its
    border), are left out; other partly covered ones stay, with their mapped_pct."""
    return row['mapped_pct'] is not None and row['mapped_pct'] >= MIN_MAPPED_PCT


def parse_results(text: str) -> dict[int, dict[str, float]]:
    """An exported table's CSV -> {OBJECTID: {band: m²}}; empty cells read 0."""
    out: dict[int, dict[str, float]] = {}
    for rec in csv.DictReader(io.StringIO(text)):
        oid = int(float(rec.pop('oid')))
        if oid in out:
            raise ValueError(f'OBJECTID {oid} appears twice in the results')
        out[oid] = {k: float(v) if v not in ('', None) else 0.0 for k, v in rec.items()
                    if k not in ('system:index', '.geo')}
    return out


# ── pure: batches, budget, pinned asset ──────────────────────────────────────

def batches(features: list[tuple[int, str]], max_bytes: int = MAX_BATCH_BYTES) -> list[list[tuple[int, str]]]:
    """Split (OBJECTID, GeoJSON geometry) pairs, in order, into export batches of at most max_bytes of GeoJSON;
    a feature bigger than that goes alone, one bigger than HARD_MAX_BYTES stops the run."""
    out: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    size = 0
    for oid, geom in features:
        n = len(geom)
        if n > HARD_MAX_BYTES:
            raise ValueError(f'block {oid}: {n:,} B of GeoJSON is too big for one Earth Engine request')
        if cur and size + n > max_bytes:
            out.append(cur)
            cur, size = [], 0
        cur.append((oid, geom))
        size += n
    if cur:
        out.append(cur)
    return out


def task_name(state: str, i: int) -> str:
    """The export task's description and asset name for batch i of a state."""
    return f'{TASK_PREFIX}{re.sub(r"[^a-z0-9]+", "_", state.lower()).strip("_")}_{i:02d}'


def _ours(ops: Iterable[dict]) -> list[dict]:
    return [o for o in ops if o.get('metadata', {}).get('description', '').startswith(TASK_PREFIX)]


def eecu_hours(ops: Iterable[dict]) -> float:
    """EECU-hours this layer's export tasks have used (all states, finished or not)."""
    return sum(o['metadata'].get('batchEecuUsageSeconds') or 0 for o in _ours(ops)) / 3600


def live_names(ops: Iterable[dict]) -> set[str]:
    """This layer's task names that are queued, running or done: never launched again."""
    return {o['metadata']['description'] for o in _ours(ops)
            if o['metadata'].get('state') in ('PENDING', 'RUNNING', 'SUCCEEDED')}


def to_cancel(ops: list[dict], cap_h: float = BUDGET_CAP_H) -> list[str]:
    """Over the cap, the names of this layer's queued and running tasks (to cancel); else nothing."""
    if eecu_hours(ops) <= cap_h:
        return []
    return [o['name'] for o in _ours(ops) if o['metadata'].get('state') in ('PENDING', 'RUNNING')]


def project_eecu_h(trial_h: float, trial_km2: float, total_km2: float, factor: float = PILOT_FACTOR) -> float:
    """The whole run's EECU-hours from a trial, by mapped area, with a safety factor."""
    return trial_h * total_km2 / trial_km2 * factor


def check_asset(info: dict) -> None:
    """The image must be the version this layer was built and reviewed on."""
    got = (info.get('updateTime'), int(info.get('sizeBytes') or 0))
    if got != (ASSET_UPDATE_TIME, ASSET_SIZE):
        raise ValueError(f'{ASSET} changed: updateTime {got[0]}, {got[1]:,} B (pinned {ASSET_UPDATE_TIME}, '
                         f'{ASSET_SIZE:,} B). Review the new version before rebuilding')


# ── pure: copy and the catalog entry ─────────────────────────────────────────

def split_states(mapped_pct: dict[str, float], cut: float = MAIN_STATE_PCT,
                 present: set[str] | None = None) -> tuple[list[str], list[str]]:
    """(states the map covers, states it reaches only at its edges), by the share of the state's blocks'
    area that is mapped; with `present`, only states that still have a block in the layer."""
    pct = {s: p for s, p in mapped_pct.items() if present is None or s in present}
    return (sorted(s for s, p in pct.items() if p >= cut),
            sorted(s for s, p in pct.items() if 0 < p < cut))


STATE_NAMES = {'DADRA,NAGAR HAVELI,DAMAN & DIU': 'Dadra and Nagar Haveli and Daman and Diu'}


def state_list(states: Iterable[str]) -> str:
    """lgd_blocks' upper-case state names as readable English: 'A, B and C'."""
    names = sorted(STATE_NAMES.get(s) or ' '.join(w.capitalize() if w not in ('&', 'and') else w
                                                  for w in s.lower().split()) for s in states)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def description() -> str:
    return ('Open natural ecosystems (savannas, grassy and bare land, ravines, dunes and saline flats) and other '
            'land cover per LGD block, in hectares: block totals of the 30 m ONE map of Koulgi and Madhusudan '
            '(imagery 2019-2021) for 18 non-Himalayan states. Modelled data, not official statistics.')


def notes(states: Iterable[str], edge_states: Iterable[str] = ()) -> str:
    return (
        'Modelled data, not official statistics: block totals of the Open Natural Ecosystems (ONE) land cover map '
        'of Pradeep Koulgi and M.D. Madhusudan (2024), "Mapping landcover in India\'s Open Natural Ecosystems '
        f'(ONEs)", {REPO_URL}, published under the India Open LandCover Network (MIT licence). The map gives each '
        '30 m pixel one of seven open natural ecosystem types (bare or sparsely vegetated, dune, ravine, saline, '
        'and open, shrub and woodland savanna; their sum is one_ha) or one of five other types (high- and '
        'low-biomass agriculture, whose sum is agri_ha, forest, built-up, and water or wetland). '
        'Vintage: most of the imagery is from 2019-2021 and is pooled over those years, so the map shows that '
        'period as a whole, not one date; the Earth Engine image was last updated on 30 March 2024. '
        f'The map covers 18 non-Himalayan states as its authors count them: {state_list(states)}. '
        + (f'At its edges it also reaches a few blocks of {state_list(edge_states)}, each mapped only in part. '
           if edge_states else '')
        + f'Blocks outside the map and blocks with under {MIN_MAPPED_PCT}% of their area mapped are left out; '
        'other blocks it covers only in part are kept, with mapped_pct giving the share of the block that is '
        'mapped (coastal blocks, the Rann of Kutch and blocks along the border of the map). The authors made '
        'the labels for the '
        'semi-arid lowlands (up to 1,000 m above sea level and 1,200 mm of rain a year) and say they may work '
        'less well elsewhere. They name the classes most often confused: low-biomass agriculture and open '
        'savanna, above all in rainfed areas; high-biomass agriculture (crops such as coffee, areca nut and '
        'rubber) and forest or woodland savanna; open and shrub savanna; woodland savanna and forest. '
        'mean_prob_pct is the mean probability of the winning class over the block\'s mapped pixels, and '
        'low_conf_ha the hectares where that probability is under 50%; that is true of a large part of most '
        'blocks, so read the class split as indicative. Open natural ecosystems such as '
        'grasslands, savannas, ravines and dunes are often classed as wasteland in official land records, yet '
        'they are grazing land for herders and their livestock and habitat for wildlife. Areas are in hectares '
        'and shares (_pct) are of each block\'s mapped area, so add up hectares, not shares, when combining '
        'blocks. Computed by bharatlas in Earth Engine at the map\'s own 30 m grid, on block boundaries '
        'simplified by about 11 m; the geometry shown is the lgd_blocks layer\'s. Map tiles carry the popup '
        'fields only; every column is in the parquet and the downloads.')


def source_check(checked_at: str) -> dict:
    from populate_source_check import override
    return {**override(LAYER_ID), 'fingerprint': f'updateTime={ASSET_UPDATE_TIME} size={ASSET_SIZE}',
            'checked_at': checked_at, 'changed_at': None}


def catalog_entry(summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    entry = {'id': LAYER_ID, 'level': LAYER_ID, 'source': SOURCE, 'rows': summ['rows'],
             **pipeline.format_blocks(EXT, summ['names'], summ['sizes'], f'{r2_public}/{R2_PREFIX}')}
    entry.update({'licence': LICENCE, 'attribution': {'primary': dict(ATTRIBUTION), 'publisher': None},
                  'category': CATEGORY, 'provenance': 'modelled', 'fetched_at': summ['pulled_at'],
                  'notes': notes(summ['states'], summ['edge_states']), 'tags': list(TAGS), 'choropleth': dict(CHOROPLETH),
                  'source_check': source_check(summ['pulled_at'])})
    entry['refresh'] = refresh_block(entry, prev, summ['pulled_at'])
    return entry


SPEC = pipeline.LayerSpec(LAYER_ID, 'Open Natural Ecosystems by Block (2019-21)', 'blocks', description(),
                          CATEGORY, SOURCE, LICENCE, ATTRIBUTION, BASENAME, R2_PREFIX, TAGS, level=LAYER_ID,
                          source_url=REPO_URL, source_org='India Open LandCover Network (Koulgi and Madhusudan)',
                          as_built=True)

# Block area from the published geometry. make_con sets geometry_always_xy, so lon/lat goes in as it is:
# ST_FlipCoordinates on such a connection gives areas ~3x too small.
AREA_HA_SQL = 'ST_Area_Spheroid({g}) / 1e4'


# ── Earth Engine (child processes with hard time limits) ─────────────────────

def _ee():
    import warnings
    warnings.filterwarnings('ignore')
    import ee
    import httplib2
    ee.Initialize(project=EE_PROJECT, http_transport=httplib2.Http(timeout=120))
    return ee


def _child(queue, fn_name: str, args: tuple) -> None:
    try:
        queue.put(('ok', globals()[fn_name](*args)))
    except Exception as e:  # noqa: BLE001  (the parent re-raises it)
        queue.put(('err', f'{type(e).__name__}: {e}'))


def isolated(fn: Callable, *args, timeout: float = EE_TIMEOUT_S, tries: int = 3):
    """fn(*args) in a fresh process, killed after `timeout` seconds and retried: an Earth Engine client
    call can block forever on a stale connection, which no client-side deadline stops."""
    import multiprocessing as mp
    ctx = mp.get_context('spawn')
    for attempt in range(1, tries + 1):
        q = ctx.Queue()
        p = ctx.Process(target=_child, args=(q, fn.__name__, args), daemon=True)
        p.start()
        try:
            kind, value = q.get(timeout=timeout)
        except Exception:  # noqa: BLE001  (queue.Empty: the call hung)
            kind, value = 'err', f'no answer in {timeout:.0f} s'
        p.join(5)
        if p.is_alive():
            p.kill()
        if kind == 'ok':
            return value
        log(f'  {fn.__name__} attempt {attempt}/{tries}: {value}')
        if attempt < tries:
            time.sleep(10 * attempt)
    raise RuntimeError(f'{fn.__name__} failed {tries} times')


def ee_asset_info() -> dict:
    info = _ee().data.getAsset(ASSET)
    return {k: info.get(k) for k in ('updateTime', 'sizeBytes')}


def _blocks_fc(ee, features: list[tuple[int, str]]):
    """The blocks as an inline FeatureCollection: planar lon/lat polygons (geodesic False), as published."""
    return ee.FeatureCollection([ee.Feature(ee.Geometry(json.loads(g), None, False), {'oid': oid})
                                 for oid, g in features])


def ee_coverage(features: list[tuple[int, str]]) -> dict[int, float]:
    """{OBJECTID: share of the block the map covers}, coarse (PROBE_SCALE_M): to pick the states to export."""
    ee = _ee()
    fc = _blocks_fc(ee, features)
    mask = ee.Image(ASSET).select('l2LabelNum').mask().unmask(0).rename('cov')
    got = mask.reduceRegions(collection=fc, reducer=ee.Reducer.mean().setOutputs(['cov']),
                             scale=PROBE_SCALE_M).getInfo()
    return {f['properties']['oid']: f['properties'].get('cov') or 0.0 for f in got['features']}


def _stack(ee):
    img = ee.Image(ASSET)
    lab = img.select('l2LabelNum')
    prob = img.select('probL2Label')
    area = ee.Image.pixelArea()
    classes = lab.eq(ee.Image.constant(list(CLASSES))).multiply(area).rename(CLASS_BANDS)
    m = lab.mask()
    low = prob.lt(LOW_PROB).multiply(area).updateMask(m).rename('low_conf')
    prob_area = prob.divide(10000).multiply(area).updateMask(m).rename('prob_area')
    l1 = img.select('l1LabelNum').eq(200).multiply(area).updateMask(m).rename('l1_one')
    return ee.Image.cat(classes, low, prob_area, l1), lab.projection()


def ee_start(name: str, features: list[tuple[int, str]]) -> str:
    """Start the export of one batch, unless a task of that name is queued, running or done (a launch that
    seemed to hang may have started it server-side)."""
    ee = _ee()
    try:
        ee.data.getAsset(EE_FOLDER)
    except ee.EEException:
        ee.data.createFolder(EE_FOLDER)
    for o in ee.data.listOperations():
        md = o.get('metadata', {})
        if md.get('description') == name and md.get('state') in ('PENDING', 'RUNNING', 'SUCCEEDED'):
            return f'exists:{o["name"]}'
    stack, proj = _stack(ee)
    transform = proj.getInfo()['transform']
    fc = _blocks_fc(ee, features)
    sums = stack.reduceRegions(collection=fc, reducer=ee.Reducer.sum(), crs='EPSG:4326',
                               crsTransform=transform, tileScale=2)
    # an asset table needs a geometry: keep a centroid, drop the polygon
    out = sums.map(lambda f: ee.Feature(f.geometry().centroid(1000), f.toDictionary()))
    task = ee.batch.Export.table.toAsset(collection=out, description=name, assetId=f'{EE_FOLDER}/{name}')
    task.start()
    return task.id


def ee_operations() -> list[dict]:
    ee = _ee()
    return [{'name': o['name'], 'metadata': {k: o.get('metadata', {}).get(k) for k in (
        'description', 'state', 'batchEecuUsageSeconds', 'createTime', 'startTime', 'endTime', 'updateTime')},
        'error': o.get('error')} for o in _ours(ee.data.listOperations())]


def ee_cancel(names: list[str]) -> None:
    ee = _ee()
    for n in names:
        ee.data.cancelOperation(n)


def ee_download(name: str) -> str:
    import urllib.request
    ee = _ee()
    url = ee.FeatureCollection(f'{EE_FOLDER}/{name}').getDownloadURL(filetype='csv', selectors=['oid', *BANDS])
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read().decode()


# ── blocks and plans ─────────────────────────────────────────────────────────

def blocks_parquet() -> Path:
    """The lgd_blocks parquet the catalog names, fetched once into the work folder."""
    import bake_formats
    url = bake_formats.layer_url(json.loads(CATALOG.read_text()), 'lgd_blocks', 'parquet')
    return bake_formats.fetch_layer_file(CATALOG, 'lgd_blocks', 'parquet', WORK / url.rsplit('/', 1)[1])


def zonation_features(state: str | None, tolerance: float) -> dict[str, list[tuple[int, str]]]:
    """{state: [(OBJECTID, simplified GeoJSON geometry)]}, OBJECTID order; one state or all."""
    con = make_con()
    where = 'WHERE state = ?' if state else ''
    rows = con.execute(f"""
        SELECT state, OBJECTID, ST_AsGeoJSON(ST_ReducePrecision(ST_SimplifyPreserveTopology(
                   ST_CollectionExtract(ST_MakeValid(geometry), 3), {tolerance}), 0.000001))
        FROM read_parquet('{blocks_parquet().as_posix()}') {where} ORDER BY state, OBJECTID""",
                       [state] if state else []).fetchall()
    out: dict[str, list[tuple[int, str]]] = {}
    for st, oid, g in rows:
        out.setdefault(st, []).append((oid, g))
    return out


def plan(state: str) -> list[dict]:
    """The state's export batches [{name, oids}], saved once: a re-run exports the same batches."""
    path = PLANS / f'{task_name(state, 0)[:-3]}.json'
    if path.exists():
        return json.loads(path.read_text())
    feats = zonation_features(state, SIMPLIFY_DEG)[state]
    out = [{'name': task_name(state, i), 'oids': [oid for oid, _ in b]} for i, b in enumerate(batches(feats))]
    pipeline.write_json(path, out)
    return out


# ── steps ────────────────────────────────────────────────────────────────────

def step_probe(_a) -> dict:
    """Coarse coverage per block (cached): the states whose blocks the map reaches."""
    out = WORK / 'coverage.json'
    if out.exists():
        cov = json.loads(out.read_text())
    else:
        check_asset(isolated(ee_asset_info))
        cov = {}
        for state, feats in zonation_features(None, PROBE_SIMPLIFY_DEG).items():
            got = {}
            for b in batches(feats, 2_000_000):
                got.update(isolated(ee_coverage, b, timeout=600))
            cov[state] = {str(k): v for k, v in got.items()}
            log(f'  {state}: {sum(v > 0 for v in got.values())} of {len(got)} blocks touched')
        pipeline.write_json(out, cov)
    covered = sorted(s for s, v in cov.items() if any(x > 0 for x in v.values()))
    log(f'covered states ({len(covered)}): {", ".join(covered)}')
    return {'states': covered}


def covered_states() -> list[str]:
    cov = json.loads((WORK / 'coverage.json').read_text())
    return sorted(s for s, v in cov.items() if any(x > 0 for x in v.values()))


def _covered_km2(states: Iterable[str]) -> float:
    """Mapped area by the coarse probe: block area x coverage share."""
    cov = json.loads((WORK / 'coverage.json').read_text())
    con = make_con()
    area = dict(con.execute(f"SELECT OBJECTID, {AREA_HA_SQL.format(g='geometry')} / 100 FROM "
                            f"read_parquet('{blocks_parquet().as_posix()}')").fetchall())
    return sum(area[int(k)] * v for s in states for k, v in cov[s].items())


def step_launch(a) -> None:
    """Start the export tasks of the given states (ALL: every covered state, only if the trial's projection is
    under STOP_PROJECTION_H). Skips batches already cached, exported or running."""
    deadline = pipeline.Deadline(a.max_minutes)
    states = covered_states() if a.states == 'ALL' else [s.strip() for s in a.states.split(',')]
    check_asset(isolated(ee_asset_info))
    ops = isolated(ee_operations)
    if a.states == 'ALL':
        done = finished_states()
        if not done:
            raise SystemExit('run a trial state to the end first (launch --states <STATE>, poll)')
        used = eecu_hours(ops)
        proj = project_eecu_h(used, _covered_km2(done), _covered_km2(states))
        log(f'trial: {used:.2f} EECU-h for {", ".join(done)}; projected total {proj:.1f} EECU-h')
        if proj > STOP_PROJECTION_H:
            raise SystemExit(f'projection {proj:.0f} EECU-h is over {STOP_PROJECTION_H}: stopping')
    started, live = 0, live_names(ops)
    for state in states:
        feats = None
        for b in plan(state):
            deadline.check(f'launching {b["name"]}')
            if (RESULTS / f'{b["name"]}.csv').exists() or b['name'] in live:
                continue
            feats = feats or dict(zonation_features(state, SIMPLIFY_DEG)[state])
            got = isolated(ee_start, b['name'], [(o, feats[o]) for o in b['oids']])
            started += 1
            log(f'  {b["name"]}: {len(b["oids"])} blocks -> {got}')
    log(f'launch: {started} task(s) started or found')


def finished_states() -> list[str]:
    """States whose every batch has its result CSV in the cache."""
    out = []
    for p in sorted(PLANS.glob('*.json')):
        bs = json.loads(p.read_text())
        if all((RESULTS / f'{b["name"]}.csv').exists() for b in bs):
            out.append(_state_of_plan(p))
    return out


def _state_of_plan(p: Path) -> str:
    names = {task_name(s, 0)[:-3]: s for s in json.loads((WORK / 'coverage.json').read_text())}
    return names[p.stem]


def step_poll(a) -> dict:
    """Task states and EECU used; cancel above BUDGET_CAP_H; download every finished table not cached yet."""
    deadline = pipeline.Deadline(a.max_minutes)
    ops = isolated(ee_operations)
    cancel = to_cancel(ops)
    if cancel:
        log(f'BUDGET: {eecu_hours(ops):.1f} EECU-h is over {BUDGET_CAP_H}: cancelling {len(cancel)} task(s)')
        isolated(ee_cancel, cancel)
    latest: dict[str, dict] = {}
    for o in sorted(ops, key=lambda o: o['metadata'].get('createTime') or ''):
        latest[o['metadata']['description']] = o
    counts: dict[str, int] = {}
    for o in latest.values():
        counts[o['metadata']['state']] = counts.get(o['metadata']['state'], 0) + 1
    RESULTS.mkdir(parents=True, exist_ok=True)
    got = 0
    for name, o in sorted(latest.items()):
        if o['metadata']['state'] == 'FAILED':
            log(f'  FAILED {name}: {o.get("error")}')
        dest = RESULTS / f'{name}.csv'
        if o['metadata']['state'] != 'SUCCEEDED' or dest.exists():
            continue
        deadline.check(f'downloading {name}')
        text = isolated(ee_download, name, timeout=600)
        parse_results(text)  # refuse a broken table before caching it
        pipeline.write_atomic(dest, text.encode())
        got += 1
        log(f'  fetched {name}')
    progress = {'eecu_h': round(eecu_hours(ops), 3), 'tasks': counts, 'fetched_now': got,
                'cached': len(list(RESULTS.glob('*.csv'))), 'finished_states': finished_states(),
                'at': pipeline.now_iso()}
    pipeline.write_json(WORK / 'progress.json', progress)
    pipeline.write_json(WORK / 'operations.json', ops)
    log(json.dumps(progress))
    return progress


def load_results(states: Iterable[str]) -> dict[int, dict[str, float]]:
    out: dict[int, dict[str, float]] = {}
    for state in states:
        for b in plan(state):
            got = parse_results((RESULTS / f'{b["name"]}.csv').read_text())
            missing = set(b['oids']) - set(got)
            if missing:
                raise SystemExit(f'{b["name"]}: {len(missing)} block(s) without a result')
            out.update(got)
    return out


def assemble(states: list[str]) -> tuple[list[dict], dict]:
    """(rows of the mapped blocks, checks) for the given states, from the cached results."""
    results = load_results(states)
    con = make_con()
    blocks = con.execute(f"""
        SELECT OBJECTID, block_lgd, block_name, dist_lgd, district, state_lgd, state,
               {AREA_HA_SQL.format(g='geometry')}
        FROM read_parquet('{blocks_parquet().as_posix()}') ORDER BY OBJECTID""").fetchall()
    rows, dropped, slivers, over = [], 0, 0, []
    state_ha: dict[str, list[float]] = {}
    for oid, blk, bname, dlgd, dist, slgd, st, area in blocks:
        if oid not in results:
            continue
        r = {'objectid': oid, 'block_lgd': blk, 'block_name': bname, 'dist_lgd': dlgd, 'district': dist,
             'state_lgd': slgd, 'state': st, 'imagery_years': IMAGERY_YEARS, **derive_row(results[oid], area)}
        tot = state_ha.setdefault(st, [0.0, 0.0])
        tot[0] += r['mapped_ha']
        tot[1] += area
        if not is_mapped(r):
            if r['mapped_ha'] > 0:
                slivers += 1
            else:
                dropped += 1
            continue
        classes = sum(r[f'{s}_ha'] for s in CLASSES.values())
        if abs(classes - r['mapped_ha']) > 0.01 * len(CLASSES):
            raise ValueError(f'block {oid}: classes sum to {classes} ha, mapped_ha is {r["mapped_ha"]}')
        if r['mapped_ha'] > area * 1.005 + 1:
            over.append((oid, round(r['mapped_ha'] / area, 4)))
        rows.append(r)
    if any(ratio > 1.02 for _, ratio in over):
        raise ValueError(f'mapped area over 102% of the block: {[o for o in over if o[1] > 1.02][:10]}')
    l1 = sum(results[r['objectid']].get('l1_one', 0) for r in rows) / 1e4
    checks = {'state_mapped_pct': {st: 100 * m / a for st, (m, a) in sorted(state_ha.items()) if a > 0},
              'blocks_in_states': len(results), 'unmapped_dropped': dropped,
              'slivers_dropped': slivers, 'over_100_5pct': over,
              'partly_mapped': sum(1 for r in rows if (r['mapped_pct'] or 0) < 99),
              'one_ha_l2': round(sum(r['one_ha'] for r in rows), 1), 'one_ha_l1': round(l1, 1)}
    return rows, checks


def _column_types() -> dict[str, str]:
    types = {c: 'DOUBLE' for c in OUTPUT_COLUMNS}
    types.update({'block_lgd': 'INTEGER', 'dist_lgd': 'INTEGER', 'state_lgd': 'INTEGER', 'objectid': 'INTEGER',
                  'block_name': 'VARCHAR', 'district': 'VARCHAR', 'state': 'VARCHAR', 'imagery_years': 'VARCHAR'})
    return types


def step_bake(a) -> dict:
    import tempfile

    import bake_formats
    states = covered_states()
    missing = sorted(set(states) - set(finished_states()))
    if missing:
        raise SystemExit(f'results missing for {", ".join(missing)}: launch and poll first')
    rows, checks = assemble(states)
    pulled_at = max(o['metadata']['endTime'] for o in json.loads((WORK / 'operations.json').read_text())
                    if o['metadata']['state'] == 'SUCCEEDED')
    out_dir = a.out or SPEC.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    path = pipeline.layer_paths(out_dir, BASENAME, EXT)
    blocks = blocks_parquet()
    con = make_con()
    with tempfile.TemporaryDirectory(prefix='one_', dir=WORK) as tmp:
        ndjson = Path(tmp) / 'attrs.ndjson'
        ndjson.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        cols_sql = ', '.join(f"'{c}': '{t}'" for c, t in _column_types().items())
        select = ', '.join(f'a."{c}"' for c in OUTPUT_COLUMNS)
        unsorted = Path(tmp) / 'unsorted.parquet'
        con.execute(f"""
            COPY (SELECT {select}, b.geometry
                  FROM read_json('{ndjson.as_posix()}', format='newline_delimited', columns={{{cols_sql}}}) a
                  JOIN read_parquet('{blocks.as_posix()}') b ON a.objectid = b.OBJECTID)
            TO '{unsorted.as_posix()}' (FORMAT parquet, COMPRESSION zstd)""")
        n, prop_cols = pipeline.rebake_flatten_bbox(unsorted, path['parquet'], con)
    files = bake_formats.write_all_formats(con, path, LAYER_ID, prop_cols, TILE_FIELDS, shp_names=SHP_NAMES)
    ops = json.loads((WORK / 'operations.json').read_text())
    main, edge = split_states(checks['state_mapped_pct'], present={r['state'] for r in rows})
    summary = {'rows': n, 'states': main, 'edge_states': edge, 'pulled_at': pulled_at,
               'asset': {'id': ASSET, 'updateTime': ASSET_UPDATE_TIME, 'sizeBytes': ASSET_SIZE},
               'eecu_h': round(eecu_hours(ops), 3), 'checks': checks, **files}
    pipeline.write_json(SUMMARY, summary)
    log(json.dumps({k: v for k, v in summary.items() if k != 'checks'}, indent=1))
    log(json.dumps(checks)[:2000])
    return summary


def register(catalog_path: Path = CATALOG, manifest_path: Path = MANIFEST,
             summary_path: Path = SUMMARY, r2_public: str | None = None) -> None:
    """Patch catalog.json + the manifest in place (never rebuild). Idempotent."""
    def row(summ: dict, _r2: str) -> dict:
        return SPEC.manifest_row(summ, notes(summ['states'], summ['edge_states']),
                                 version={'source_version': f'{ASSET} updateTime={ASSET_UPDATE_TIME}'})
    SPEC.register(catalog_entry, row, catalog_path, manifest_path, summary_path, r2_public)


def resumable(step: Callable) -> Callable:
    """The step with its own time limit handled (exit 3: what finished is cached, a re-run continues) and,
    with --r2-cache, the result CSVs backed up to R2 while it runs."""
    def run(a):
        try:
            if not getattr(a, 'r2_cache', False):
                return step(a)
            with pipeline.cache_backup(RESULTS, LAYER_ID, pattern='*.csv'):
                return step(a)
        except pipeline.OutOfTime as e:
            log(f'STOPPED: {e}; finished work is cached, re-run to continue')
            sys.exit(3)
    return run


def main() -> None:
    pipeline.run_cli(SPEC, {
        'probe': step_probe, 'launch': resumable(step_launch), 'poll': resumable(step_poll),
        'bake': step_bake, 'register': lambda a: register()},
        ('--states', {'default': 'ALL', 'help': 'comma-separated state names as in lgd_blocks, or ALL'}),
        ('--max-minutes', {'type': float, 'default': 25.0, 'help': "the run's own time limit"}),
        ('--out', {'type': Path, 'default': None}),
        ('--r2-cache', {'action': 'store_true', 'help': 'also back the result CSVs up to R2 (cache/)'}),
        doc=__doc__)


if __name__ == '__main__':
    main()
