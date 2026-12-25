"""Tests for bake_crop_apy.py: the year shown, sums per district, true units, what is not reported, notes, entry.

Run: python3 -m pytest scripts/test_bake_crop_apy.py -q -p no:cacheprovider -p no:recording
"""
import json
import re

import pytest

import bake_crop_apy as apy
import pipeline
from bake_crop_apy import CROPS, district_row, latest_complete_year, not_reported_note, true_unit


class TestYear:
    def test_latest_year_in_which_no_state_drops_out(self):
        assert latest_complete_year({'2022-2023': {1, 2, 3}, '2023-2024': {1, 2, 3}, '2024-2025': {1, 2}}) == '2023-2024'
        assert latest_complete_year({'2022-2023': {1, 2}, '2023-2024': {1, 2, 3}}) == '2023-2024'

    def test_a_year_missing_the_same_states_as_the_one_before_is_not_complete(self):
        assert latest_complete_year({'2023-2024': {1, 2, 3}, '2024-2025': {1, 2}, '2025-2026': {1, 2}}) == '2023-2024'

    def test_first_year_alone_is_complete(self):
        assert latest_complete_year({'2013-2014': {1}}) == '2013-2014'


def rec(crop, season, area, production):
    return {'crop': crop, 'season': season, 'area': area, 'production': production}


class TestDistrictRow:
    def row(self, *recs, land_ha=1000.0):
        return district_row(list(recs), land_ha)

    def test_seasons_add_up_and_the_yield_is_worked_out_from_the_sums(self):
        r = self.row(rec('Rice', 'Kharif', 100, 300), rec('Rice', 'Rabi', 50, 300), rec('Wheat', 'Rabi', 50, 100))
        assert r['rice_area_ha'] == 150 and r['rice_production_t'] == 600 and r['rice_yield_kg_ha'] == 4000
        assert r['kharif_area_ha'] == 100 and r['rabi_area_ha'] == 100 and r['summer_area_ha'] is None
        assert r['crop_area_ha'] == 200 and r['crops_reported'] == 2 and r['crop_area_pct_of_land'] == 20
        assert r['main_crops'] == 'Rice 75%, Wheat 25%'

    def test_a_crop_without_a_row_is_null_not_zero(self):
        r = self.row(rec('Rice', 'Kharif', 100, 300))
        assert r['wheat_area_ha'] is None and r['wheat_production_t'] is None and r['wheat_yield_kg_ha'] is None

    def test_missing_production_never_reads_as_zero_and_is_named(self):
        r = self.row(rec('Rice', 'Kharif', 90, 270), rec('Rice', 'Summer', 10, None), rec('Linseed', 'Rabi', 5, None),
                     rec('Tur', 'Kharif', 1000, 500), rec('Tur', 'Rabi', 1, None))
        assert r['rice_production_t'] == 270 and r['rice_yield_kg_ha'] == 3000      # the yield of the land it covers
        assert r['production_missing'] == 'Rice (10% of its area), Linseed (all)'

    def test_production_without_area_gives_no_yield(self):
        r = self.row(rec('Tobacco', 'Kharif', None, 450.8))
        assert r['tobacco_area_ha'] is None and r['tobacco_yield_kg_ha'] is None and r['tobacco_production_t'] == 450.8

    def test_zero_area_gives_no_yield(self):
        assert self.row(rec('Tur', 'Kharif', 0, 0))['tur_yield_kg_ha'] is None

    def test_a_crop_outside_the_columns_still_counts_in_the_total_and_the_main_crops(self):
        r = self.row(rec('Nigerseed', 'Kharif', 60, 6), rec('Rice', 'Kharif', 40, 80))
        assert r['crop_area_ha'] == 100 and r['main_crops'] == 'Nigerseed 60%, Rice 40%'

    def test_main_crops_leave_out_those_under_one_percent(self):
        r = self.row(rec('Rice', 'Kharif', 995, 1), rec('Tur', 'Kharif', 5, 1))
        assert r['main_crops'] == 'Rice 100%'

    def test_every_column_is_known(self):
        r = self.row(rec('Rice', 'Kharif', 100, 300))
        assert set(r) <= set(apy.types()) and set(apy.types()) - set(r) == {
            'dist_lgd', 'district', 'state_lgd', 'state', 'data_year', 'reported', 'not_reported_because'}


class TestNotReported:
    def test_new_district(self):
        assert not_reported_note([], '2023-2024') == 'No figures for this district in any year'
        assert not_reported_note(['2024-2025'], '2023-2024') == 'No figures for 2023-24. The first are for 2024-25'
        assert not_reported_note(['2013-2014', '2022-2023'], '2023-2024') == (
            'No figures for 2023-24. The last are for 2022-23')
        assert not_reported_note(['2022-2023', '2023-2024'], '2023-2024') is None

    def test_a_district_missing_only_that_year(self):
        assert not_reported_note(['2022-2023', '2024-2025'], '2023-2024') == 'No figures for 2023-24'


class TestTrueUnits:
    @pytest.mark.parametrize('crop,unit', [
        ('Cotton(Lint)', 'bales of 170 kg'), ('Jute', 'bales of 180 kg'), ('Mesta', 'bales of 180 kg'),
        ('Jute & Mesta', 'bales of 180 kg'), ('Coconut', 'nuts'), ('Rice', 'tonnes'), ('Sannhamp', 'tonnes')])
    def test_unit(self, crop, unit):
        assert true_unit(crop) == unit

    def test_sql_says_the_same(self):
        import duckdb
        for crop in ('Cotton(Lint)', 'Jute', 'Coconut', 'Rice', 'Jute & Mesta'):
            assert duckdb.execute(f'SELECT {apy.TRUE_UNIT_SQL} FROM (SELECT ? AS crop_name)', [crop]).fetchone()[0] \
                == true_unit(crop)

    def test_a_ratio_away_from_the_bale_weight_stops_the_bake(self):
        apy.check_ratios({'Cotton(Lint)': 0.17, 'Jute': 0.18, 'Mesta': 0.18, 'Rice': 1.0})
        with pytest.raises(ValueError, match='Cotton'):
            apy.check_ratios({'Cotton(Lint)': 1.0, 'Jute': 0.18, 'Mesta': 0.18, 'Rice': 1.0})


SUMM = {'rows': 786, 'pulled_at': '2026-12-23T04:00:00+00:00', 'data_year': '2023-2024', 'districts_reported': 737,
        'not_reported': 49, 'states_missing_after': ['Manipur', 'Meghalaya'],
        'table_rows': {'by_year': 156189, 'more_crops': 455359}, 'years': ['2013-2014', '2024-2025'],
        'more_years': ['1997-1998', '2022-2023'], 'undrawn': [],
        'odd_years': [{'crop': 'Cotton', 'state': 'Haryana', 'year': '2020-2021', 'area': 719860.0, 'production': 310.0,
                       'usual_yield': 464.0}],
        'misfits': [{'crop': 'Rice', 'state': 'Jammu And Kashmir', 'year': y, 'area': 275746.0, 'production': 5488.0,
                     'usual_yield': 1995.0} for y in ('1997-1998', '1998-1999')],
        'odd_areas': [{'crop': 'Tobacco', 'state': 'Tamil Nadu', 'year': '1997-1998', 'area': 3655990.0,
                       'usual_area': 5041.0}],
        'names': {**{f: f'x.abcd1234.{f}' for f in pipeline.ALL_FORMATS},
                  **{f'{t}_{e}': f'{t}.1.{e}' for t in ('by_year', 'more_crops') for e in ('csv', 'parquet')}},
        'sizes': {**{f: 1000 for f in pipeline.ALL_FORMATS},
                  **{f'{t}_{e}': 7 for t in ('by_year', 'more_crops') for e in ('csv', 'parquet')}}}


class TestLayer:
    def test_columns(self):
        cols = list(apy.types())
        assert len(CROPS) == 22 and {'rice_area_ha', 'jute_production_t', 'tur_yield_kg_ha'} <= set(cols)
        assert set(apy.TILE_FIELDS) <= set(cols) and len(apy.TILE_FIELDS) <= 13
        assert apy.CHOROPLETH['column'] in cols

    def test_short_names(self):
        names = apy.shp_names()
        assert list(names) == list(apy.types())
        assert all(len(v) <= 10 for v in names.values()) and len({v.lower() for v in names.values()}) == len(names)

    def test_notes(self):
        n = apy.notes(SUMM)
        for must in ('2023-24', '49', 'not zero', 'bales of 170 kg', 'bales of 180 kg', 'nuts', 'Total', 'twice',
                     'Manipur and Meghalaya', '1997-98', 'ODC Attribution License', 'does not say', 'provisional',
                     'Contains information from', '2016-17 to 2022-23', 'India Data Portal'):
            assert must in n, must

    def test_notes_name_the_figures_that_cannot_be_right(self):
        n = apy.notes(SUMM)
        assert 'Haryana 2020-21 (310 tonnes from 7,19,860 hectares)' in n
        assert 'tobacco in Tamil Nadu 1997-98 (36,55,990)' in n and 'yield column' in n
        assert 'rice in Jammu and Kashmir (1997-98 and 1998-99)' in n
        clean = apy.notes({**SUMM, 'odd_years': [], 'misfits': [], 'odd_areas': []})
        assert 'cannot be right' not in clean

    def test_copy_has_no_dashes_or_catalog(self):
        for text in (apy.notes(SUMM), apy.SPEC.description, apy.SPEC.label,
                     *(x for t in apy.TABLES for x in (t.title, t.description))):
            assert not re.search('[\u2013\u2014]', text) and not re.search(r'\bcatalog', text, re.I)

    def test_entry(self):
        e = apy.catalog_entry(SUMM, {}, 'https://data.example')
        json.dumps(e)
        assert e['id'] == 'crop_apy_districts' and e['licence'] == 'ODC-BY-1.0' and e['provenance'] == 'curated'
        assert [t['id'] for t in e['tables']] == ['by_year', 'more_crops']
        assert e['source_check']['method'] == 'ckan' and e['fetched_at'] and e['tags']
        assert 'India Data Portal' in e['attribution']['publisher']['name']


def test_licence_is_in_the_shared_list():
    text = (apy.ROOT / 'shared' / 'licences.mjs').read_text()
    assert "'ODC-BY-1.0': 'https://opendatacommons.org/licenses/by/1-0/'" in text


def test_resources_are_picked_by_id_and_a_missing_one_stops():
    pkg = {'resources': [{'id': i, 'url': f'https://x/{i}.csv', 'size': 5, 'last_modified': '2026-10-12T06:46:22'}
                         for i in apy.RESOURCES.values()]}
    assert set(apy.pick_resources(pkg)) == {'upag', 'des'}
    with pytest.raises(SystemExit, match='no resource'):
        apy.pick_resources({'resources': pkg['resources'][:1]})


def test_a_changed_header_stops_the_bake(tmp_path):
    f = tmp_path / 'x.csv'
    f.write_text('"id","year","area"\n1,"2013-2014",2\n')
    with pytest.raises(ValueError, match='columns'):
        apy.check_header(f, 'upag')


class TestDistrictCodes:
    @pytest.fixture
    def con(self):
        import duckdb
        con = duckdb.connect()
        for t in ('upag', 'des'):
            con.execute(f"CREATE TABLE {t} AS SELECT 598 AS district_code, 'Karaikal' AS district_name")
        return con

    def test_known_codes_and_the_two_places_without_a_district_pass(self, con):
        con.execute("INSERT INTO upag VALUES (NULL, 'Yanam'), (NULL, 'Mahe')")
        apy.check_codes(con, {598})

    @pytest.mark.parametrize('row', ["(NULL, 'Nowhere')", "(9999, 'New')"])
    def test_anything_else_stops_the_bake(self, con, row):
        con.execute(f'INSERT INTO upag VALUES {row}')
        with pytest.raises(ValueError, match='not in lgd_districts'):
            apy.check_codes(con, {598})


class TestOddFigures:
    """Figures the source has wrong: kept as published, and named in the notes."""

    @pytest.fixture
    def con(self):
        import duckdb
        con = duckdb.connect()
        for t in ('upag', 'des'):
            con.execute(f'CREATE TABLE {t} (year VARCHAR, state_name VARCHAR, district_code INTEGER, '
                        'crop_name VARCHAR, season VARCHAR, area DOUBLE, production DOUBLE)')
        return con

    def test_a_state_year_far_below_its_usual_yield(self, con):
        for y, p in ((2018, 45000), (2019, 46000), (2020, 45), (2021, 44000)):
            year = f'{y}-{y + 1}'
            con.execute("INSERT INTO upag VALUES (?, 'Haryana', 1, 'Cotton', 'Kharif', 100000, ?)", [year, p])
            con.execute("INSERT INTO upag VALUES (?, 'Haryana', 1, 'Ragi', 'Kharif', 10, ?)", [year, p])
        odd = apy.odd_years(con)
        assert [(o['crop'], o['state'], o['year'], o['production']) for o in odd] == [
            ('Cotton', 'Haryana', '2020-2021', 45.0)]

    def test_the_older_file_is_checked_too_without_its_total_rows(self, con):
        for y, p in ((1997, 5488), (1998, 540000), (1999, 550000), (2000, 560000)):
            for season in ('Kharif', 'Total'):
                con.execute("INSERT INTO des VALUES (?, 'Jammu And Kashmir', 1, 'Rice', ?, 275746, ?)",
                            [f'{y}-{y + 1}', season, p])
        assert [(o['year'], o['area']) for o in apy.odd_years(con, 'des')] == [('1997-1998', 275746.0)]
        assert not apy.odd_years(con)

    @pytest.mark.parametrize('yield_', [500.0, 85.0])
    def test_yield_no_longer_in_bales_stops_the_bake(self, con, yield_):
        con.execute('ALTER TABLE des ADD COLUMN yield DOUBLE')
        for crop in (*apy.BALES, 'Coconut'):
            con.execute("INSERT INTO des VALUES ('2020-2021', 'Haryana', 1, ?, 'Kharif', 100, 50000, ?)", [crop, yield_])
        if yield_ == 500.0:
            apy.check_yields(con)
        else:
            with pytest.raises(ValueError, match='yield'):
                apy.check_yields(con)

    def test_an_area_many_times_the_states_usual_one(self, con):
        for y, tobacco in ((1997, 3655990), (1998, 5000), (1999, 5041), (2000, 5100)):
            for crop, season, area in (('Tobacco', 'Whole Year', tobacco), ('Rice', 'Kharif', 2_000_000),
                                       ('Rice', 'Total', 2_000_000), ('Ragi', 'Kharif', 900_000 if y == 1997 else 10)):
                con.execute("INSERT INTO des VALUES (?, 'Tamil Nadu', 1, ?, ?, ?, 1)", [f'{y}-{y + 1}', crop, season, area])
        assert [(o['crop'], o['year'], o['area']) for o in apy.odd_areas(con)] == [('Tobacco', '1997-1998', 3655990.0)]


def test_a_second_change_on_one_day_is_a_new_file():
    a, b = (apy.raw_name('upag', f'2026-10-12T{h}:00:00.1') for h in ('09', '17'))
    assert a != b and a.startswith('upag.2026-10-12')
    assert apy.raw_name('upag', None) == 'upag.undated.csv'


def test_indian_commas():
    assert [apy.indian(n) for n in (310, 12560, 719860.4, 36493998)] == ['310', '12,560', '7,19,860', '3,64,93,998']
