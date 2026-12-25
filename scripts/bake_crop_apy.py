#!/usr/bin/env python3
"""
Bake crop_apy_districts: crop area, production and yield per LGD district for the latest year every state reported,
with two tables beside it that hold every year as published.

Source: India Data Portal (ISB), package area-production-yield-apy (ODC-BY 1.0), two CSV files of the Directorate of
Economics and Statistics (DES), Ministry of Agriculture and Farmers Welfare, both keyed by LGD district code:
    upag  30 field crops, 2013-14 to 2024-25, seasons Kharif, Rabi and Summer. The portal turned the bales of cotton,
          jute and mesta into tonnes. The layer and the `by_year` table come from it.
    des   53 to 101 crops, 1997-98 to 2022-23, with fruit, vegetables, spices and coconut. The `more_crops` table. Its
          "Total" season rows repeat the other seasons, and its "Tonnes" are bales for cotton, jute and mesta and nuts
          for coconut: the table keeps every value as published and says so in two added columns. That the unit is
          bales is checked on each bake: the same rows in the two files differ by exactly 0.17 (cotton) and 0.18.

Steps (each safe to run again; CROP_APY_DATA points the data folder elsewhere, default data/):
    python3 -u scripts/bake_crop_apy.py fetch      # both CSVs, resumable, md5-named; a second run fetches nothing
    python3 -u scripts/bake_crop_apy.py bake
    python3 -u scripts/bake_crop_apy.py upload     # OWNER ONLY: md5-skipped uploads to R2
    python3 -u scripts/bake_crop_apy.py register   # OWNER ONLY: patch catalog + manifest

Edge cases: a district without rows reads "no" in `reported` with nulls, never zero; a crop without a row is null;
production missing for part of a crop's area is named in `production_missing`, and the yield is that of the area it
covers; a changed header, an unknown district code, a repeated row or a changed unit stops the bake.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
from layer_tables import Table  # noqa: E402
from pipeline import and_list, log, make_con  # noqa: E402

LAYER_ID = 'crop_apy_districts'
DATA = Path(os.environ.get('CROP_APY_DATA', ROOT / 'data'))
WORK = DATA / 'work' / LAYER_ID
RAW = WORK / 'raw'
RECORD = WORK / 'sources.json'
SUMMARY = DATA / f'{LAYER_ID}.summary.json'
EXT = pipeline.ALL_FORMATS

PACKAGE = 'area-production-yield-apy'
PACKAGE_API = f'https://ckan.indiadataportal.com/api/3/action/package_show?id={PACKAGE}'
PACKAGE_PAGE = f'https://ckan.indiadataportal.com/dataset/{PACKAGE}'
RESOURCES = {'upag': '9668b3f8-8e23-45a5-b290-4193cbacc670', 'des': 'a000ce51-a257-42e3-8ab7-3cd212966f88'}
COLUMNS = {
    'upag': ['id', 'year', 'state_name', 'state_code', 'district_name', 'district_code', 'season', 'crop_category',
             'crop_name', 'crop_code', 'area', 'production', 'yield'],
    'des': ['id', 'year', 'state_name', 'state_code', 'district_name', 'district_code', 'crop_name', 'crop_code',
            'crop_type', 'season', 'area', 'area_unit', 'production', 'production_unit', 'yield', 'yield_unit'],
}
# Regions of Puducherry the upag file lists without a code: LGD has no district for them.
NO_LGD_DISTRICT = ('Yanam', 'Mahe')
SEASONS = ('Kharif', 'Rabi', 'Summer')

# The crops that get columns: those with 5 lakh hectares or more in the country in 2023-24, largest first (the bake
# checks it), leaving out "Other Pulses", which is several crops. Source name -> (column, shapefile prefix).
CROPS: dict[str, tuple[str, str]] = {
    'Rice': ('rice', 'rice'), 'Wheat': ('wheat', 'whea'), 'Soybean': ('soybean', 'soyb'), 'Cotton': ('cotton', 'cott'),
    'Maize': ('maize', 'maiz'), 'Gram': ('gram', 'gram'), 'Rapeseed & Mustard': ('rapeseed_mustard', 'must'),
    'Bajra': ('bajra', 'bajr'), 'Sugarcane': ('sugarcane', 'suga'), 'Moong': ('moong', 'moon'),
    'Groundnut': ('groundnut', 'grou'), 'Jowar': ('jowar', 'jowa'), 'Tur': ('tur', 'tur'), 'Urad': ('urad', 'urad'),
    'Guarseed': ('guarseed', 'guar'), 'Lentil': ('lentil', 'lent'), 'Sesamum': ('sesamum', 'sesa'),
    'Ragi': ('ragi', 'ragi'), 'Castorseed': ('castorseed', 'cast'), 'Jute': ('jute', 'jute'),
    'Barley': ('barley', 'barl'), 'Tobacco': ('tobacco', 'toba'),
}
CROP_MIN_HA = 500_000
MEASURES = {'area_ha': 'ha', 'production_t': 'pr', 'yield_kg_ha': 'yd'}
MAIN_N = 5

# "Tonnes" in the des file that are something else.
BALES = {'Cotton(Lint)': 170, 'Jute': 180, 'Mesta': 180, 'Jute & Mesta': 180}
TRUE_UNIT_SQL = ('CASE ' + ' '.join(f"WHEN crop_name = '{c}' THEN 'bales of {kg} kg'" for c, kg in BALES.items())
                 + " WHEN crop_name = 'Coconut' THEN 'nuts' ELSE 'tonnes' END")
# des crop -> the upag crop it is compared with
RATIO_PAIRS = {'Cotton(Lint)': 'Cotton', 'Jute': 'Jute', 'Mesta': 'Mesta', 'Rice': 'Rice'}

SOURCE = 'India Data Portal (DES crop statistics)'
LICENCE = 'ODC-BY-1.0'
ATTRIBUTION = {'name': 'Directorate of Economics and Statistics, Ministry of Agriculture and Farmers Welfare',
               'url': 'https://upag.gov.in/'}
PUBLISHER = {'name': 'India Data Portal, Indian School of Business (ODC-BY)', 'url': PACKAGE_PAGE}
R2_PREFIX = 'agriculture/crop-apy-districts'
TAGS = ['crop production', 'crop area', 'crop yield', 'APY', 'agriculture statistics', 'what grows here', 'kharif',
        'rabi', 'foodgrain', 'paddy', 'dhan', 'gehu', 'makka', 'millets', 'pulses', 'dal', 'oilseeds', 'arhar', 'chana',
        'sarson', 'mungfali', 'kapas', 'ganna', 'UPAg', 'DES', 'ISB', 'district', 'zilla', 'farming', 'kheti']
SPEC = pipeline.LayerSpec(
    LAYER_ID, 'Crop area, production and yield by district (2023-24)', 'districts',
    'What each district grew in 2023-24: area, production and yield of 22 main crops, from the crop statistics of the '
    'Ministry of Agriculture. Tables beside the map hold every year from 1997-98 to 2024-25.',
    'agriculture', SOURCE, LICENCE, ATTRIBUTION, 'Crop_APY_Districts_2023_24', R2_PREFIX, TAGS, level=LAYER_ID,
    source_url=PACKAGE_PAGE, source_org='India Data Portal (ISB), from DES', as_built=True)
CHOROPLETH = {'column': 'crop_area_pct_of_land', 'label': 'Crop area of all seasons, 2023-24',
              'unit': '% of the district', 'breaks': [15, 40, 70, 100]}
TILE_FIELDS = ('district', 'state', 'data_year', 'reported', 'not_reported_because', 'main_crops', 'crop_area_ha',
               'crop_area_pct_of_land', 'kharif_area_ha', 'rabi_area_ha', 'summer_area_ha')
BY_YEAR = Table('by_year', 'Every year, 2013-14 to 2024-25 (30 field crops)',
                'One row for each year, district, crop and season, as published: area in hectares, production in '
                'tonnes, yield in kg per hectare', 'Crop_APY_By_Year')
MORE_CROPS = Table('more_crops', 'More crops, 1997-98 to 2022-23',
                   'An older and wider file, as published, with fruit, vegetables, spices and coconut. Leave out rows '
                   'where repeats_other_seasons is yes when you add up, and read true_production_unit: some '
                   '"tonnes" are bales or nuts', 'Crop_APY_More_Crops')
TABLES = (BY_YEAR, MORE_CROPS)


def types() -> dict[str, str]:
    lead = {'dist_lgd': 'INTEGER', 'district': 'VARCHAR', 'state_lgd': 'INTEGER', 'state': 'VARCHAR',
            'data_year': 'VARCHAR', 'reported': 'VARCHAR', 'not_reported_because': 'VARCHAR', 'main_crops': 'VARCHAR',
            'crops_reported': 'INTEGER', 'crop_area_ha': 'DOUBLE', 'crop_area_pct_of_land': 'DOUBLE',
            **{f'{s.lower()}_area_ha': 'DOUBLE' for s in SEASONS}, 'production_missing': 'VARCHAR'}
    return {**lead, **{f'{col}_{m}': 'INTEGER' if m == 'yield_kg_ha' else 'DOUBLE'
                       for col, _ in CROPS.values() for m in MEASURES}}


def shp_names() -> dict[str, str]:
    short = {'data_year': 'data_year', 'not_reported_because': 'why_not', 'crops_reported': 'crops_n',
             'crop_area_ha': 'crop_ha', 'crop_area_pct_of_land': 'crop_pct', 'kharif_area_ha': 'kharif_ha',
             'rabi_area_ha': 'rabi_ha', 'summer_area_ha': 'summer_ha', 'production_missing': 'prod_miss',
             **{f'{col}_{m}': f'{s}_{ms}' for col, s in CROPS.values() for m, ms in MEASURES.items()}}
    return {c: short.get(c, c) for c in types()}


# ── pure: a district's row ───────────────────────────────────────────────────

def short_year(year: str) -> str:
    """'2023-2024' -> '2023-24'."""
    return f'{year[:5]}{year[-2:]}'


def latest_complete_year(states: Mapping[str, set]) -> str:
    """The newest year in which every state of the complete year before it still reports."""
    complete, *later = sorted(states)
    for year in later:
        if states[complete] <= states[year]:
            complete = year
    return complete


def true_unit(crop: str) -> str:
    """What the des file's "Tonnes" of production are for this crop."""
    if crop in BALES:
        return f'bales of {BALES[crop]} kg'
    return 'nuts' if crop == 'Coconut' else 'tonnes'


def check_ratios(ratios: Mapping[str, float]) -> None:
    """upag production over des production, for the same rows: the bale's weight in tonnes, or 1."""
    for crop, got in ratios.items():
        want = BALES.get(crop, 1000) / 1000
        if abs(got - want) > 0.002:
            raise ValueError(f'{crop}: the two files differ by {got:.4f}, expected {want}: their units changed')


def _sum(values: Iterable[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return sum(got) if got else None


def _round(v: float | None, digits: int = 2) -> float | None:
    return None if v is None else round(v, digits)


def district_row(recs: list[dict], land_ha: float) -> dict:
    """One district's columns for the year, from its rows {crop, season, area, production}. Sums run over the seasons;
    the yield is production over the area that has a production figure."""
    crops: dict[str, list[dict]] = {}
    for r in recs:
        crops.setdefault(r['crop'], []).append(r)
    area = {c: _sum(r['area'] for r in rs) for c, rs in crops.items()}
    total = _sum(area.values())
    top = sorted((c for c in area if area[c] and area[c] >= 0.01 * total), key=lambda c: (-area[c], c))[:MAIN_N]
    missing = []
    for c in sorted(crops, key=lambda c: (-(area[c] or 0), c)):
        gap = _sum(r['area'] for r in crops[c] if r['production'] is None) or 0
        if gap and gap >= 0.01 * area[c]:
            whole = all(r['production'] is None for r in crops[c])
            missing.append(f'{c} (all)' if whole else f'{c} ({100 * gap / area[c]:.0f}% of its area)')
    row = {'main_crops': ', '.join(f'{c} {100 * area[c] / total:.0f}%' for c in top) or None,
           'crops_reported': len(crops), 'crop_area_ha': _round(total),
           'crop_area_pct_of_land': _round(None if total is None else 100 * total / land_ha, 1),
           **{f'{s.lower()}_area_ha': _round(_sum(r['area'] for r in recs if r['season'] == s)) for s in SEASONS},
           'production_missing': ', '.join(missing) or None}
    for name, (col, _) in CROPS.items():
        rs = crops.get(name, [])
        both = [r for r in rs if r['area'] and r['production'] is not None]
        a = _sum(r['area'] for r in both)
        row[f'{col}_area_ha'] = _round(area.get(name))
        row[f'{col}_production_t'] = _round(_sum(r['production'] for r in rs))
        row[f'{col}_yield_kg_ha'] = round(1000 * sum(r['production'] for r in both) / a) if a else None
    return row


def not_reported_note(years: list[str], year: str) -> str | None:
    """Why a district has no figures for `year`, from the years it does have; None when it has them."""
    if year in years:
        return None
    if not years:
        return 'No figures for this district in any year'
    note = f'No figures for {short_year(year)}'
    if min(years) > year:
        return f'{note}. The first are for {short_year(min(years))}'
    if max(years) < year:
        return f'{note}. The last are for {short_year(max(years))}'
    return note


# ── copy and the catalog entry ───────────────────────────────────────────────

def indian(n: float) -> str:
    """719860 -> '7,19,860'."""
    return re.sub(r'(?<=\d)(?=(\d\d)*\d{3}$)', ',', str(round(n)))


def odd_note(odd: list[dict]) -> str:
    if not odd:
        return ''
    by_crop: dict[str, list[str]] = {}
    for o in odd:
        by_crop.setdefault(o['crop'].lower(), []).append(
            f'{o["state"]} {short_year(o["year"])} ({indian(o["production"])} tonnes from {indian(o["area"])} hectares)')
    return ('Some production figures cannot be right. They are far too low or too high at the source, '
            'and are kept as published: ' + '; '.join(f'{crop} in {and_list(where)}' for crop, where in by_crop.items())
            + '. ')


def misfit_note(odd: list[dict]) -> str:
    if not odd:
        return ''
    by_crop: dict[str, dict[str, list[str]]] = {}
    for o in odd:
        states = by_crop.setdefault(o['crop'].lower().replace('(lint)', ''), {})
        states.setdefault(o['state'].replace(' And ', ' and '), []).append(short_year(o['year']))
    return ('In some of its rows the production does not fit the area, so one of the two is wrong at the source: '
            + '; '.join(f'{crop} in ' + ', '.join(f'{state} ({and_list(years)})' for state, years in states.items())
                        for crop, states in by_crop.items()) + '. ')


def odd_area_note(odd: list[dict]) -> str:
    if not odd:
        return ''
    return ('Some of its older areas cannot be right, and are kept as published (hectares): '
            + and_list([f'{o["crop"].lower()} in {o["state"]} {short_year(o["year"])} ({indian(o["area"])})' for o in odd])
            + '. ')


def notes(summ: dict) -> str:
    year = short_year(summ['data_year'])
    last = short_year(summ['years'][1])
    n = summ['not_reported']
    return (
        f'Area, production and yield of crops in each district in {year}, from the crop statistics of the Directorate '
        'of Economics and Statistics (DES), Ministry of Agriculture and Farmers Welfare, as the India Data Portal of '
        f'the Indian School of Business publishes them. {year} is the latest year with figures from every state that sends them: '
        + (f'{last} has none from {and_list(summ["states_missing_after"])}. ' if summ['states_missing_after'] else '')
        + f'{summ["districts_reported"]} districts have figures. {n} have none, and read "no" under reported. Most '
        'are new districts, whose crops may still be counted under the district they were made from, or cities. The '
        'figures of such an older district still cover its old, larger area, so crop_area_pct_of_land is too high there '
        '(Hisar, Bharatpur and Alwar, for example). '
        'Blank means not reported. It is not zero. '
        'Area is in hectares, production in tonnes and yield in kg per hectare, at harvest weight. We added up the '
        'Kharif, Rabi and Summer rows, and worked out the yield from those sums. A field sown twice in the year '
        'counts twice in crop_area_ha, so crop_area_pct_of_land can be above 100. It covers 30 field crops. Fruit, '
        'vegetables, spices, tea, coffee and coconut are not in it. The 22 crops with 5 lakh hectares or more in the '
        'country have their own columns, and the by_year table has all 30. Yields worked out from a few hectares can '
        'be odd. Where the source has area but no production, production_missing names the crop. '
        'Cotton is lint. The states report cotton, jute and mesta in bales, and the India Data Portal turned them '
        'into tonnes (170 kg a bale for cotton, 180 kg for jute and mesta). '
        f'The by_year table has every row from {short_year(summ["years"][0])} to {last}, as published. '
        + odd_note(summ['odd_years']) +
        f'The source does not say whether the {year} and {last} figures are final or provisional. Added up for the '
        'country, they are within 1% of the ministry\'s Final Estimates for rice and wheat. For 2016-17 to 2022-23 '
        'the district figures add up to more than the ministry\'s Final Estimates, by 2% to 17% for rice and by 12% '
        'to 23% for wheat, so do not compare production in those years with later ones without care. '
        f'The more_crops table is an older file from {short_year(summ["more_years"][0])} to '
        f'{short_year(summ["more_years"][1])} with fruit, vegetables, spices and coconut too. It is as published, '
        'and has two traps. Rows with the season "Total" repeat the other seasons, so adding all rows counts them '
        'twice: they are marked yes under repeats_other_seasons. And its production column always says tonnes, but '
        'cotton is in bales of 170 kg, jute and mesta are in bales of 180 kg, and coconut is a number of nuts: '
        'true_production_unit gives the real unit. The yield column has the same trap: for these crops it is bales '
        'or nuts per hectare. '
        + odd_area_note(summ['odd_areas']) + misfit_note(summ['misfits']) +
        'Boundaries are from the lgd_districts layer, matched by LGD code. Yanam and Mahe have no district of their own '
        'there, so their few hundred hectares are only in the table. '
        + (f'{and_list(summ["undrawn"])}: these have figures but no boundary there, so they are only in the table. '
           if summ['undrawn'] else '')
        + 'Contains information from Area, Production, Yield (APY), India Data Portal, which is made available under '
        'the ODC Attribution License.')


def catalog_entry(summ: dict, prev: dict, r2_public: str) -> dict:
    from populate_refresh import refresh_block
    from populate_source_check import override
    base = f'{r2_public}/{R2_PREFIX}'
    entry = {'id': LAYER_ID, 'level': LAYER_ID, 'source': SOURCE, 'rows': summ['rows'],
             **pipeline.format_blocks(EXT, summ['names'], summ['sizes'], base),
             'licence': LICENCE, 'attribution': {'primary': dict(ATTRIBUTION), 'publisher': dict(PUBLISHER)},
             'category': SPEC.category, 'provenance': 'curated', 'fetched_at': summ['pulled_at'],
             'notes': notes(summ), 'tables': [t.block(summ, base) for t in TABLES], 'tags': list(TAGS),
             'choropleth': dict(CHOROPLETH),
             'source_check': {**override(LAYER_ID), 'fingerprint': summ.get('fingerprint'),
                              'checked_at': summ['pulled_at'], 'changed_at': None}}
    entry['refresh'] = refresh_block(entry, prev, summ['pulled_at'])
    return entry


# ── steps ────────────────────────────────────────────────────────────────────

def pick_resources(package: dict) -> dict[str, dict]:
    by_id = {r['id']: r for r in package.get('resources') or []}
    missing = [k for k, rid in RESOURCES.items() if rid not in by_id]
    if missing:
        raise SystemExit(f'the dataset has no resource for {missing}: look at {PACKAGE_PAGE}')
    return {k: {'url': by_id[rid]['url'], 'size': by_id[rid].get('size'),
                'last_modified': by_id[rid].get('last_modified')} for k, rid in RESOURCES.items()}


def check_header(path: Path, name: str) -> None:
    with path.open(newline='', encoding='utf-8') as f:
        got = next(csv.reader(f))
    if got != COLUMNS[name]:
        raise ValueError(f'{name}: its columns changed: {got}')


def raw_name(name: str, last_modified: str | None) -> str:
    """The file's name on disk: its change date and time, so two changes on one day are two files."""
    stamp = re.sub(r'[^0-9T-]', '', (last_modified or '')[:19])
    return f'{name}.{stamp or "undated"}.csv'


def step_fetch(_a) -> dict:
    """Each file once per upstream version (its name carries the portal's change date)."""
    from check_updates import ckan_files_fingerprint
    package = pipeline.get_json(PACKAGE_API)['result']
    files = {}
    RAW.mkdir(parents=True, exist_ok=True)
    for name, res in pick_resources(package).items():
        dest = RAW / raw_name(name, res['last_modified'])
        pipeline.download(res['url'], dest)
        check_header(dest, name)
        files[name] = {**res, 'file': dest.name, 'md5': pipeline.file_md5(dest), 'bytes': dest.stat().st_size}
        log(f'  {dest.name}: {files[name]["bytes"]:,} B')
    rec = pipeline.save_pull_record(
        RECORD, {'files': files, 'licence': package.get('license_title'),
                 'fingerprint': ckan_files_fingerprint(package)},
        stable=lambda r: {k: f['md5'] for k, f in r['files'].items()})
    log(f'pulled {rec["pulled_at"]}; licence "{rec["licence"]}"')
    return rec


def load_tables(con, files: Mapping[str, Path]) -> None:
    """upag and des as DuckDB tables: figures as numbers, codes as printed."""
    kinds = {**dict.fromkeys(('id', 'state_code', 'district_code'), 'INTEGER'),
             **dict.fromkeys(('area', 'production', 'yield'), 'DOUBLE')}
    for name, path in files.items():
        cols = ', '.join(f"'{c}': '{kinds.get(c, 'VARCHAR')}'" for c in COLUMNS[name])
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_csv('{path.as_posix()}', header = true, "
                    f"nullstr = '', columns = {{{cols}}})")


# A state's yield of a crop this many times off its usual (median) one is a slip in the source, not a bad season.
ODD_TIMES = 20
# Below this many hectares yields jump about, so they are not looked at.
ODD_MIN_HA = 20_000
# The same for area, in the older file: a crop can grow or shrink a lot, but not this much in a big way.
ODD_AREA_TIMES, ODD_AREA_MIN_HA = 40, 1_000_000


def dict_rows(cur) -> list[dict]:
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def odd_years(con, table: str = 'upag') -> list[dict]:
    """State-years of a crop whose production does not fit its area, going by the state's usual yield."""
    return dict_rows(con.execute(f"""
        WITH s AS (SELECT crop_name AS crop, state_name AS state, year, sum(area) AS area,
                          sum(production) AS production, sum(production) * 1000 / sum(area) AS y
                   FROM {table} WHERE production IS NOT NULL AND area > 0 AND season <> 'Total' GROUP BY 1, 2, 3),
             u AS (SELECT *, median(y) OVER (PARTITION BY crop, state) AS usual FROM s)
        SELECT crop, state, year, area, production, round(usual) AS usual_yield FROM u
        WHERE area > $ha AND (y < usual / $times OR y > usual * $times)
        ORDER BY crop, area DESC, state, year""", {'ha': ODD_MIN_HA, 'times': ODD_TIMES}))


def odd_areas(con) -> list[dict]:
    """State-years of a crop in the older file whose area cannot be right, going by the state's usual area."""
    return dict_rows(con.execute("""
        WITH s AS (SELECT crop_name AS crop, state_name AS state, year, sum(area) AS area
                   FROM des WHERE season <> 'Total' GROUP BY 1, 2, 3),
             u AS (SELECT *, median(area) OVER (PARTITION BY crop, state) AS usual FROM s)
        SELECT crop, state, year, area, usual AS usual_area FROM u WHERE area > $ha AND area > usual * $times
        ORDER BY area DESC, crop, state, year""", {'ha': ODD_AREA_MIN_HA, 'times': ODD_AREA_TIMES}))


def odd_figures(con) -> dict[str, list[dict]]:
    """What the notes say cannot be right, kept in the summary. An area named as wrong is not named twice."""
    areas = odd_areas(con)
    named = {(o['crop'], o['state'], o['year']) for o in areas}
    return {'odd_years': odd_years(con), 'odd_areas': areas,
            'misfits': [o for o in odd_years(con, 'des') if (o['crop'], o['state'], o['year']) not in named]}


def check_yields(con) -> None:
    """The older file's yield is its production over its area, so in bales or nuts where production is."""
    for crop in (*BALES, 'Coconut'):
        got = con.execute('SELECT median(yield / (production / area)) FROM des '
                          'WHERE crop_name = ? AND area > 0 AND production > 0', [crop]).fetchone()[0]
        if got is not None and abs(got - 1) > 0.002:
            raise ValueError(f'des: the yield of {crop} is {got:.4f} of production over area: its unit changed')


def check_source(con) -> None:
    """Stop when the files no longer are what the notes say of them."""
    for name in RESOURCES:
        twice = con.execute(f'SELECT count(*) FROM (SELECT 1 FROM {name} GROUP BY year, district_code, district_name, '
                            'crop_name, season '
                            'HAVING count(*) > 1)').fetchone()[0]
        if twice:
            raise ValueError(f'{name}: {twice} district, crop and season rows appear twice')
    seasons = {r[0] for r in con.execute('SELECT DISTINCT season FROM upag').fetchall()}
    if seasons != set(SEASONS):
        raise ValueError(f'upag: seasons are {sorted(seasons)}')
    alone = con.execute("SELECT count(*) FROM (SELECT 1 FROM des GROUP BY year, district_code, crop_name "
                        "HAVING bool_or(season = 'Total') AND count(*) = 1)").fetchone()[0]
    if alone:
        raise ValueError(f'des: {alone} Total rows stand alone, so they no longer only repeat the seasons')
    ratios = {}
    for d, u in RATIO_PAIRS.items():
        ratios[d] = con.execute("""
            SELECT median(u.production / d.production) FROM des d JOIN upag u
              ON d.year = u.year AND d.district_code = u.district_code AND d.season = u.season
            WHERE d.crop_name = ? AND u.crop_name = ? AND d.production > 0 AND u.production > 0""", [d, u]).fetchone()[0]
    check_ratios(ratios)
    check_yields(con)
    log(f'production in upag / des: {ratios}')


def check_codes(con, known: set[int]) -> None:
    """Every row must carry a district code of lgd_districts, but for the places LGD has no district for."""
    for name in RESOURCES:
        odd = [(c, n) for c, n in con.execute(f'SELECT DISTINCT district_code, district_name FROM {name}').fetchall()
               if c not in known and not (c is None and n in NO_LGD_DISTRICT)]
        if odd:
            raise ValueError(f'{name}: districts not in lgd_districts: {odd[:10]}')


def step_bake(a) -> dict:
    import bake_formats
    if not RECORD.exists():
        raise SystemExit('run the fetch step first')
    rec = json.loads(RECORD.read_text())
    files = {k: RAW / f['file'] for k, f in rec['files'].items()}
    for k, p in files.items():
        if pipeline.file_md5(p) != rec['files'][k]['md5']:
            raise SystemExit(f'{p} is not the file that was fetched: delete it and run fetch again')
    con = make_con()
    load_tables(con, files)
    check_source(con)
    url = bake_formats.layer_url(json.loads(pipeline.CATALOG_PATH.read_text()), 'lgd_districts', 'parquet')
    lgd = bake_formats.fetch_layer_file(pipeline.CATALOG_PATH, 'lgd_districts', 'parquet', WORK / url.rsplit('/', 1)[1])
    districts = con.execute(f"SELECT OBJECTID, dist_lgd, dtname, stname, geometry IS NOT NULL, "
                            f"ST_Area_Spheroid(geometry) / 1e4 FROM read_parquet('{lgd.as_posix()}') "
                            'ORDER BY OBJECTID NULLS LAST, dist_lgd').fetchall()
    check_codes(con, {d[1] for d in districts if d[1]})

    states: dict[str, set] = {}
    names: dict[int, str] = {}
    for y, s, sn in con.execute('SELECT DISTINCT year, state_code, state_name FROM upag').fetchall():
        states.setdefault(y, set()).add(s)
        names[s] = sn
    year = latest_complete_year(states)
    if short_year(year).replace('-', '_') not in SPEC.basename:
        raise SystemExit(f'the latest complete year is now {year}: change the title, file name and notes, then bake')
    big = {r[0] for r in con.execute('SELECT crop_name FROM upag WHERE year = ? GROUP BY 1 HAVING sum(area) >= ?',
                                     [year, CROP_MIN_HA]).fetchall()} - {'Other Pulses'}
    if big != set(CROPS):
        raise SystemExit(f'the crops with {CROP_MIN_HA:,} ha changed: {sorted(big ^ set(CROPS))}')
    years: dict[int, list[str]] = {}
    for d, y in con.execute('SELECT DISTINCT district_code, year FROM upag').fetchall():
        years.setdefault(d, []).append(y)
    recs: dict[int, list[dict]] = {}
    for d, crop, season, area, production in con.execute(
            'SELECT district_code, crop_name, season, area, production FROM upag WHERE year = ? ORDER BY id',
            [year]).fetchall():
        recs.setdefault(d, []).append({'crop': crop, 'season': season, 'area': area, 'production': production})
    rows, undrawn = [], []
    for oid, code, dist, _st, drawn, land in districts:
        if not drawn:
            if code in recs:
                undrawn.append(dist)
            continue
        why = not_reported_note(years.get(code, []), year)
        rows.append({'objectid': oid, 'data_year': short_year(year), 'reported': 'no' if why else 'yes',
                     'not_reported_because': why, **({} if why else district_row(recs[code], land))})
    out = a.out or DATA / 'baked' / R2_PREFIX
    out.mkdir(parents=True, exist_ok=True)
    path = pipeline.layer_paths(out, SPEC.basename, EXT)
    cols = {c: t for c, t in types().items() if c not in ('dist_lgd', 'district', 'state_lgd', 'state')}
    with tempfile.TemporaryDirectory(prefix='bake_', dir=WORK) as tmp:
        ndjson, unsorted = Path(tmp) / 'rows.ndjson', Path(tmp) / 'unsorted.parquet'
        ndjson.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        spec = ', '.join(f"'{c}': '{t}'" for c, t in {'objectid': 'INTEGER', **cols}.items())
        con.execute(f"COPY (SELECT b.dist_lgd, b.dtname AS district, b.state_lgd, b.stname AS state, "
                    f"{', '.join(f'a.{c}' for c in cols)}, b.geometry FROM read_json('{ndjson.as_posix()}', "
                    f"format = 'newline_delimited', columns = {{{spec}}}) a JOIN read_parquet('{lgd.as_posix()}') b "
                    f"ON a.objectid = b.OBJECTID ORDER BY a.objectid) TO '{unsorted.as_posix()}' "
                    '(FORMAT parquet, COMPRESSION zstd)')
        n, prop_cols = pipeline.rebake_flatten_bbox(unsorted, path['parquet'], con)
    if n != len(rows):
        raise SystemExit(f'{n} rows written of {len(rows)}')
    table_rows = {
        BY_YEAR.id: BY_YEAR.write(con, 'SELECT * FROM upag', 'crop_name, year, district_code, district_name, season', out),
        MORE_CROPS.id: MORE_CROPS.write(
            con, f"SELECT *, {TRUE_UNIT_SQL} AS true_production_unit, "
                 "CASE WHEN season = 'Total' THEN 'yes' ELSE 'no' END AS repeats_other_seasons FROM des",
            'crop_name, year, district_code, season', out)}
    made = bake_formats.write_all_formats(con, path, LAYER_ID, prop_cols, TILE_FIELDS, shp_names=shp_names())
    extra = pipeline.sizes_and_names({k: p for t in TABLES for k, p in t.paths(out).items()})
    des_years = con.execute('SELECT min(year), max(year) FROM des').fetchone()
    later = [y for y in states if y > year]
    gone = sorted({names[s] for y in later for s in states[year] - states[y]})
    summary = {'rows': n, 'pulled_at': rec['pulled_at'], 'fingerprint': rec['fingerprint'], 'data_year': year,
               'districts_reported': sum(r['reported'] == 'yes' for r in rows),
               'not_reported': sum(r['reported'] == 'no' for r in rows), 'undrawn': undrawn,
               **odd_figures(con),
               'states_missing_after': [s.removeprefix('The ').replace(' And ', ' and ') for s in gone],
               'years': [min(states), max(states)], 'more_years': list(des_years), 'table_rows': table_rows,
               'files': {k: {f: v[f] for f in ('file', 'md5', 'last_modified')} for k, v in rec['files'].items()},
               'sizes': {**made['sizes'], **extra['sizes']}, 'names': {**made['names'], **extra['names']}}
    pipeline.write_json(SUMMARY, summary)
    log(json.dumps(summary, indent=1))
    return summary


def step_upload(a) -> dict[str, str]:
    out = a.out or DATA / 'baked' / R2_PREFIX
    names = SPEC.upload(out, extra={k: p for t in TABLES for k, p in t.paths(out).items()})
    recorded = json.loads(SUMMARY.read_text())['names']
    if any(recorded[k] != v for k, v in names.items()):
        raise SystemExit('uploaded names differ from the bake summary: bake again')
    return names


def register(catalog: Path = pipeline.CATALOG_PATH, manifest: Path = pipeline.MANIFEST_PATH,
             r2_public: str | None = None) -> None:
    """Patch catalog.json and the manifest in place (never rebuild). Idempotent."""
    SPEC.register(catalog_entry, lambda summ, _r2: SPEC.manifest_row(
        summ, notes(summ), version={'source_version': '; '.join(
            f'{k} {f["last_modified"][:10]} md5 {f["md5"]}' for k, f in summ['files'].items())}),
        catalog, manifest, SUMMARY, r2_public)


def main() -> None:
    pipeline.run_cli(SPEC, {
        'fetch': step_fetch, 'bake': step_bake, 'upload': step_upload,
        'register': lambda a: register(a.catalog, a.manifest)},
        ('--out', {'type': Path, 'default': None}),
        ('--catalog', {'type': Path, 'default': pipeline.CATALOG_PATH}),
        ('--manifest', {'type': Path, 'default': pipeline.MANIFEST_PATH}), doc=__doc__)


if __name__ == '__main__':
    main()
