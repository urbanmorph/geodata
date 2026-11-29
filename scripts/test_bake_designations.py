"""bake_designations: official lists that name places, drawn on LGD and ULB boundaries."""
import re

import pytest

import bake_designations as d

RAW = d.RAW


def test_names_compare_loosely():
    assert d.name_key('Bhadradri-Kothagudem') == d.name_key('Bhadradri Kothagudem')
    assert d.name_key('Gujarat (5)') == d.name_key('Gujarat')
    assert d.state_key('Andhra Pradesh (7)') == d.state_key('ANDHRA PRADESH')
    assert d.state_key('Delhi') == d.state_key('NCT of Delhi')
    assert d.ulb_key('Varanasi (M Corp.)') == d.name_key('Varanasi')
    assert d.ulb_key('BHATKAL') == 'bhatkal'


def test_datagov_rows_skip_totals_and_keep_the_list_columns():
    raw = [{'records': [{'_sl__no_': 1, 'state_ut': 'Assam', 'district': 'Baksa'},
                        {'_sl__no_': '', 'state_ut': 'Total', 'district': ''}]}]
    assert d.listed_rows('aspirational_districts', raw) == [{'state': 'Assam', 'district': 'Baksa'}]
    bbbp = [{'records': [{'sr__no_': 1, 'name_of_state_ut': 'Gujarat (5)', 'name_of_districts': 'Surat'}]},
            {'records': []}, {'records': [{'s_no_': 1, 'name_of_state_uts': 'Bihar (1)', 'name_of_districts': 'Patna'}]}]
    assert d.listed_rows('bbbp_districts', bbbp) == [
        {'state': 'Gujarat', 'district': 'Surat', 'phase': '1', 'year': '2015-16'},
        {'state': 'Bihar', 'district': 'Patna', 'phase': '3', 'year': '2018-19'}]
    hriday = [{'records': [{'sl__no_': '1', 'name_of_the_city__state_': 'Dwarka', 'state': 'Gujarat',
                            'funds_allocated__upto_31_03_2019_': 22.26}]}]
    assert d.listed_rows('hriday_cities', hriday) == [
        {'state': 'Gujarat', 'city': 'Dwarka', 'funds_allocated__upto_31_03_2019_': 22.26}]


def geo():
    return d.Geo(
        districts=[{'stname': 'Rajasthan', 'dtname': 'Alwar', 'dist_lgd': 87},
                   {'stname': 'Rajasthan', 'dtname': 'Kotputli-Behror', 'dist_lgd': 782},
                   {'stname': 'Telangana', 'dtname': 'Bhadradri Kothagudem', 'dist_lgd': 1},
                   {'stname': 'Bihar', 'dtname': 'Aurangabad', 'dist_lgd': 2},
                   {'stname': 'Maharashtra', 'dtname': 'Aurangabad', 'dist_lgd': 3}],
        subdistricts=[{'stname': 'Rajasthan', 'dtname': 'Alwar', 'sdtname': 'Behror', 'subdt_lgd': 11, 'dtcode11': '104'},
                      {'stname': 'Rajasthan', 'dtname': 'Alwar', 'sdtname': 'Alwar', 'subdt_lgd': 12, 'dtcode11': '104'}],
        ulbs=[{'stnm': 'Gujarat', 'distnm': 'X', 'ulbnm': 'DWARKA (M)', 'ulbcode': '1', 'objectid': 7}],
        blocks=[{'stname': 'Arunachal Pradesh', 'dtname': 'Anjaw', 'block_name': 'Chaglagam', 'block_lgd': 5}])


def test_a_district_is_drawn_by_its_name_in_its_state_only():
    g = geo()
    assert d.draw_place('lwe_districts', {'state': 'Telangana', 'district': 'Bhadradri-Kothagudem'}, g, {}) == \
        {'parts': [('lgd_districts', '1')], 'drawn_as': 'Bhadradri Kothagudem'}
    assert d.draw_place('x', {'state': 'Bihar', 'district': 'Aurangabad'}, g, {})['parts'] == [('lgd_districts', '2')]
    assert d.draw_place('x', {'state': 'Bihar', 'district': 'Nowhere'}, g, {}) == \
        {'why': 'name not matched to an LGD district in its state'}


def test_a_split_district_is_drawn_as_it_stood_from_the_survey_of_india_districts():
    g = geo()
    g.soi = [{'stname': 'TELANGĀNA', 'dtname': 'JAYASHANKAR BHUPALAPALLY', 'code': 'T|J'},
             {'stname': 'TELANGĀNA', 'dtname': 'MULUGU', 'code': 'T|M'}]
    rules = {'*': {'Telangana|Bhoopalapally': {'soi': ['JAYASHANKAR BHUPALAPALLY', 'MULUGU'], 'note': 'split 2019'}}}
    out = d.draw_place('aspirational_districts', {'state': 'Telangana', 'district': 'Bhoopalapally'}, g, rules)
    assert out['parts'] == [('soi_districts', 'T|J'), ('soi_districts', 'T|M')] and out['note'] == 'split 2019'
    # an older list prefers the Survey of India district; a current one today's LGD district
    g.soi.append({'stname': 'TELANGĀNA', 'dtname': 'BHADRADRI KOTHAGUDEM', 'code': 'T|B'})
    row = {'state': 'Telangana', 'district': 'Bhadradri Kothagudem'}
    assert d.draw_place('aspirational_districts', row, g, {})['parts'] == [('soi_districts', 'T|B')]
    assert d.draw_place('lwe_districts', row, g, {})['parts'] == [('lgd_districts', '1')]


def test_a_rule_that_names_a_missing_place_stops_the_bake():
    with pytest.raises(ValueError):
        d.resolve_rule({'districts': ['Atlantis']}, 'Rajasthan', geo())


def test_cities_match_their_urban_local_body():
    out = d.draw_place('hriday_cities', {'state': 'Gujarat', 'city': 'Dwarka'}, geo(), {})
    assert out == {'parts': [('sbm_ulbs', '7')], 'drawn_as': 'DWARKA (M)'}


def test_a_place_left_unmapped_keeps_its_row_and_says_why():
    rows, parts = d.place_rows('aspirational_districts', [{'state': 'Bihar', 'district': 'Nowhere'}], geo(), {})
    assert rows[0]['mapped'] is False and rows[0]['why_unmapped'] and parts[0] == []
    villages = [{'State': 'Arunachal Pradesh', 'District': 'Anjaw', 'Block': 'Chaglagam', 'Village': v,
                 'LGD_village_code': c, 'Households': '10', 'Houseconnection': '9'} for v, c in (('A', '1'), ('B', '2'))]
    villages[1]['Block'] = 'CHAGLAGAM'   # the report spells a block two ways
    blocks = d.vvp_blocks(villages)
    assert blocks == [{'state': 'Arunachal Pradesh', 'district': 'Anjaw', 'block': 'Chaglagam', 'villages': 2,
                       'village_names': 'A; B', 'lgd_village_codes': '1; 2', 'households': 20, 'house_connections': 18}]
    rows, parts = d.place_rows('vibrant_village_blocks', blocks, geo(), {})
    assert rows[0]['mapped'] is True and parts[0] == [('lgd_blocks', '5')]


def test_a_name_spelled_differently_matches_only_when_clearly_closest():
    g = geo()
    out = d.draw_place('x', {'state': 'Telangana', 'district': 'Bhadradri Kothagudam'}, g, {})
    assert out['parts'] == [('lgd_districts', '1')] and 'matched by spelling' in out['note']
    assert 'why' in d.draw_place('x', {'state': 'Rajasthan', 'district': 'Kotputli'}, g, {})
    g.ulbs.append({'stnm': 'Telangana', 'distnm': '', 'ulbnm': 'AMANGAL', 'ulbcode': '', 'objectid': 9})
    assert 'why' in d.draw_place('x', {'state': 'Telangana', 'city': 'Warangal'}, g, {})


@pytest.mark.parametrize('layer_id', ['lwe_districts', 'ncr_districts'])
def test_the_transcribed_lists_match_their_source(layer_id):
    rows = d.read_csv(d.LISTS / f'{layer_id}.csv')
    assert len(rows) == {'lwe_districts': 18, 'ncr_districts': 25}[layer_id]
    src = {'lwe_districts': RAW / 'lwe_pib_2025.txt', 'ncr_districts': RAW / 'ncr_constituent.html'}[layer_id]
    if not src.exists():
        pytest.skip('source not fetched')
    text = re.sub(r'\s+', ' ', src.read_text(errors='replace'))
    for r in rows:
        if r['district'] != 'Whole of NCT Delhi':
            assert r['district'] in text, r['district']


def test_every_layer_has_a_source_label_and_no_requested_layer_is_non_commercial():
    for layer_id in d.LAYERS:
        assert layer_id in d.SOURCES and layer_id in d.LABEL and layer_id in d.TAGS and layer_id in d.TILE_FIELDS
        assert 'NC' not in d.SOURCES[layer_id][2]
    for layer_id in d.LAYERS:
        assert '—' not in d.notes(layer_id, {'rows': 2, 'mapped': 1})


def test_a_block_is_found_when_its_district_is_spelled_differently():
    g = geo()
    g.blocks.append({'stname': 'Himachal Pradesh', 'dtname': 'Lahul And Spiti', 'block_name': 'SPITI', 'block_lgd': 8})
    out = d.draw_block({'state': 'Himachal Pradesh', 'district': 'Lahaul And Spiti', 'block': 'Spiti'}, g)
    assert out['parts'] == [('lgd_blocks', '8')]


def test_the_summary_ends_at_a_sentence():
    text = 'One sentence here. ' * 30
    assert d.short(text).endswith('here.') and len(d.short(text)) <= 300
    assert d.short('Short.') == 'Short.'


# Cities: points from Wikidata (CC0), found by name within their state; a city with several matching items
# takes the most populous and says so; rules can search another name or pin an item.

def test_the_smart_cities_table_drops_its_summary_rows():
    raw = [{'records': [
        {'sl__no_': '1', 'city_name': 'Port Blair', 'state_ut': 'Andaman and Nicobar Islands'},
        {'sl__no_': '13', 'city_name': 'Chandigarh', 'state_ut': 'Chandigarh'},
        {'sl__no_': 'Total', 'city_name': 'Total', 'state_ut': 'Total'},
        {'sl__no_': 'Non-Selected Smart Cities', 'city_name': 'Non-Selected Smart Cities',
         'state_ut': 'Non-Selected Smart Cities'},
        {'sl__no_': 'Sultanpur Lodhi', 'city_name': 'Sultanpur Lodhi', 'state_ut': 'Sultanpur Lodhi'}]}]
    rows = d.listed_rows('smart_cities', raw)
    assert [(r['state'], r['city']) for r in rows] == [
        ('Andaman and Nicobar Islands', 'Port Blair'), ('Chandigarh', 'Chandigarh'), ('Punjab', 'Sultanpur Lodhi')]
    assert rows[2]['listed_as'] == 'Sultanpur Lodhi (funded outside the 100 cities)'


def test_a_city_point_is_the_one_wikidata_item_or_the_most_populous():
    one = [{'qid': 'Q1', 'label': 'Pune', 'lon': 73.8, 'lat': 18.5, 'pop': 6200000}]
    assert d.choose_point(one) == {**one[0], 'of': 1}
    two = one + [{'qid': 'Q2', 'label': 'Pune', 'lon': 74.0, 'lat': 18.0, 'pop': 900},
                 {'qid': 'Q1', 'label': 'Pune', 'lon': 73.9, 'lat': 18.6, 'pop': 6200000}]
    assert d.choose_point(two)['qid'] == 'Q1' and d.choose_point(two)['of'] == 2
    assert d.choose_point([]) is None


def test_a_city_is_drawn_from_its_cached_point_or_left_unmapped():
    cache = {'Maharashtra|Pune': [{'qid': 'Q1', 'label': 'Pune', 'lon': 73.8, 'lat': 18.5, 'pop': 1}],
             'Gujarat|Nowhere': [],
             'qid|Q9': [{'qid': 'Q9', 'label': 'New Town', 'lon': 88.4, 'lat': 22.6, 'pop': None}]}
    assert d.draw_city({'state': 'Maharashtra', 'city': 'Pune'}, cache, {}, 'smart_cities') == \
        {'parts': [('wikidata_points', 'Q1')], 'drawn_as': 'Pune (Wikidata Q1)', 'note': ''}
    assert 'why' in d.draw_city({'state': 'Gujarat', 'city': 'Nowhere'}, cache, {}, 'smart_cities')
    rules = {'*': {'West Bengal|New Town Kolkata': {'qid': 'Q9', 'note': 'New Town, Kolkata'}}}
    out = d.draw_city({'state': 'West Bengal', 'city': 'New Town Kolkata'}, cache, rules, 'smart_cities')
    assert out['parts'] == [('wikidata_points', 'Q9')] and out['note'] == 'New Town, Kolkata'


def test_city_lookups_name_the_state_as_wikidata_does():
    assert d.wikidata_state('Daman and Diu') == 'Dadra and Nagar Haveli and Daman and Diu'
    assert d.wikidata_state('Odisha') == 'Odisha'


def test_a_city_with_a_wrong_wikidata_point_is_placed_inside_its_ulb():
    cache = {'ulb|DAHOD': [{'qid': 'ulb33', 'label': 'Dahod', 'lon': 74.26, 'lat': 22.84, 'pop': None}]}
    rules = {'*': {'Gujarat|Dahod': {'ulb_point': 'DAHOD', 'note': 'moved'}}}
    out = d.draw_city({'state': 'Gujarat', 'city': 'Dahod'}, cache, rules, 'smart_cities')
    assert out == {'parts': [('wikidata_points', 'ulb33')],
                   'drawn_as': 'Dahod (inside its Swachh Bharat Mission boundary)', 'note': 'moved'}
    assert d.city_lookups([{'state': 'Gujarat', 'city': 'Dahod'}], rules, 'smart_cities') == [('ulb|DAHOD', None)]
