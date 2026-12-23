"""Tests for bake_gaez_suitability.py: decoding, the cropland mask, the crop lists, columns, notes and entries.

Run: python3 -m pytest scripts/test_bake_gaez_suitability.py -q -p no:cacheprovider -p no:recording
"""
import json
import re

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('shapely')
from shapely.geometry import box  # noqa: E402

import bake_gaez_suitability as gz  # noqa: E402
import gaez_source as gs  # noqa: E402
from bake_gaez_suitability import BLOCKS, CROPS, DISTRICTS, place_summary  # noqa: E402
from grid_zones import Grid, zone_weights  # noqa: E402

G = Grid(70, 30, 1, 2, 2)
WHOLE = [box(70, 28, 72, 30)]


def constant(v):
    return np.full((2, 2), v)


class TestCrops:
    def test_twenty_crops_and_gaez_gram_is_not_one(self):
        codes = [c.code for c in CROPS.values()]
        assert len(codes) == len(set(codes)) == 20
        assert CROPS['chickpea'].code == 'CHK' and 'GRM' not in codes     # GAEZ's "Gram" is not said to be chickpea

    def test_yield_units_that_are_not_dry_weight(self):
        assert CROPS['cotton'].yield_of == 'lint' and CROPS['sugarcane'].yield_of == 'sugar'
        assert CROPS['rice'].yield_of == 'dry weight'


class TestCropValues:
    def test_district_values_are_decoded_from_faos_scale(self):
        z = zone_weights(WHOLE, G)
        r = {gs.INDEX_5: constant(5000), gs.SUITABLE_5: constant(2500), gs.YIELD_5: constant(3000.0)}
        got = gz.crop_values(DISTRICTS, z, r)
        assert got['index'][0] == pytest.approx(50) and got['suitable_pct'][0] == pytest.approx(25)
        assert got['yield_kg_ha'][0] == pytest.approx(3000)

    def test_yield_counts_each_cell_by_its_suitable_land(self):
        z = zone_weights(WHOLE, G)
        r = {gs.INDEX_5: constant(5000), gs.SUITABLE_5: np.array([[9000, 1000], [0, 0]]),
             gs.YIELD_5: np.array([[4000.0, 2000.0], [9999.0, 0.0]])}
        assert gz.crop_values(DISTRICTS, z, r)['yield_kg_ha'][0] == pytest.approx(3800)

    def test_no_yield_where_under_one_percent_is_suitable(self):
        z = zone_weights(WHOLE, G)
        r = {gs.INDEX_5: constant(10), gs.SUITABLE_5: constant(50), gs.YIELD_5: constant(3000.0)}
        assert np.isnan(gz.crop_values(DISTRICTS, z, r)['yield_kg_ha'][0])

    def test_sea_cells_do_not_count(self):
        z = zone_weights(WHOLE, G)
        half = np.array([[8000, -9], [8000, -9]])
        r = {gs.INDEX_5: half, gs.SUITABLE_5: half, gs.YIELD_5: half.astype(float)}
        assert gz.crop_values(DISTRICTS, z, r)['suitable_pct'][0] == pytest.approx(80)

    def test_block_share_is_the_land_in_cells_above_index_40(self):
        z = zone_weights(WHOLE, G)
        r = {gs.INDEX_30: np.array([[4001, 4000], [4001, 4000]])}
        got = gz.crop_values(BLOCKS, z, r)
        assert got['suitable_pct'][0] == pytest.approx(50) and 'yield_kg_ha' not in got

    def test_irrigated_block_share_is_of_the_rated_land_only(self):
        z = zone_weights(WHOLE, G)
        rated = np.array([[True, False], [True, False]])
        r = {gs.INDEX_30: np.array([[8000, 0], [8000, 0]])}           # the wheat file is not masked by FAO
        assert gz.crop_values(BLOCKS, z, r, rated)['suitable_pct'][0] == pytest.approx(100)

    def test_place_with_hardly_any_rated_land_reads_null(self):
        z = zone_weights([box(70, 28, 72, 30)], G)
        assert np.isnan(gz.crop_values(BLOCKS, z, {gs.INDEX_30: constant(8000)},
                                       np.zeros((2, 2), dtype=bool))['suitable_pct'][0])


class TestCroplandMask:
    MASKED = np.array([[-1, 500], [-9, 0]])

    def test_the_mask_comes_from_the_files_that_carry_it(self):
        rated, unmasked = gz.rated_for_irrigation({'rice': self.MASKED, 'wheat': np.array([[300, 500], [-9, 0]])})
        assert rated.tolist() == [[False, True], [True, True]]         # sea is left out later, with the land mask
        assert unmasked == ['wheat']

    def test_files_that_disagree_stop_the_run(self):
        with pytest.raises(ValueError, match='different cropland'):
            gz.rated_for_irrigation({'rice': self.MASKED, 'maize': np.array([[500, -1], [-9, 0]])})

    def test_no_masked_file_at_all_stops_the_run(self):
        with pytest.raises(ValueError, match='no irrigated file'):
            gz.rated_for_irrigation({'rice': constant(5)})


class TestPlaceSummary:
    def test_best_crops_by_index_with_their_share(self):
        got = place_summary({'rice': (80, 90.4), 'wheat': (85, 60), 'maize': (50, 49.9), 'tea': (3, 4.9),
                             'coffee': (0, 0)})
        assert got == {'suited': 2, 'best': 'Wheat 60%, Rice 90%, Maize 50%', 'not_suited': 'Tea, Coffee'}

    def test_at_most_five(self):
        got = place_summary({c: (90 - i, 95) for i, c in enumerate(CROPS)})
        assert got['best'].count(',') == 4 and got['suited'] == 20 and got['not_suited'] is None

    def test_nothing_grows(self):
        got = place_summary({c: (0, 0) for c in CROPS})
        assert got == {'suited': 0, 'best': None, 'not_suited': 'All 20 crops'}

    def test_not_rated_is_null_not_unsuited(self):
        assert place_summary({c: (None, None) for c in CROPS}) == {'suited': None, 'best': None, 'not_suited': None}

    def test_marginal_crops_are_in_neither_list(self):
        assert place_summary({'rice': (9, 8)}) == {'suited': 0, 'best': None, 'not_suited': None}


SUMM = {'rows': 7146, 'pulled_at': '2026-12-23T04:00:00+00:00', 'few_cells': 27, 'no_data': 2,
        'unmasked': ['wheat'], 'table_rows': {'crops': 285840},
        'files_updated': ['2025-02-17', '2025-12-12'],
        'names': {**{f: f'x.abcd1234.{f}' for f in ('parquet', 'pmtiles', 'geojson', 'kml', 'shapefile')},
                  'crops_csv': 'c.1.csv', 'crops_parquet': 'c.2.parquet'},
        'sizes': {**{f: 1000 for f in ('parquet', 'pmtiles', 'geojson', 'kml', 'shapefile')},
                  'crops_csv': 5, 'crops_parquet': 6}}


@pytest.mark.parametrize('level', [DISTRICTS, BLOCKS], ids=['districts', 'blocks'])
class TestLayer:
    def test_columns(self, level):
        cols = level.columns()
        assert len(cols) == len(set(cols))
        assert set(level.tile_fields) <= set(cols) and len(level.tile_fields) <= 13
        assert ('rice_rainfed_yield_kg_ha' in cols) == (level is DISTRICTS)
        assert not any('yield' in c for c in BLOCKS.columns())
        assert level.choropleth['column'] in cols and level.choropleth['breaks'] == sorted(level.choropleth['breaks'])

    def test_short_names_fit_and_are_unique(self, level):
        names = level.shp_names()
        assert list(names) == level.columns()
        assert all(len(v) <= 10 for v in names.values()) and len({v.lower() for v in names.values()}) == len(names)

    def test_notes_say_what_a_reader_must_know(self, level):
        n = gz.notes(level, SUMM)
        for must in ('2001 to 2020', 'model', 'not a forecast', 'field or village', 'not been checked', 'HWSD',
                     'high inputs', 'Rapeseed', 'moong', 'jute', 'water is there', '65 of the 90', 'chana',
                     'forest', '40%', 'CC BY 4.0'):
            assert must in n, must
        if level is BLOCKS:
            assert 'yield' in n and '9 km' in n and 'cropland' in n
        else:
            assert 'lint' in n and 'sugar' in n and 'dry weight' in n

    def test_files_changed_on_one_day_say_so(self, level):
        same = {**SUMM, 'files_updated': ['2025-10-03T09:34:12Z', '2025-10-03T10:20:59Z']}
        assert gz.notes(level, same).endswith('files on 3 October 2025.')
        assert gz.notes(level, SUMM).endswith('files between 17 February 2025 and 12 December 2025.')

    def test_copy_has_no_dashes_or_catalog(self, level):
        for text in (gz.notes(level, SUMM), level.spec.description, level.spec.label, level.table.description,
                     level.table.title):
            assert not re.search('[\u2013\u2014]', text) and not re.search(r'\bcatalog', text, re.I)

    def test_entry(self, level):
        e = gz.catalog_entry(level, SUMM, {}, 'https://data.example')
        json.dumps(e)
        assert e['id'] == level.spec.id and e['licence'] == 'CC-BY-4.0' and e['provenance'] == 'modelled'
        assert e['fetched_at'] == SUMM['pulled_at'] and e['category'] == 'agriculture' and e['tags']
        assert e['tables'][0]['id'] == 'crops' and e['tables'][0]['rows'] == 285840
        assert e['source_check']['method'] == 'http' and e['source_check']['url'].endswith('.RCW.HRLM.tif')
        assert e['parquet']['url'].startswith(f'https://data.example/{level.spec.r2_prefix}/')
        assert e['refresh']['class'] == 'slow'
