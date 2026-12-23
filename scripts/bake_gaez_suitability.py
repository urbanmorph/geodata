#!/usr/bin/env python3
"""
Bake gaez_crop_suitability_districts and gaez_crop_suitability_blocks: which of 20 main Indian crops the land of each
LGD district and block suits, rain-fed and irrigated, from FAO/IIASA GAEZ v5 (CC BY 4.0, climate 2001-2020, high
inputs). See gaez_source.py for the files and what their values mean, grid_zones.py for the area weighting.

Districts, from the ~9 km grid: per crop and water supply the share of land that is suitable (FAO's own share of very
suitable, suitable and moderately suitable land, RES05-SX2) and the attainable yield on that land (RES05-YXX).
Blocks, from the ~1 km grid: the share only. FAO publishes no attainable yield of the best land at 1 km, and no share
either, so a 1 km cell counts as suitable when its suitability index is above 40 (FAO's classes 1 to 4). Added up to
districts that share follows FAO's own closely (correlation 0.95 to 0.99 for each crop, 0 to 5 points higher).

The layer holds the shares (and yields), a count and two readable lists; the mean suitability index, which tells much
the same story (correlation 0.97 over districts), is in the `crops` table with one row per place, crop and water.

Steps (each safe to run again; GAEZ_DATA points the data folder elsewhere, default data/):
    python3 -u scripts/bake_gaez_suitability.py fetch                       # India clips, cached, resumable (exit 3: re-run)
    python3 -u scripts/bake_gaez_suitability.py bake --layer districts      # or blocks
    python3 -u scripts/bake_gaez_suitability.py upload --layer districts    # OWNER ONLY: md5-skipped uploads to R2
    python3 -u scripts/bake_gaez_suitability.py register --layer districts  # OWNER ONLY: patch catalog + manifest

Edge cases: a place smaller than a cell takes that cell's value and is flagged (few_cells); a coastal or island place
GAEZ calls sea has nulls, never zero; at 1 km FAO leaves cells without cropland out of the irrigated files (-1) for
16 of the crops but not for wheat, ragi, rapeseed and coffee: the same cells are left out for all, so the crops compare.
"""
from __future__ import annotations

import dataclasses
import json
import math
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gaez_source as gs  # noqa: E402
import pipeline  # noqa: E402
from grid_zones import Zones, zone_weights  # noqa: E402
from layer_tables import Table  # noqa: E402
from pipeline import and_list, log, make_con  # noqa: E402

DATA = Path(os.environ.get('GAEZ_DATA', ROOT / 'data'))
WORK = DATA / 'work' / 'gaez_crop_suitability'
CLIPS = WORK / 'clips'
RECORD = WORK / 'sources.json'
EXT = pipeline.ALL_FORMATS
CLIMATE = '2001-2020'

SUITED_PCT = 50         # a crop suits a place when half its land or more is suitable
NOT_SUITED_PCT = 5      # and does not when under this share is
BEST_MIN_PCT = 10       # the best crops listed must suit at least this share
BEST_N = 5
YIELD_MIN_PCT = 1       # no yield from under 1% of the land
RATED_MIN_PCT = 1       # nor an irrigated share where FAO rates under 1% of the land
SUITABLE_INDEX = 4000   # 1 km: suitability index above 40 of 100
FEW_CELLS = 10


@dataclasses.dataclass(frozen=True)
class Crop:
    code: str               # GAEZ v5 Module V code
    label: str
    short: str              # shapefile prefix
    yield_of: str = 'dry weight'


CROPS: dict[str, Crop] = {
    'rice': Crop('RCW', 'Rice', 'rice'), 'wheat': Crop('WHE', 'Wheat', 'whea'), 'maize': Crop('MZE', 'Maize', 'maiz'),
    'jowar': Crop('SRG', 'Jowar', 'jowa'), 'bajra': Crop('PML', 'Bajra', 'bajr'), 'ragi': Crop('FIML', 'Ragi', 'ragi'),
    'chickpea': Crop('CHK', 'Chickpea', 'chic'), 'tur': Crop('PIG', 'Tur', 'tur'),
    'groundnut': Crop('GRD', 'Groundnut', 'grou'), 'soybean': Crop('SOY', 'Soybean', 'soyb'),
    'rapeseed': Crop('RSD', 'Rapeseed', 'rape'), 'sesame': Crop('SES', 'Sesame', 'sesa'),
    'cotton': Crop('COT', 'Cotton', 'cott', 'lint'), 'sugarcane': Crop('SUC', 'Sugarcane', 'suga', 'sugar'),
    'potato': Crop('WPO', 'Potato', 'pota'), 'onion': Crop('ONI', 'Onion', 'onio'),
    'banana': Crop('BAN', 'Banana', 'bana'), 'coconut': Crop('CON', 'Coconut', 'coco'),
    'tea': Crop('TEA', 'Tea', 'tea'), 'coffee': Crop('COF', 'Coffee', 'coff'),
}
WATER_SHORT = {'rainfed': 'rf', 'irrigated': 'ir'}

SOURCE = 'FAO & IIASA (GAEZ v5)'
LICENCE = 'CC-BY-4.0'
SOURCE_URL = 'https://data.apps.fao.org/gaez/'
ATTRIBUTION = {'name': 'FAO & IIASA (2025), Global Agro-Ecological Zoning version 5', 'url': SOURCE_URL}
COMMON_TAGS = ['GAEZ', 'crop suitability', 'suitable crops', 'which crop to grow', 'land suitability', 'agro-ecological',
               'attainable yield', 'FAO', 'farming', 'kheti', 'rain-fed', 'irrigated', 'paddy', 'dhan', 'gehu', 'makka',
               'jowar', 'bajra', 'ragi', 'millets', 'chana', 'arhar', 'mungfali', 'kapas', 'ganna', 'sarson']


# ── the two layers ───────────────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class Level:
    name: str
    place: str                      # 'district' | 'block'
    variables: tuple[str, ...]      # the first one's grid is the layer's
    zones_layer: str                # the LGD layer the places come from
    keys: dict[str, str]            # column -> its expression on that layer
    key_types: dict[str, str]
    key_short: dict[str, str]
    spec: pipeline.LayerSpec
    table: Table
    choropleth: dict

    @property
    def has_yield(self) -> bool:
        return gs.YIELD_5 in self.variables

    @property
    def summary(self) -> Path:
        return DATA / f'{self.spec.id}.summary.json'

    @property
    def out_dir(self) -> Path:
        return DATA / 'baked' / self.spec.r2_prefix

    def measures(self) -> dict[str, str]:
        """{column suffix: shapefile suffix} per crop and water supply."""
        return {'suitable_pct': 'pc', **({'yield_kg_ha': 'yd'} if self.has_yield else {})}

    def lead_types(self) -> dict[str, str]:
        rated = {} if self.has_yield else {'irrigated_rated_pct': 'DOUBLE'}
        return {**self.key_types, 'climate_years': 'VARCHAR', 'grid_cells': 'DOUBLE', 'few_cells': 'VARCHAR',
                'modelled_pct': 'DOUBLE', **rated,
                **{f'{c}_{w}': t for w in gs.WATER for c, t in (
                    ('crops_suited', 'INTEGER'), ('best', 'VARCHAR'), ('not_suited', 'VARCHAR'))}}

    def types(self) -> dict[str, str]:
        return {**self.lead_types(), **{
            f'{crop}_{w}_{m}': 'INTEGER' if m == 'yield_kg_ha' else 'DOUBLE'
            for m in self.measures() for w in gs.WATER for crop in CROPS}}

    def columns(self) -> list[str]:
        return list(self.types())

    def shp_names(self) -> dict[str, str]:
        lead = {**self.key_short, 'climate_years': 'climate', 'grid_cells': 'grid_cells', 'few_cells': 'few_cells',
                'modelled_pct': 'model_pct', 'irrigated_rated_pct': 'irr_rated',
                **{f'{c}_{w}': f'{s}_{WATER_SHORT[w]}' for w in gs.WATER for c, s in (
                    ('crops_suited', 'suited'), ('best', 'best'), ('not_suited', 'not_s'))}}
        crops = {f'{crop}_{w}_{m}': f'{k.short}_{WATER_SHORT[w]}_{s}' for m, s in self.measures().items()
                 for w in gs.WATER for crop, k in CROPS.items()}
        return {c: {**lead, **crops}[c] for c in self.columns()}

    @property
    def tile_fields(self) -> list[str]:
        names = {'district': ['district'], 'block': ['block_name', 'district']}[self.place]
        return [*names, 'state', 'crops_suited_rainfed', 'best_rainfed', 'not_suited_rainfed',
                'crops_suited_irrigated', 'best_irrigated', 'not_suited_irrigated', 'few_cells']


def _spec(place: str, label: str, description: str, basename: str) -> pipeline.LayerSpec:
    lid = f'gaez_crop_suitability_{place}s'
    return pipeline.LayerSpec(lid, label, f'{place}s', description, 'agriculture', SOURCE, LICENCE, ATTRIBUTION,
                              basename, f'agriculture/gaez-crop-suitability-{place}s', [*COMMON_TAGS, place], level=lid,
                              source_org='FAO and IIASA', as_built=True)


def _choropleth() -> dict:
    return {'column': 'crops_suited_rainfed', 'label': 'Crops that suit the land without irrigation',
            'unit': 'of 20 crops', 'breaks': [1, 6, 10, 14]}


DISTRICTS = Level(
    'districts', 'district', (gs.INDEX_5, gs.SUITABLE_5, gs.YIELD_5), 'lgd_districts',
    {'dist_lgd': 'dist_lgd', 'district': 'dtname', 'state_lgd': 'state_lgd', 'state': 'stname'},
    {'dist_lgd': 'INTEGER', 'district': 'VARCHAR', 'state_lgd': 'INTEGER', 'state': 'VARCHAR'},
    {'dist_lgd': 'dist_lgd', 'district': 'district', 'state_lgd': 'state_lgd', 'state': 'state'},
    _spec('district', 'Crop suitability by district (GAEZ v5)',
          'Which of 20 main crops suit each district, with and without irrigation, and the yield the suitable land '
          'could give. Worked out by a global FAO and IIASA model on a 9 km grid (climate 2001 to 2020). It shows '
          'potential, not what is grown.', 'GAEZ_v5_Crop_Suitability_Districts'),
    Table('crops', 'Each district, crop and water supply',
          'One row for each district, crop and water supply: the suitability index (0 to 100), the share of land that '
          'is suitable and the attainable yield on it', 'GAEZ_v5_District_Crops'),
    _choropleth())

BLOCKS = Level(
    'blocks', 'block', (gs.INDEX_30,), 'lgd_blocks',
    {'block_lgd': 'block_lgd', 'block_name': 'block_name', 'dist_lgd': 'dist_lgd', 'district': 'district',
     'state_lgd': 'state_lgd', 'state': 'state'},
    {'block_lgd': 'INTEGER', 'block_name': 'VARCHAR', 'dist_lgd': 'INTEGER', 'district': 'VARCHAR',
     'state_lgd': 'INTEGER', 'state': 'VARCHAR'},
    {'block_lgd': 'block_lgd', 'block_name': 'block_name', 'dist_lgd': 'dist_lgd', 'district': 'district',
     'state_lgd': 'state_lgd', 'state': 'state'},
    _spec('block', 'Crop suitability by block (GAEZ v5)',
          'Which of 20 main crops suit each block, with and without irrigation. Worked out by a global FAO and IIASA '
          'model on a 1 km grid (climate 2001 to 2020). It shows potential, not what is grown.',
          'GAEZ_v5_Crop_Suitability_Blocks'),
    Table('crops', 'Each block, crop and water supply',
          'One row for each block, crop and water supply: the suitability index (0 to 100) and the share of land that '
          'is suitable', 'GAEZ_v5_Block_Crops'),
    _choropleth())
LEVELS = {lv.name: lv for lv in (DISTRICTS, BLOCKS)}


# ── pure: from rasters to places ─────────────────────────────────────────────

def rated_for_irrigation(irrigated: Mapping[str, np.ndarray]) -> tuple[np.ndarray, list[str]]:
    """(the 1 km cells FAO rates for irrigation, the crops whose file FAO did not mask). FAO marks cells without
    cropland -1 in most irrigated files; every file that does must mark the same cells."""
    mask, first, unmasked = None, '', []
    for crop, a in irrigated.items():
        m = a == gs.NO_CROPLAND
        if not m.any():
            unmasked.append(crop)
        elif mask is None:
            mask, first = m, crop
        elif not np.array_equal(mask, m):
            raise ValueError(f'the {crop} and {first} files mark different cropland')
    if mask is None:
        raise ValueError('no irrigated file marks the cells without cropland')
    return ~mask, unmasked


def crop_values(level: Level, zones: Zones, rasters: Mapping[str, np.ndarray],
                rated: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Per place, for one crop and water supply: index (0-100), suitable_pct (0-100) and, for districts, yield_kg_ha
    (each cell counted by its suitable land). `rated`: the only cells to count. NaN where there is nothing to say."""
    index = rasters[level.variables[0]]
    land = index != gs.NODATA
    ok = land if rated is None else land & rated
    if level.has_yield:
        share = rasters[gs.SUITABLE_5] / 100
    else:
        share = 100.0 * (index > SUITABLE_INDEX)
    out = {'index': zones.mean(index / 100, ok), 'suitable_pct': zones.mean(share, ok)}
    if rated is not None:
        with np.errstate(invalid='ignore', divide='ignore'):
            few = ~(100 * zones.area(ok) / zones.area(land) >= RATED_MIN_PCT)
        out = {k: np.where(few, np.nan, v) for k, v in out.items()}
    if level.has_yield:
        y = zones.mean(rasters[gs.YIELD_5], ok, weight=np.maximum(share, 0))
        out['yield_kg_ha'] = np.where(out['suitable_pct'] >= YIELD_MIN_PCT, y, np.nan)
    return out


def place_summary(crops: Mapping[str, tuple[float | None, float | None]]) -> dict:
    """{crop: (index, suitable_pct)} of one place and water supply -> how many crops suit it, the best (highest
    index first, with their share of land) and those that do not suit it."""
    rated = {c: v for c, v in crops.items() if v[1] is not None}
    if not rated:
        return {'suited': None, 'best': None, 'not_suited': None}
    ranked = sorted(rated, key=lambda c: (-rated[c][0], -rated[c][1], list(CROPS).index(c)))
    best = [f'{CROPS[c].label} {rated[c][1]:.0f}%' for c in ranked if rated[c][1] >= BEST_MIN_PCT][:BEST_N]
    no = [c for c in rated if rated[c][1] < NOT_SUITED_PCT]
    not_suited = f'All {len(CROPS)} crops' if len(no) == len(CROPS) else ', '.join(CROPS[c].label for c in no)
    return {'suited': sum(p >= SUITED_PCT for _, p in rated.values()), 'best': ', '.join(best) or None,
            'not_suited': not_suited or None}


def _num(x: float, digits: int) -> float | None:
    return None if math.isnan(x) else round(float(x), digits)


def assemble(level: Level, zones: Zones, read: Callable[[str, str, str], np.ndarray]) -> tuple[dict, dict]:
    """({(crop, water): crop_values}, {'grid_cells', 'modelled_pct', 'irrigated_rated_pct', 'unmasked'}); `read` gives
    the raster of (variable, crop, water)."""
    first = read(level.variables[0], 'rice', 'rainfed')
    land = first != gs.NODATA
    lead = {'grid_cells': zones.cells(), 'modelled_pct': 100 * zones.area(land) / zones.area(), 'unmasked': []}
    rated = None
    if not level.has_yield:
        rated, lead['unmasked'] = rated_for_irrigation({c: read(gs.INDEX_30, c, 'irrigated') for c in CROPS})
        with np.errstate(invalid='ignore', divide='ignore'):
            lead['irrigated_rated_pct'] = 100 * zones.area(land & rated) / zones.area(land)
    values = {}
    for w in gs.WATER:
        for crop in CROPS:
            rasters = {v: read(v, crop, w) for v in level.variables}
            for v, a in rasters.items():
                if not np.array_equal(a != gs.NODATA, land):
                    raise ValueError(f'{v} {crop} {w}: its no-data cells differ from the rice file')
            values[crop, w] = crop_values(level, zones, rasters, rated if w == 'irrigated' else None)
    return values, lead


def place_rows(level: Level, values: dict, lead: dict, count: int) -> tuple[list[dict], list[dict]]:
    """(the layer's attribute rows, the crops table's rows), without the places' names; `n` numbers the place."""
    rows, long = [], []
    for n in range(count):
        few = lead['grid_cells'][n] < FEW_CELLS
        row = {'n': n, 'climate_years': CLIMATE, 'grid_cells': round(float(lead['grid_cells'][n]), 1),
               'few_cells': 'yes' if few else 'no', 'modelled_pct': round(float(lead['modelled_pct'][n]), 1)}
        if 'irrigated_rated_pct' in lead:
            row['irrigated_rated_pct'] = _num(lead['irrigated_rated_pct'][n], 1)
        for w in gs.WATER:
            got = {}
            for crop in CROPS:
                v = values[crop, w]
                index, pct = _num(v['index'][n], 1), _num(v['suitable_pct'][n], 1)
                got[crop] = (index, pct)
                row[f'{crop}_{w}_suitable_pct'] = pct
                item = {'n': n, 'crop': CROPS[crop].label, 'water': w, 'suitability_index': index,
                        'suitable_pct': pct}
                if level.has_yield:
                    y = _num(v['yield_kg_ha'][n], 0)
                    row[f'{crop}_{w}_yield_kg_ha'] = item['yield_kg_ha'] = None if y is None else int(y)
                    item['yield_of'] = CROPS[crop].yield_of
                long.append(item)
            row.update({f'{"crops_suited" if k == "suited" else k}_{w}': v for k, v in place_summary(got).items()})
        rows.append(row)
    return rows, long


# ── copy and the catalog entry ───────────────────────────────────────────────

def notes(level: Level, summ: dict) -> str:
    place = level.place
    if level.has_yield:
        shares = (f'The columns ending in suitable_pct give the share of all the land in the {place} that is suitable '
                  'for the crop. This is FAO\'s own measure: land that can give 40% or more of the highest yield the '
                  'crop can reach, that is very suitable, suitable and moderately suitable land together. The columns '
                  'ending in yield_kg_ha give the yield the model says good farming could reach on that land, in kg '
                  'per hectare. It is the dry weight of the harvest, except for cotton (lint) and sugarcane (sugar), '
                  'so do not compare it directly with the yields in crop statistics, which are at harvest weight. '
                  f'Yield is left blank where under {YIELD_MIN_PCT}% of the land is suitable. ')
        irrigated = 'The irrigated figures assume the water is there. They do not say that it is. '
    else:
        shares = (f'The columns ending in suitable_pct give the share of the land in the {place} that is suitable for '
                  'the crop: 1 km cells whose suitability index is above 40 out of 100, FAO\'s classes very high, '
                  'high, good and medium. This comes close to the measure in the district layer, land that can give 40% '
                  'or more of the highest yield the crop can reach, but runs up to 5 points higher on average. '
                  'This layer has no yield, because FAO publishes the attainable yield of the best land only on the '
                  '9 km grid. See the district layer for it. ')
        irrigated = ('The irrigated figures assume the water is there. They do not say that it is. At 1 km FAO rates '
                     'irrigation only on cells that already have some cropland, so the irrigated shares are of that '
                     'land, and the rain-fed shares are of all land. irrigated_rated_pct says how much of the block '
                     'that is. '
                     + (f'FAO did not leave out the other cells in its files for {and_list(summ["unmasked"])}, so '
                        'bharatlas did, to make the crops compare. ' if summ['unmasked'] else ''))
    first, last = (_day(d) for d in summ['files_updated'])
    changed = f'on {first}' if first == last else f'between {first} and {last}'
    grid = ('about 9 km (5 arc-minutes)' if level.has_yield else 'about 1 km (30 arc-seconds)')
    return (
        f'Which of 20 main crops the land and climate of each {place} suit, from the Global Agro-Ecological Zoning '
        'model, version 5 (GAEZ v5), of FAO and IIASA. This is a model of what could grow. It is not a record of what '
        'is grown and not a forecast. It uses the climate of 2001 to 2020 and high inputs: improved seed, enough '
        f'fertiliser, and good control of pests and weeds. It works on a grid of {grid} with a world soil map (HWSD), '
        'not India\'s own soil surveys, so do not use it for a field or village. We found no published check of GAEZ '
        'v5 against farm results across India, and it has not been checked by bharatlas in the field. '
        + shares + irrigated +
        f'crops_suited counts the crops that suit {SUITED_PCT}% or more of the land. The best lists give up to '
        f'{BEST_N} crops with the highest suitability index, with the share of land that suits each (at least '
        f'{BEST_MIN_PCT}%). The not_suited lists give the crops that suit under {NOT_SUITED_PCT}% of the land. '
        'We compared the district layer with the crops farmers grew in 2023-24. With irrigation, the main districts '
        'for rice, wheat, cotton, soybean, jowar and sugarcane nearly all come out as suitable. The model does badly for '
        'chickpea, and for rapeseed without irrigation: 65 of the 90 districts that grow most of the chickpea have '
        'under 10% suitable land without irrigation. Farmers sow both in winter on water left in the soil, which may '
        'be why. The yields also do not follow the yields farmers got in those districts, so use them as a rough '
        'guide only. '
        'All land counts, also forest, hills, protected areas and towns: suitable land may be under forest today, and '
        'this layer does not say it should be cleared. '
        'Rice is wetland rice, tur is pigeon pea, jowar is sorghum, bajra is pearl millet, ragi is finger millet, and '
        'chickpea is what farm statistics call gram, or chana. Rapeseed is the nearest crop GAEZ has to '
        'mustard. GAEZ has no jute, moong, urad, lentil, spices or arecanut that we could name with certainty, so they '
        'are missing here. (It has a crop called Gram, but '
        'does not say which one.) '
        f'Cells are counted by the area that lies inside each {place}. grid_cells says how many cells that is, and '
        f'few_cells is "yes" for the {summ["few_cells"]} {place}s with under {FEW_CELLS} cells: read those with care. '
        + (f'{summ["no_data"]} {place}{"s" if summ["no_data"] != 1 else ""} that GAEZ treats as sea or leaves out '
           'have no figures. ' if summ['no_data'] else '')
        + 'The table beside the map has a row for each crop with the suitability index too. '
        f'Boundaries are from the {level.zones_layer} layer. Source: FAO and IIASA, 2025, Global Agro-Ecological '
        f'Zoning version 5, accessed {_day(summ["pulled_at"])}, {SOURCE_URL}, licence CC BY 4.0. bharatlas cut the '
        f'files to India and averaged them by {place}. FAO last changed these files {changed}.')


def _day(iso: str) -> str:
    from datetime import date
    d = date.fromisoformat(iso[:10])
    return f'{d.day} {d:%B %Y}'


def catalog_entry(level: Level, summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    from populate_source_check import override
    spec, base = level.spec, f'{r2_public}/{level.spec.r2_prefix}'
    entry = {'id': spec.id, 'level': spec.level_key, 'source': spec.source, 'rows': summ['rows'],
             **pipeline.format_blocks(EXT, summ['names'], summ['sizes'], base),
             'licence': spec.licence, 'attribution': {'primary': dict(ATTRIBUTION), 'publisher': None},
             'category': spec.category, 'provenance': 'modelled', 'fetched_at': summ['pulled_at'],
             'notes': notes(level, summ), 'tables': [level.table.block(summ, base)], 'tags': list(spec.tags),
             'choropleth': dict(level.choropleth),
             # the http check reads the file's headers: the first check records them
             'source_check': {**override(spec.id), 'fingerprint': None, 'checked_at': summ['pulled_at'],
                              'changed_at': None}}
    entry['refresh'] = refresh_block(entry, prev, summ['pulled_at'])
    return entry


# ── steps ────────────────────────────────────────────────────────────────────

def step_fetch(a) -> dict:
    wanted = [(v, c.code, w) for lv in LEVELS.values() for v in lv.variables for c in CROPS.values() for w in gs.WATER]
    files = gs.fetch_all(CLIPS, wanted, a.max_minutes)
    rec = pipeline.save_pull_record(RECORD, {'files': files},
                                    stable=lambda r: {n: f['md5'] for n, f in r['files'].items()})
    log(f'{len(files)} files, pulled {rec["pulled_at"]}')
    return rec


def places(level: Level) -> tuple[Path, list[tuple[int, bytes]]]:
    """(the LGD layer's parquet as the catalog names it, [(OBJECTID, WKB)] of the places that have a shape)."""
    import bake_formats
    catalog = ROOT / 'catalog.json'
    url = bake_formats.layer_url(json.loads(catalog.read_text()), level.zones_layer, 'parquet')
    path = bake_formats.fetch_layer_file(catalog, level.zones_layer, 'parquet', WORK / url.rsplit('/', 1)[1])
    rows = make_con().execute(f"SELECT OBJECTID, ST_AsWKB(geometry) FROM read_parquet('{path.as_posix()}') "
                              'WHERE geometry IS NOT NULL ORDER BY OBJECTID').fetchall()
    return path, rows


def zones_of(level: Level) -> tuple[Path, list[int], Zones]:
    import shapely
    path, rows = places(level)
    grid = gs.grid_of(level.variables[0])
    cache = WORK / f'zones.{path.stem}.{grid.rows}x{grid.cols}.npz'
    pipeline.cached(cache, lambda part: zone_weights((shapely.from_wkb(bytes(g)) for _, g in rows), grid).save(part))
    zones = Zones.load(cache, grid)
    if zones.count != len(rows):
        raise SystemExit(f'{cache.name} holds {zones.count} places, the layer {len(rows)}: delete it and re-run')
    return path, [oid for oid, _ in rows], zones


def step_bake(a) -> dict:
    import bake_formats
    level = LEVELS[a.layer]
    if not RECORD.exists():
        raise SystemExit('run the fetch step first')
    rec = json.loads(RECORD.read_text())

    def read(variable: str, crop: str, water: str) -> np.ndarray:
        return gs.load(CLIPS / rec['files'][gs.object_name(variable, CROPS[crop].code, water)]['clip'])
    src, oids, zones = zones_of(level)
    log(f'{level.spec.id}: {zones.count} places, {len(zones.cell):,} place-cell pairs')
    values, lead = assemble(level, zones, read)
    rows, long = place_rows(level, values, lead, zones.count)
    for r in (*rows, *long):
        r['objectid'] = oids[r.pop('n')]
    out = a.out or level.out_dir
    out.mkdir(parents=True, exist_ok=True)
    path = pipeline.layer_paths(out, level.spec.basename, EXT)
    con = make_con()
    keys = ', '.join(f'b.{e} AS {c}' for c, e in level.keys.items())
    types = {'objectid': 'INTEGER', **{c: t for c, t in level.types().items() if c not in level.keys}}
    long_types = {'objectid': 'INTEGER', 'crop': 'VARCHAR', 'water': 'VARCHAR',
                  'suitability_index': 'DOUBLE', 'suitable_pct': 'DOUBLE',
                  **({'yield_kg_ha': 'INTEGER', 'yield_of': 'VARCHAR'} if level.has_yield else {})}
    with tempfile.TemporaryDirectory(prefix='bake_', dir=WORK) as tmp:
        def ndjson(name: str, data: list[dict], cols: dict[str, str]) -> str:
            f = Path(tmp) / name
            f.write_text(''.join(json.dumps(r) + '\n' for r in data))
            spec = ', '.join(f"'{c}': '{t}'" for c, t in cols.items())
            return f"read_json('{f.as_posix()}', format = 'newline_delimited', columns = {{{spec}}})"
        attrs = ', '.join(f'a."{c}"' for c in types if c != 'objectid')
        unsorted = Path(tmp) / 'unsorted.parquet'
        con.execute(f"COPY (SELECT {keys}, {attrs}, b.geometry FROM {ndjson('rows', rows, types)} a "
                    f"JOIN read_parquet('{src.as_posix()}') b ON a.objectid = b.OBJECTID ORDER BY a.objectid) "
                    f"TO '{unsorted.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        n, prop_cols = pipeline.rebake_flatten_bbox(unsorted, path['parquet'], con)
        if n != len(rows):
            raise SystemExit(f'{n} rows written of {len(rows)}')
        table_rows = level.table.write(
            con, f"SELECT {keys}, t.* EXCLUDE (objectid) FROM {ndjson('long', long, long_types)} t "
                 f"JOIN read_parquet('{src.as_posix()}') b ON t.objectid = b.OBJECTID",
            f'crop, water DESC, {", ".join(level.keys)}, suitability_index', out)
    files = bake_formats.write_all_formats(con, path, level.spec.id, prop_cols, level.tile_fields,
                                           shp_names=level.shp_names())
    tables = pipeline.sizes_and_names(level.table.paths(out))
    used = [f for name, f in rec['files'].items() if name.split('/')[3] in level.variables]
    summary = {'rows': n, 'pulled_at': rec['pulled_at'], 'places_from': src.name,
               'few_cells': sum(r['few_cells'] == 'yes' for r in rows),
               'no_data': sum(r['crops_suited_rainfed'] is None for r in rows), 'unmasked': lead['unmasked'],
               'files_updated': [min(f['updated'] for f in used), max(f['updated'] for f in used)],
               'table_rows': {level.table.id: table_rows},
               'sizes': {**files['sizes'], **tables['sizes']}, 'names': {**files['names'], **tables['names']}}
    pipeline.write_json(level.summary, summary)
    log(json.dumps(summary, indent=1))
    return summary


def step_upload(a) -> dict[str, str]:
    level = LEVELS[a.layer]
    out = a.out or level.out_dir
    names = level.spec.upload(out, extra=level.table.paths(out))
    if names != {k: v for k, v in json.loads(level.summary.read_text())['names'].items() if k in names}:
        raise SystemExit('uploaded names differ from the bake summary: bake again')
    return names


def register(level: Level, catalog: Path, manifest: Path, r2_public: str | None = None) -> None:
    """Patch catalog.json and the manifest in place (never rebuild). Idempotent."""
    level.spec.register(lambda summ, prev, r2: catalog_entry(level, summ, prev, r2),
                        lambda summ, _r2: level.spec.manifest_row(
                            summ, notes(level, summ), version={'source_version': 'GAEZ v5, files updated '
                                                               + ' to '.join(d[:10] for d in summ['files_updated'])}),
                        catalog, manifest, level.summary, r2_public)


def resumable_fetch(a) -> dict:
    try:
        return step_fetch(a)
    except pipeline.OutOfTime as e:
        log(f'STOPPED: {e}; finished clips are cached, re-run to continue')
        sys.exit(3)


def main() -> None:
    pipeline.step_cli(__doc__, {
        'fetch': resumable_fetch, 'bake': step_bake, 'upload': step_upload,
        'register': lambda a: register(LEVELS[a.layer], a.catalog, a.manifest)},
        ('--layer', {'choices': list(LEVELS), 'default': 'districts'}),
        ('--max-minutes', {'type': float, 'default': 25.0, 'help': "the fetch's own time limit"}),
        ('--out', {'type': Path, 'default': None}),
        ('--catalog', {'type': Path, 'default': pipeline.CATALOG_PATH}),
        ('--manifest', {'type': Path, 'default': pipeline.MANIFEST_PATH}))


if __name__ == '__main__':
    main()
