"""Tests for scripts/build_town_index.py (no network).

The town index lists every town of the all-India ward map (sbm_wards) once, with its state, ward count and
extent, so the home search can answer "Panaji" and open the map on it.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_build_town_index.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_town_index as t  # noqa: E402


def test_clean_name_drops_the_kind_of_body_and_junk():
    assert t.clean_name('PANAJI') == 'Panaji'
    assert t.clean_name('Malerkotla (M Cl)') == 'Malerkotla'
    assert t.clean_name('Kurali (M Cl))') == 'Kurali'
    assert t.clean_name(' Paraspur (Np)') == 'Paraspur'
    assert t.clean_name('Municipal Council Narkhed') == 'Narkhed'
    assert t.clean_name('Municipalcouncilramtek') == 'Ramtek'
    assert t.clean_name('Jalgaon City Muncipal Corporation') == 'Jalgaon'
    assert t.clean_name('Lonand Nagarpanchayat') == 'Lonand'
    assert t.clean_name('Nagar Panchayat Mundervan') == 'Mundervan'
    assert t.clean_name('Pernem Municipal Council') == 'Pernem'
    assert t.clean_name('Sarthebari Municipal Board') == 'Sarthebari'
    assert t.clean_name('Sorbhog (M.B.)') == 'Sorbhog'
    assert t.clean_name('Dholka/Td&Gt;\n\n') == 'Dholka'
    assert t.clean_name('Mandvi_S') == 'Mandvi'
    assert t.clean_name('Hunsur(Tmc)') == 'Hunsur'
    assert t.clean_name('Cuncolim \n') == 'Cuncolim'
    assert t.clean_name('Nagar Nigam Greater Jaipur (Mc)') == 'Greater Jaipur'


def test_clean_name_keeps_nagar_inside_a_name():
    assert t.clean_name('Krishnanagar') == 'Krishnanagar'
    assert t.clean_name('Krishna Nagar') == 'Krishna Nagar'
    assert t.clean_name('Ahmednagar Municipal Corporation') == 'Ahmednagar'
    assert t.clean_name('Agra Cantt') == 'Agra Cantt'


def test_clean_name_of_nothing_left_is_empty():
    assert t.clean_name('') == ''
    assert t.clean_name(None) == ''
    assert t.clean_name('Municipal Council') == ''


def test_state_names_are_set_right():
    assert t.canonical_state('Andhra Pradhesh') == 'Andhra Pradesh'
    assert t.canonical_state('\nAndhra Pradhesh\n') == 'Andhra Pradesh'
    assert t.canonical_state('TAMIL NADU') == 'Tamil Nadu'
    assert t.canonical_state('Telanagana') == 'Telangana'
    assert t.canonical_state('Uttar Pardesh') == 'Uttar Pradesh'
    assert t.canonical_state('Uttarpradesh') == 'Uttar Pradesh'
    assert t.canonical_state('Uttarakhand\t') == 'Uttarakhand'
    assert t.canonical_state('Andaman And Nicobar Islands') == 'Andaman and Nicobar Islands'
    assert t.canonical_state('') == ''
    assert t.canonical_state('Atlantis') == ''


def row(code, name, state, x, y, d=0.01):
    return {'ulbcode': code, 'ulbname': name, 'statename': state,
            'xmin': x - d, 'ymin': y - d, 'xmax': x + d, 'ymax': y + d}


def test_a_town_is_its_code_with_the_name_most_of_its_wards_carry():
    rows = [row('802780', 'Sinnar', 'Maharashtra', 74.0, 19.85) for _ in range(13)]
    rows.append(row('802780', 'Canacona', 'Rajasthan', 74.0, 19.85))
    [town] = t.build_towns(rows)
    assert town['name'] == 'Sinnar'
    assert town['state'] == 'Maharashtra'
    assert town['wards'] == 14


def test_other_spellings_most_wards_share_are_kept_for_search_only():
    rows = [row('900252', 'Sawali', 'Maharashtra', 79.0, 20.0) for _ in range(9)]
    rows += [row('900252', 'Saoli', 'Maharashtra', 79.0, 20.0) for _ in range(7)]
    rows.append(row('900252', 'Saolii', 'Maharashtra', 79.0, 20.0))
    [town] = t.build_towns(rows)
    assert town['name'] == 'Sawali'
    assert town['aka'] == ['Saoli']


def test_a_stray_ward_far_from_the_town_is_left_out_of_its_extent():
    rows = [row('1', 'Panaji', 'Goa', 73.83, 15.49) for _ in range(30)]
    rows.append(row('1', 'Panaji', 'Goa', 77.0, 28.0))
    [town] = t.build_towns(rows)
    assert town['wards'] == 31
    w, s, e, n = town['bbox']
    assert w <= 73.82 and e >= 73.84 and e < 74 and n < 16


def test_two_codes_for_one_town_in_one_place_are_one_town():
    rows = [row('a', 'Pernem', '', 73.79, 15.72) for _ in range(7)]
    rows += [row('b', 'Pernem Municipal Council', 'North Goa?', 73.80, 15.72) for _ in range(3)]
    rows += [row('a', 'Pernem', 'Goa', 73.79, 15.72)]
    [town] = t.build_towns(rows)
    assert (town['name'], town['state'], town['wards']) == ('Pernem', 'Goa', 11)


def test_two_towns_of_one_name_far_apart_stay_two():
    rows = [row('a', 'Aurangabad', 'Maharashtra', 75.34, 19.88) for _ in range(5)]
    rows += [row('b', 'Aurangabad', 'Bihar', 84.37, 24.75) for _ in range(5)]
    towns = t.build_towns(rows)
    assert sorted(x['state'] for x in towns) == ['Bihar', 'Maharashtra']


def test_rows_with_no_code_group_by_name_and_state():
    rows = [row(None, 'Valpoi', 'Goa', 74.13, 15.53) for _ in range(4)]
    [town] = t.build_towns(rows)
    assert town['name'] == 'Valpoi' and town['wards'] == 4


def test_a_town_with_no_name_is_left_out():
    assert t.build_towns([row('x', '', 'Goa', 74.0, 15.5)]) == []


def test_the_extent_is_rounded_outward():
    [town] = t.build_towns([row('1', 'Valpoi', 'Goa', 74.1234, 15.5321, d=0.0001)])
    w, s, e, n = town['bbox']
    assert w <= 74.1233 and s <= 15.532 and e >= 74.1235 and n >= 15.5322
    assert all(round(v, 3) == v for v in town['bbox'])


def test_the_index_is_compact_and_sorted():
    rows = [row('1', 'Valpoi', 'Goa', 74.13, 15.53), row('2', 'Panaji', 'Goa', 73.83, 15.49)]
    out = t.index_json(t.build_towns(rows), {'sbm_wards': {'url': 'https://example/SBM_Wards.parquet', 'rows': 2},
                                             'wb_amrut_wards': {'url': 'u', 'rows': 0}})
    assert out['layers'] == ['sbm_wards', 'wb_amrut_wards']
    assert [x[0] for x in out['towns']] == ['Panaji', 'Valpoi']
    assert out['towns'][0] == ['Panaji', 'Goa', 1, 73.82, 15.48, 73.84, 15.5, [], 0, 's2']


def test_clean_name_reads_the_sources_misspellings_of_the_kind_of_body():
    assert t.clean_name('Ausa Municipal Concil') == 'Ausa'
    assert t.clean_name('Chalisgaon Municipal Coucil') == 'Chalisgaon'
    assert t.clean_name('Deoghar Municipal Corportion') == 'Deoghar'
    assert t.clean_name('Morshi Municiple Council') == 'Morshi'
    assert t.clean_name('Municiapal Council Deulgaon Raja') == 'Deulgaon Raja'
    assert t.clean_name('Navi Mumbai Municiple Corp') == 'Navi Mumbai'
    assert t.clean_name('City Corporation Belagavi') == 'Belagavi'
    assert t.clean_name('Kollam Corporation') == 'Kollam'
    assert t.clean_name('Jamshedpur Notified Area Committee') == 'Jamshedpur'
    assert t.clean_name('Jhalawar(M.Council') == 'Jhalawar'
    assert t.clean_name('Np Baberu') == 'Baberu'
    assert t.clean_name('Mc Devsar') == 'Devsar'
    assert t.clean_name('Tilhar Npp') == 'Tilhar'
    assert t.clean_name('Bodla_') == 'Bodla'
    assert t.clean_name('Nanded Waghala City Municipal Corporation, Nanded') == 'Nanded Waghala'
    assert t.clean_name('800120') == ''
    assert t.clean_name('Lucknow M.Corp') == 'Lucknow'
    assert t.clean_name('Kalaburagi Mcorp') == 'Kalaburagi'
    assert t.clean_name('Hinjilicut (M)Canacona') == 'Hinjilicut'
    assert t.clean_name('Puducherry;') == 'Puducherry'
    assert t.clean_name('Ward No 01') == ''
    assert t.clean_name('Warrd No 01') == ''
    assert t.clean_name('Secunderabad Cantonment Board') == 'Secunderabad Cantonment Board'
    assert t.clean_name('Muni-Ki-Reti') == 'Muni-Ki-Reti'


def test_a_default_name_far_from_its_town_names_nothing():
    rows = [row('800630', 'Canacona', 'Goa', 77.55, 29.96) for _ in range(70)]
    assert t.build_towns(rows) == []
    rows = [row('801821', 'Canacona', 'Goa', 85.38, 22.12) for _ in range(9)]
    rows += [row('801821', 'Barbil', 'Odisha', 85.38, 22.12) for _ in range(2)]
    [town] = t.build_towns(rows)
    assert (town['name'], town['state'], town['wards']) == ('Barbil', 'Odisha', 11)
    [goa] = t.build_towns([row('803254', 'Canacona', 'Goa', 74.03, 15.01) for _ in range(12)])
    assert goa['name'] == 'Canacona'


def test_another_towns_name_on_some_wards_is_not_kept_as_a_spelling():
    rows = [row('1', 'Varkala', 'Kerala', 76.71, 8.73) for _ in range(6)]
    rows += [row('1', 'Thiruvananthpuram', 'Kerala', 76.71, 8.73) for _ in range(3)]
    [town] = t.build_towns(rows)
    assert town['aka'] == []


def test_the_town_index_was_built_from_the_layers_now_published():
    """A re-baked ward layer needs `python3 scripts/build_town_index.py --refresh`, or the search frames old towns."""
    import json
    index = json.loads(t.OUT.read_text())
    layers = {x['id']: x for x in json.loads(t.CATALOG.read_text())['layers']}
    assert list(index['sources']) == list(t.MULTI_TOWN)
    for lid, src in index['sources'].items():
        assert src == {'url': layers[lid]['parquet']['url'], 'rows': layers[lid]['rows']}, lid


def wrow(code, town, ward, no, x=74.0, y=15.5, layer='sbm_wards'):
    r = row(code, town, 'Goa', x, y)
    r.update(wardname=ward, wardno=no, layer=layer)
    return r


def test_ward_numbers_come_from_the_code_or_the_name():
    assert t.ward_number('12', 'Chamunda Vihar') == '12'
    assert t.ward_number('012', '') == '12'
    assert t.ward_number(None, 'Ward No. 7') == '7'
    assert t.ward_number('802780001', 'Ward 3') == '3'
    assert t.ward_number(None, 'Chamunda Vihar') == ''
    assert t.ward_number(5, None) == '5'


def test_a_ward_name_that_only_gives_its_number_or_its_town_is_no_name():
    assert t.ward_name('Ward 12', 'Panaji') == ''
    assert t.ward_name('Ward No. 12', 'Panaji') == ''
    assert t.ward_name('Ward', 'Panaji') == ''
    assert t.ward_name('PANAJI', 'Panaji') == ''
    assert t.ward_name('', 'Panaji') == ''
    assert t.ward_name('One', 'Panaji') == ''
    assert t.ward_name('Twenty One', 'Panaji') == ''
    assert t.ward_name('Ward Thirty-Two', 'Panaji') == ''
    assert t.ward_name('Onera', 'Panaji') == 'Onera'
    assert t.ward_name('\tSardar Vallab Bhai Patel Ward', 'Sukma') == 'Sardar Vallab Bhai Patel Ward'
    assert t.ward_name('INDRA NAGAR', 'Sidhpura') == 'Indra Nagar'
    assert t.ward_name('Ravidass Nagar, Gobind Nagar', 'Malerkotla') == 'Ravidass Nagar, Gobind Nagar'
    assert t.ward_name('Naulakha &Amp; Army Area', 'Agra') == 'Naulakha & Army Area'


def test_a_town_lists_its_wards_once_each_by_number():
    rows = [wrow('1', 'Kashipur', 'Chamunda Vihar', '12'), wrow('1', 'Kashipur', 'Ward 3', '3'),
            wrow('1', 'Kashipur', 'Chamunda Vihar', '12', x=74.01), wrow('1', 'Kashipur', '', None)]
    [town] = t.build_towns(rows)
    assert town['wards'] == 4
    assert [w[:2] for w in town['ward_rows']] == [['3', ''], ['12', 'Chamunda Vihar']]
    assert town['ward_rows'][1][4] >= 74.02  # the two copies of ward 12 are one extent


def test_a_town_in_both_layers_is_the_one_with_more_wards():
    rows = [wrow('a', 'Durgapur', 'Ward 1', '1') for _ in range(3)]
    rows += [wrow('250034', 'Durgapur', 'Durgapur', str(i), layer='wb_amrut_wards') for i in range(1, 44)]
    [town] = t.build_towns(rows)
    assert (town['layer'], town['wards'], town['id']) == ('wb_amrut_wards', 43, 'w250034')


def test_the_ward_file_is_by_town_id():
    towns = t.build_towns([wrow('802780', 'Sinnar', 'Shivaji Nagar', '4')])
    assert t.wards_json(towns)['towns'] == {'s802780': [['4', 'Shivaji Nagar', 73.99, 15.49, 74.01, 15.51]]}


def test_town_ids_are_safe_in_a_file_name():
    [town] = t.build_towns([row(None, 'Valpoi (M)', 'Goa', 74.13, 15.53)])
    assert town['id'] == 's-valpoi-goa'


# Localities: names only, for the search. Each is a place inside a ward of the town whose ward holds it.

def loc(name, src='s', code='1', town='Kashipur', ward='Chamunda Vihar', no='12', x=74.0, y=15.5, d=0.002, kind=''):
    """A locality as read_localities gives it: its name and extent, and the ward (with its town) it lies in."""
    return {'src': src, 'name': name, 'kind': kind, 'layer': 'sbm_wards', 'ulbcode': code, 'ulbname': town,
            'statename': 'Goa', 'wardno': no, 'wardname': ward,
            'xmin': x - d, 'ymin': y - d, 'xmax': x + d, 'ymax': y + d}


def kashipur():
    return t.build_towns([wrow('1', 'Kashipur', 'Chamunda Vihar', '12'), wrow('1', 'Kashipur', 'Ward 3', '3')])


def test_a_locality_name_is_each_place_it_lists():
    assert t.locality_names('Old Sc Colony, Rajakawada, Indiranagar', 'Hyderabad') == [
        'Old Sc Colony', 'Rajakawada', 'Indiranagar']
    assert t.locality_names('KRISHNA NAGAR', 'Visakhapatnam') == ['Krishna Nagar']
    assert t.locality_names('Near Vyasaraya Mata', 'Kundapura') == ['Vyasaraya Mata']
    assert t.locality_names('Shiv Colony; Ram Nagar; Shiv Colony', 'Agra') == ['Shiv Colony', 'Ram Nagar']


def test_a_locality_name_that_says_nothing_is_no_name():
    assert t.locality_names('Ward 2', 'Ahmedabad') == []
    assert t.locality_names('9', 'Kapurthala') == []
    assert t.locality_names('Agra', 'Agra') == []
    assert t.locality_names('Area Category', 'Agra') == []
    assert t.locality_names('', 'Agra') == []
    assert t.locality_names('Pr', 'Agra') == []


def test_a_long_list_keeps_its_first_places():
    names = t.locality_names(', '.join(f'Place {c}' for c in 'abcdefghijkl'), 'Indore')
    assert len(names) == t.MAX_LOCALITY_PARTS and names[0] == 'Place a'


def test_a_locality_goes_to_the_town_and_ward_it_lies_in():
    out = t.build_localities([loc('Shiv Colony', d=0.01)], kashipur())
    assert out == {'s1': [['Shiv Colony', '12', 's', 73.99, 15.49, 74.01, 15.51]]}


def test_a_small_locality_opens_the_map_with_room_around_it():
    [[e]] = t.build_localities([loc('Shiv Colony', d=0.0005)], kashipur()).values()
    assert e[5] - e[3] >= 2 * t.LOCALITY_MIN_HALF and e[6] - e[4] >= 2 * t.LOCALITY_MIN_HALF
    assert e[3] < 74.0 < e[5]


def test_a_locality_in_no_town_we_have_is_left_out():
    assert t.build_localities([loc('Shiv Colony', code='999', town='Elsewhere')], kashipur()) == {}


def test_a_locality_named_as_its_ward_is_left_to_the_ward():
    assert t.build_localities([loc('Chamunda Vihar'), loc('Chamunda  vihaar')], kashipur()) == {}


def test_one_place_from_two_sources_is_one_the_government_one_kept():
    out = t.build_localities([loc('Krishna Nagar', src='o', x=74.004, d=0, kind='neighborhood'),
                              loc('Krishna Nagar', src='s')], kashipur())
    assert [e[2] for e in out['s1']] == ['s']


def test_one_name_far_apart_in_a_town_is_two_places():
    out = t.build_localities([loc('Krishna Nagar'), loc('Krishna Nagar', x=74.05, no='3', ward='Ward 3')], kashipur())
    assert [e[1] for e in out['s1']] == ['12', '3']


def test_an_osm_point_gets_a_box_the_size_of_its_kind():
    out = t.build_localities([loc('Krishna Nagar', src='o', d=0, kind='neighborhood'),
                              loc('Old Town', src='o', d=0, kind='macrohood', x=74.1)], kashipur())
    small, big = sorted(out['s1'], key=lambda e: e[0])
    assert small[0] == 'Krishna Nagar' and small[5] - small[3] < 0.015
    assert big[0] == 'Old Town' and big[5] - big[3] > 0.015


def test_the_locality_file_records_its_sources_and_is_by_town():
    out = t.localities_json({'s1': [['Shiv Colony', '12', 's', 1, 2, 3, 4]]}, {'sbm_wards': {'url': 'u', 'rows': 1}},
                            {'osm': 'Overture 2026-12-16.0'})
    assert out['towns'] == {'s1': [['Shiv Colony', '12', 's', 1, 2, 3, 4]]}
    assert out['wards_from'] == {'sbm_wards': {'url': 'u', 'rows': 1}}
    assert out['sources'] == {'osm': 'Overture 2026-12-16.0'}
    assert 'OpenStreetMap' in out['about']


def test_a_town_named_only_by_its_bodys_initials_gets_its_name():
    [town] = t.build_towns([row('802947', 'Gvmc', 'Andhra Pradesh', 83.2, 17.7) for _ in range(3)])
    assert (town['name'], town['aka']) == ('Visakhapatnam', ['Gvmc'])
    assert t.clean_name('Cmc Chamajanagar') == 'Chamajanagar'
    assert t.clean_name('Tmc Hukkeri') == 'Hukkeri'


def test_a_name_after_the_kind_of_body_loses_its_of():
    assert t.clean_name('Municipal Corporation Of Greater Mumbai') == 'Greater Mumbai'
    assert t.clean_name('Municipal Corporation of Delhi') == 'Delhi'
    assert t.clean_name('Ofrai') == 'Ofrai'


def test_prabhag_is_a_ward_by_its_number():
    assert t.ward_name('Prabhag 16', 'Wardha') == ''
    assert t.ward_name('Prabhag No. 3', 'Wardha') == ''
    assert t.locality_names('Prabhag 16', 'Wardha') == []


# Every ward map places localities: a city ward map gives the ward number its map shows.

def test_a_locality_on_a_city_ward_map_keeps_that_maps_ward_number():
    r = dict(loc('Shiv Colony', d=0.01), cities=[{'layer': 'wards_kashipur', 'no': '7'}])
    assert t.build_localities([r], kashipur()) == {
        's1': [['Shiv Colony', '12', 's', 73.99, 15.49, 74.01, 15.51, {'wards_kashipur': '7'}]]}


def test_a_locality_only_a_city_ward_map_holds_goes_to_that_maps_city():
    r = {'src': 'o', 'name': 'Salt Lake', 'kind': 'neighborhood', 'layer': None, 'ulbcode': None, 'ulbname': None,
         'statename': None, 'wardno': None, 'wardname': None, 'xmin': 88.4, 'ymin': 22.58, 'xmax': 88.4, 'ymax': 22.58,
         'cities': [{'layer': 'wards_kolkata', 'no': '32'}, {'layer': 'wards_kolkata_old', 'no': '30'}]}
    [[e]] = t.build_localities([r], kashipur()).values()
    assert list(t.build_localities([r], kashipur())) == ['c-wards_kolkata']
    assert (e[0], e[1], e[7]) == ('Salt Lake', '', {'wards_kolkata': '32', 'wards_kolkata_old': '30'})


def test_the_living_atlas_map_is_one_of_the_maps_of_many_towns():
    assert 'livingatlas_wards' in t.MULTI_TOWN
    towns = t.build_towns([wrow('249785', 'Agartala', 'Ward No.9', '9', layer='livingatlas_wards')])
    assert towns[0]['id'] == 'l249785'


def test_a_ward_the_source_draws_twice_is_counted_once():
    rows = [wrow('1', 'Agartala', 'Ward No.9', '9'), wrow('1', 'Agartala', 'Ward No.9', '9'),
            wrow('1', 'Agartala', 'Ward No.10', '10', x=74.05)]
    [town] = t.build_towns(rows)
    assert town['wards'] == 2


def test_union_territories_as_the_sources_spell_them():
    assert t.canonical_state('Andaman & Nicobar') == 'Andaman and Nicobar Islands'
    assert t.canonical_state('Daman & Diu') == 'Dadra and Nagar Haveli and Daman and Diu'
    assert t.canonical_state('Dadra Nagar Haveli') == 'Dadra and Nagar Haveli and Daman and Diu'
    assert t.canonical_state('Jammu And Kashmir') == 'Jammu and Kashmir'


def test_a_city_maps_ward_number_is_read_like_any_other():
    r = dict(loc('Alipore', d=0.01), cities=[{'layer': 'wards_kolkata', 'no': '074\n'}, {'layer': 'wards_mumbai', 'no': ' A '}])
    [[e]] = t.build_localities([r], kashipur()).values()
    assert e[7] == {'wards_kolkata': '74', 'wards_mumbai': 'A'}
