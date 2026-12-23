"""Tests for the pure parts of bake_one_landcover.py: the class table, rows from
the Earth Engine sums, hectare and share arithmetic, the export batches, the
budget guard, the pinned asset, the notes and the catalog entry.

Run: python3 -m pytest scripts/test_bake_one_landcover.py -q -p no:cacheprovider -p no:recording
"""
import json
import re

import pytest

import bake_one_landcover as one
import choropleth_breaks
from bake_one_landcover import (
    AGRI_CODES,
    CLASSES,
    ONE_CODES,
    OUTPUT_COLUMNS,
    SHP_NAMES,
    TILE_FIELDS,
    derive_row,
)

HA = 10_000  # m² per hectare


def sums(**ha):
    """An EE result {band: m²} from hectares keyed like c6=12.5."""
    return {k: v * HA for k, v in ha.items()}


class TestClassTable:
    def test_twelve_classes_in_source_order(self):
        assert list(CLASSES) == list(range(1, 13))
        assert CLASSES[1] == 'agri_high_biomass' and CLASSES[12] == 'water_wetland'

    def test_one_classes_are_the_seven_open_natural_ecosystems(self):
        assert sorted(CLASSES[c] for c in ONE_CODES) == [
            'bare', 'dune', 'ravine', 'saline', 'savanna_open', 'savanna_shrub', 'savanna_woodland']

    def test_agriculture_is_high_and_low_biomass(self):
        assert [CLASSES[c] for c in AGRI_CODES] == ['agri_high_biomass', 'agri_low_biomass']

    def test_source_labels_map_to_columns(self):
        # the README's l2LabelNum labels, in order
        src = ['agri_hiBiomass', 'agri_loBiomass', 'bare', 'built', 'dune', 'forest', 'ravine', 'saline',
               'savanna_open', 'savanna_shrub', 'savanna_woodland', 'water_wetland']
        assert [one.SOURCE_LABELS[c] for c in CLASSES] == src


class TestDeriveRow:
    def test_class_hectares_rounded_to_2dp(self):
        r = derive_row(sums(c6=1.23456, c9=10), block_area_ha=20)
        assert r['forest_ha'] == 1.23
        assert r['savanna_open_ha'] == 10.0

    def test_mapped_is_the_sum_of_all_twelve_classes(self):
        r = derive_row(sums(c1=1, c2=2, c4=3, c6=4, c12=5), block_area_ha=100)
        assert r['mapped_ha'] == 15.0
        assert r['mapped_pct'] == 15.0

    def test_one_ha_sums_the_seven_one_classes(self):
        r = derive_row(sums(c3=1, c5=2, c7=3, c8=4, c9=5, c10=6, c11=7, c6=72), block_area_ha=100)
        assert r['one_ha'] == 28.0
        assert r['one_pct'] == 28.0

    def test_agri_ha_is_high_plus_low_biomass(self):
        r = derive_row(sums(c1=10, c2=30, c9=60), block_area_ha=100)
        assert r['agri_ha'] == 40.0
        assert r['agri_pct'] == 40.0

    def test_shares_are_of_mapped_area_not_the_block(self):
        r = derive_row(sums(c9=25, c2=75), block_area_ha=400)
        assert r['savanna_open_pct'] == 25.0
        assert r['agri_low_biomass_pct'] == 75.0
        assert r['mapped_pct'] == 25.0           # the map covers a quarter of the block

    def test_confidence_mean_probability_and_low_confidence_hectares(self):
        # prob_area: sum of pixel area x probL2Label / 10000; low_conf: area with probL2Label < 5000
        r = derive_row({**sums(c9=10, c2=10), 'prob_area': 12 * HA, 'low_conf': 4 * HA}, block_area_ha=20)
        assert r['mean_prob_pct'] == 60.0
        assert r['low_conf_ha'] == 4.0

    def test_unmapped_block_has_null_shares_not_divide_by_zero(self):
        r = derive_row({'prob_area': 0, 'low_conf': 0}, block_area_ha=1234.5)
        assert r['mapped_ha'] == 0.0
        assert r['mapped_pct'] == 0.0
        assert r['one_pct'] is None and r['forest_pct'] is None
        assert r['mean_prob_pct'] is None

    def test_mapped_pct_capped_at_100(self):
        # zonation runs on boundaries simplified by ~11 m, so a fully mapped block can overshoot slightly
        assert derive_row(sums(c6=100.3), block_area_ha=100)['mapped_pct'] == 100.0

    def test_zero_block_area_gives_null_mapped_pct(self):
        assert derive_row(sums(c6=1), block_area_ha=0)['mapped_pct'] is None

    def test_level_one_area_is_a_check_not_a_column(self):
        r = derive_row({**sums(c9=1), 'l1_one': HA}, block_area_ha=1)
        assert 'l1_one' not in r and 'l1_one_ha' not in r

    def test_unknown_band_fails_loudly(self):
        with pytest.raises(ValueError, match='c13'):
            derive_row(sums(c13=1), block_area_ha=1)

    def test_row_columns_follow_output_order(self):
        r = derive_row(sums(c6=1), block_area_ha=1)
        assert list(r) == [c for c in OUTPUT_COLUMNS if c in r]
        assert set(OUTPUT_COLUMNS) - set(r) == set(one.KEY_COLUMNS)


class TestKeep:
    def test_blocks_outside_the_map_are_left_out_partly_covered_kept(self):
        assert not one.is_mapped(derive_row({}, block_area_ha=10))
        assert one.is_mapped(derive_row(sums(c9=0.1), block_area_ha=10))

    def test_sliver_blocks_under_one_percent_mapped_are_left_out(self):
        assert not one.is_mapped(derive_row(sums(c9=0.99), block_area_ha=100))   # 0.99% mapped
        assert one.is_mapped(derive_row(sums(c9=1), block_area_ha=100))          # exactly 1% stays

    def test_block_without_an_area_is_left_out(self):
        assert not one.is_mapped(derive_row(sums(c9=1), block_area_ha=0))        # mapped_pct None


class TestStates:
    def test_states_split_into_mapped_and_edge_by_the_share_mapped(self):
        main, edge = one.split_states({'RAJASTHAN': 100.0, 'GUJARAT': 93.7, 'WEST BENGAL': 0.1, 'PUDUCHERRY': 20,
                                       'JAMMU & KASHMIR': 0.004, 'SIKKIM': 0})
        assert main == ['GUJARAT', 'RAJASTHAN']
        assert edge == ['JAMMU & KASHMIR', 'PUDUCHERRY', 'WEST BENGAL']

    def test_notes_name_edge_states_apart(self):
        n = one.notes(['GUJARAT'], ['WEST BENGAL'])
        assert 'West Bengal' in n and 'edge' in n
        assert 'edge' not in one.notes(['GUJARAT'], [])

    def test_edge_states_are_only_those_with_blocks_left(self):
        # a state whose every block is a sliver is not named in the notes
        main, edge = one.split_states({'GUJARAT': 93.7, 'WEST BENGAL': 0.1, 'UTTARAKHAND': 0.01},
                                      present={'GUJARAT', 'WEST BENGAL'})
        assert main == ['GUJARAT'] and edge == ['WEST BENGAL']

    def test_notes_say_slivers_are_left_out(self):
        assert 'under 1% of their area mapped are left out' in one.notes(['GUJARAT'])


class TestParseResults:
    def test_csv_from_earth_engine_to_sums_by_objectid(self):
        text = 'system:index,c1,c2,low_conf,oid,prob_area,.geo\n0_0,1.5,0,0.25,17,1.0,"{""type"":""Point""}"\n'
        got = one.parse_results(text)
        assert got == {17: {'c1': 1.5, 'c2': 0.0, 'low_conf': 0.25, 'prob_area': 1.0}}

    def test_empty_cells_read_as_zero(self):
        got = one.parse_results('oid,c1,c2\n5,,3\n')
        assert got == {5: {'c1': 0.0, 'c2': 3.0}}

    def test_duplicate_objectid_fails(self):
        with pytest.raises(ValueError, match='twice'):
            one.parse_results('oid,c1\n5,1\n5,2\n')


class TestBatches:
    def test_batches_stay_under_the_byte_cap_in_order(self):
        feats = [(i, 'x' * 300) for i in range(10)]
        got = one.batches(feats, max_bytes=1000)
        assert [len(b) for b in got] == [3, 3, 3, 1]
        assert [i for b in got for i, _ in b] == list(range(10))

    def test_oversized_feature_goes_alone(self):
        got = one.batches([(1, 'x' * 10), (2, 'x' * 2000), (3, 'x' * 10)], max_bytes=1000)
        assert [[i for i, _ in b] for b in got] == [[1], [2], [3]]

    def test_feature_over_the_request_limit_fails(self):
        with pytest.raises(ValueError, match='too big'):
            one.batches([(1, 'x' * (one.HARD_MAX_BYTES + 1))], max_bytes=1000)

    def test_task_names_are_stable_and_asset_safe(self):
        assert one.task_name('ANDHRA PRADESH', 3) == 'one_blocks_andhra_pradesh_03'
        assert one.task_name('DADRA,NAGAR HAVELI,DAMAN & DIU', 0) == 'one_blocks_dadra_nagar_haveli_daman_diu_00'


class TestBudget:
    OPS = [
        {'name': 'a', 'metadata': {'description': 'one_blocks_x_00', 'state': 'SUCCEEDED',
                                   'batchEecuUsageSeconds': 3600 * 2}},
        {'name': 'b', 'metadata': {'description': 'one_blocks_x_01', 'state': 'RUNNING',
                                   'batchEecuUsageSeconds': 1800}},
        {'name': 'c', 'metadata': {'description': 'one_blocks_y_00', 'state': 'PENDING', 'batchEecuUsageSeconds': None}},
        {'name': 'd', 'metadata': {'description': 'other_job', 'state': 'RUNNING', 'batchEecuUsageSeconds': 9e6}},
    ]

    def test_eecu_hours_count_only_this_layers_tasks(self):
        assert one.eecu_hours(self.OPS) == 2.5

    def test_queued_running_and_done_tasks_are_not_launched_again(self):
        ops = [*self.OPS, {'name': 'e', 'metadata': {'description': 'one_blocks_z_00', 'state': 'FAILED'}}]
        assert one.live_names(ops) == {'one_blocks_x_00', 'one_blocks_x_01', 'one_blocks_y_00'}

    def test_nothing_cancelled_under_the_cap(self):
        assert one.to_cancel(self.OPS, cap_h=350) == []

    def test_over_the_cap_cancels_queued_and_running_tasks_of_this_layer(self):
        assert one.to_cancel(self.OPS, cap_h=2) == ['b', 'c']

    def test_projection_scales_by_covered_area_with_a_safety_factor(self):
        # a small pilot underestimates (memory note): the projection carries a factor
        assert one.project_eecu_h(trial_h=2, trial_km2=100, total_km2=1000, factor=2) == 40


class TestPinnedAsset:
    def test_pinned_asset_passes(self):
        one.check_asset({'updateTime': one.ASSET_UPDATE_TIME, 'sizeBytes': str(one.ASSET_SIZE)})

    def test_changed_asset_stops_the_run(self):
        with pytest.raises(ValueError, match='changed'):
            one.check_asset({'updateTime': '2027-01-01T00:00:00Z', 'sizeBytes': str(one.ASSET_SIZE)})


class TestBlockArea:
    def test_area_sql_reads_lon_lat_on_a_pipeline_connection(self):
        # make_con sets geometry_always_xy: no ST_FlipCoordinates (that gave Goa 0.11 Mha instead of 0.37)
        from pipeline import make_con
        con = make_con()
        ha = con.execute(f"SELECT {one.AREA_HA_SQL.format(g='ST_GeomFromText(?)')}",
                         ['POLYGON((77 12, 78 12, 78 13, 77 13, 77 12))']).fetchone()[0]
        assert ha == pytest.approx(1_208_000, rel=0.01)   # one degree square at 12-13 N is ~12,080 km²


class TestCopy:
    STATES = ['GUJARAT', 'RAJASTHAN']

    def test_notes_say_what_the_owner_asked(self):
        n = one.notes(self.STATES)
        for must in ('2019-2021', '30 March 2024', '18', 'semi-arid', '1,000 m', '1,200 mm', 'wasteland',
                     'grazing', 'habitat', 'Modelled data, not official statistics', 'coffee', 'areca',
                     'rubber', 'open and shrub savanna', 'woodland savanna and forest', 'mapped_pct',
                     'Gujarat', 'Rajasthan', 'MIT', 'hectares'):
            assert must in n, must

    def test_no_em_dashes_or_catalog_in_user_copy(self):
        for text in (one.notes(self.STATES), one.description(), one.SPEC.label):
            assert '\u2014' not in text and '\u2013' not in text
            assert not re.search(r'\bcatalog', text, re.I)

    def test_state_names_read_in_title_case(self):
        assert one.state_list(['TAMIL NADU', 'ANDHRA PRADESH', 'DELHI']) == 'Andhra Pradesh, Delhi and Tamil Nadu'

    def test_state_names_with_commas_read_as_their_official_names(self):
        assert one.state_list(['DADRA,NAGAR HAVELI,DAMAN & DIU', 'JAMMU & KASHMIR']) == (
            'Dadra and Nagar Haveli and Daman and Diu and Jammu & Kashmir')


class TestCatalogEntry:
    SUMM = {'rows': 4200, 'states': ['GUJARAT'], 'edge_states': ['WEST BENGAL'], 'pulled_at': '2026-12-22T10:00:00+00:00',
            'names': {f: f'{one.BASENAME}.abcd1234.{e}' for f, e in one.EXT.items()},
            'sizes': {f: 1000 for f in one.EXT}}

    def entry(self):
        return one.catalog_entry(self.SUMM, {}, 'https://data.example')

    def test_shape(self):
        e = self.entry()
        assert e['id'] == 'one_landcover_blocks'
        assert e['licence'] == 'MIT'
        assert e['provenance'] == 'modelled'
        assert e['category'] == one.CATEGORY == 'agriculture'
        assert e['rows'] == 4200
        assert e['fetched_at'] == '2026-12-22T10:00:00+00:00'
        assert e['attribution']['primary']['url'] == 'https://github.com/mapping-place/one7types'
        assert 'Koulgi' in e['attribution']['primary']['name']
        assert e['tags'] and 'open natural ecosystems' in e['tags']

    def test_files_live_under_the_category(self):
        assert one.R2_PREFIX == 'agriculture/one-landcover-blocks'

    def test_every_format_has_a_versioned_url(self):
        e = self.entry()
        for fmt in one.EXT:
            assert e[fmt]['url'].startswith(f'https://data.example/{one.R2_PREFIX}/')
            assert e[fmt]['bytes'] == 1000

    def test_source_check_pins_the_asset_and_refresh_is_set(self):
        e = self.entry()
        assert e['source_check']['method'] == 'manual'
        assert one.ASSET_UPDATE_TIME in e['source_check']['fingerprint']
        assert e['refresh']['class'] in ('slow', 'frozen')

    def test_its_colour_breaks_are_choropleth_breaks_pys(self):
        # equal fifths of the blocks, as the legend says; a hand-set list was not
        assert 'choropleth' not in self.entry()
        assert choropleth_breaks.CHOROPLETH_LAYERS[one.LAYER_ID]['column'] in OUTPUT_COLUMNS

    def test_entry_is_json(self):
        json.dumps(self.entry())


class TestFormats:
    def test_tile_fields_are_output_columns_and_few(self):
        assert set(TILE_FIELDS) <= set(OUTPUT_COLUMNS)
        assert {'block_name', 'district', 'state'} <= set(TILE_FIELDS)
        assert len(TILE_FIELDS) <= 13

    def test_every_output_column_has_a_short_name(self):
        assert set(SHP_NAMES) == set(OUTPUT_COLUMNS)

    def test_short_names_fit_and_are_unique(self):
        assert all(len(v) <= 10 for v in SHP_NAMES.values())
        low = [v.lower() for v in SHP_NAMES.values()]
        assert len(low) == len(set(low))
