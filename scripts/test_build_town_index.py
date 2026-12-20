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
    out = t.index_json(t.build_towns(rows), source='https://example/SBM_Wards.parquet', rows=2)
    assert out['layer'] == 'sbm_wards'
    assert [x[0] for x in out['towns']] == ['Panaji', 'Valpoi']
    assert out['towns'][0][:3] == ['Panaji', 'Goa', 1]
    assert len(out['towns'][0]) == 7          # no aka: none written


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


def test_the_town_index_was_built_from_the_layer_now_published():
    """A re-baked sbm_wards needs `python3 scripts/build_town_index.py --refresh`, or the search frames old towns."""
    import json
    index = json.loads(t.OUT.read_text())
    layer = next(x for x in json.loads(t.CATALOG.read_text())['layers'] if x['id'] == t.LAYER)
    assert index['source'] == layer['parquet']['url']
    assert index['rows'] == layer['rows']
