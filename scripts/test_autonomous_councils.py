"""Tests for autonomous_councils.py: council villages matched to LGD villages, never guessed."""
from __future__ import annotations

import autonomous_councils as ac

POOL = [
    {'id': 1, 'name': 'Gelapukhuri Gaon', 'sub': 'Tinsukia', 'dist': 'Tinsukia'},
    {'id': 2, 'name': 'Kendukuchi', 'sub': 'Sarupathar', 'dist': 'Golaghat'},
    {'id': 3, 'name': 'Kendukuchi', 'sub': 'Golaghat', 'dist': 'Golaghat'},
    {'id': 4, 'name': 'Nahrubasti', 'sub': 'Kaliabor', 'dist': 'Nagaon'},
    {'id': 5, 'name': 'Nahrubasti', 'sub': 'Raha', 'dist': 'Nagaon'},
    {'id': 6, 'name': 'Dhansiripur Chalchali', 'sub': 'Dhemaji', 'dist': 'Dhemaji'},
    {'id': 7, 'name': 'Barkhat', 'sub': 'Sonapur', 'dist': 'Kamrup Metro'},
    {'id': 8, 'name': 'Hahdali (Haholgili)', 'sub': 'Ghograpar (Pt)', 'dist': 'Nalbari'},
]


def by_district(name):
    return [v for v in POOL if v['dist'] == name]


def test_name_forms_split_run_together_words_and_alternatives():
    assert ac.name_forms('BarkhatGaon') == ['Barkhat']
    assert ac.name_forms('Dhansiripurchalchali/Sugrengbari') == ['Dhansiripurchalchali', 'Sugrengbari']
    assert ac.name_forms('Gelapukhuri') == ['Gelapukhuri']


def test_exact_after_generic_words():
    r = ac.match_village('Gelapukhuri', 'Tinsukia', by_district('Tinsukia'))
    assert (r['match'], r['lgd_id']) == ('exact', 1)


def test_two_same_named_villages_are_told_apart_by_the_listed_circle():
    r = ac.match_village('Nahrubasti', 'Kaliabor', by_district('Nagaon'))
    assert (r['match'], r['lgd_id']) == ('exact_in_circle', 4)
    r = ac.match_village('Nahrubasti', 'Batadrava', by_district('Nagaon'))
    assert (r['match'], r['lgd_id']) == ('ambiguous', None)


def test_a_near_spelling_counts_only_inside_the_listed_circle():
    r = ac.match_village('Kandukuchi', 'Sarupathar', by_district('Golaghat'))
    assert (r['match'], r['lgd_id']) == ('close_in_circle', 2)
    r = ac.match_village('Kandukuchi', 'Bokakhat', by_district('Golaghat'))
    assert r['lgd_id'] is None and r['match'] in ('review', 'ambiguous')


def test_an_alternative_name_after_a_slash_can_match():
    r = ac.match_village('Dhansiripurchalchali/Sugrengbari', 'Bordoloni', by_district('Dhemaji'))
    assert r['lgd_id'] == 6


def test_circle_names_compare_through_abbreviations_and_pt_tags():
    assert ac.same_circle('Dbr East', 'Dibrugarh East')
    assert ac.same_circle('Ghograpar', 'Ghograpar (Pt)')
    assert ac.same_circle('Doomdooma', 'Doom Dooma')
    assert not ac.same_circle('Bokakhat', 'Sarupathar')


def test_listed_districts_reach_their_lgd_districts_and_parents():
    assert ac.pool_districts('Barpeta& Bajali') == ['Barpeta', 'Bajali']
    assert ac.pool_districts('Sribhumi') == ['Karimganj']
    assert ac.pool_districts('Charaideo') == ['Charaideo', 'Sivasagar']
    assert ac.pool_districts('Sivasagar/Charaideo') == ['Sivasagar', 'Charaideo']
    assert ac.pool_districts('Tinsukia') == ['Tinsukia']


def test_village_rows_keep_the_published_name_and_say_why_unmapped():
    listed = {'council': 'Moran', 'source_ref': 'x', 'constituency': 'c', 'district': 'Tinsukia',
              'circle': 'Tinsukia', 'sl': '1', 'village': 'Zzyzx (Moran Part)', 'name': 'Zzyzx', 'part': 'True'}
    row = ac.village_feature(listed, by_district, by_district, set())
    assert row['name'] == 'Zzyzx (Moran Part)' and row['part'] is True
    assert row['mapped'] is False and row['why_unmapped']
    assert row['legal_basis'] == 'Assam state Act' and row['state'] == 'Assam'


DIRECTORY = [{'id': 801, 'name': 'Hapjan Gaon', 'sub': 'Doom Dooma', 'dist': 'Tinsukia', 'code': '290001'},
             {'id': 802, 'name': 'Natun Hapjan', 'sub': 'Doom Dooma', 'dist': 'Tinsukia', 'code': ''}]


def test_current_lgd_list_first_then_drawn_by_its_code():
    listed = {'council': 'Moran', 'source_ref': 'x', 'constituency': 'c', 'district': 'Tinsukia',
              'circle': 'Doomdooma', 'sl': '2', 'village': 'Hapjan Gaon (Moran Part)', 'name': 'Hapjan Gaon',
              'part': 'True'}
    row = ac.village_feature(listed, lambda d: DIRECTORY, by_district, {801})
    assert (row['mapped'], row['lgd_code'], row['matched_in'], row['census_2011']) == (
        True, 801, 'LGD village list (2026)', '290001')


def test_in_the_current_list_without_a_boundary_keeps_its_code_and_says_so():
    listed = {'council': 'Moran', 'source_ref': 'x', 'constituency': 'c', 'district': 'Tinsukia',
              'circle': 'Doomdooma', 'sl': '3', 'village': 'Natun Hapjan', 'name': 'Natun Hapjan', 'part': 'False'}
    row = ac.village_feature(listed, lambda d: DIRECTORY, by_district, {801})
    assert (row['mapped'], row['lgd_code']) == (False, 802)
    assert 'no boundary' in row['why_unmapped']


def test_falls_back_to_the_2011_boundary_names():
    listed = {'council': 'Moran', 'source_ref': 'x', 'constituency': 'c', 'district': 'Tinsukia',
              'circle': 'Tinsukia', 'sl': '4', 'village': 'Gelapukhuri (Moran Part)', 'name': 'Gelapukhuri',
              'part': 'True'}
    row = ac.village_feature(listed, lambda d: [], by_district, set())
    assert (row['mapped'], row['lgd_code'], row['matched_in']) == (True, 1, 'LGD boundaries (2011 names)')


def test_different_numbers_or_first_letters_are_never_the_same_village():
    assert not ac.plausible('No.2 Dharmapur', 'No.3 Dharmapur')
    assert not ac.plausible('Tekeri Block No.2', 'Tekeri Gaon Block No.1')
    assert not ac.plausible('No- 1 Rampur', 'No.1 Amarpur')
    assert not ac.plausible('Outala', 'Choutala')
    assert not ac.plausible('Arnishbari', '8/11 Arnish Bari')    # numbers on one side only
    assert ac.plausible('1 No Kekankuchi', 'No.1.Kekan Kuchi')
    assert ac.plausible('Kandukuchi', 'Kendukuchi')


def test_guards_stop_a_fuzzy_match_across_numbers():
    pool = [{'id': 9, 'name': 'No.3 Dharmapur', 'sub': 'Gogamukh', 'dist': 'Dhemaji'}]
    assert ac.match_village('No.2 Dharmapur', 'Bordoloni', pool) == {'match': 'review', 'lgd_id': None}
    pool = [{'id': 9, 'name': 'Choutala', 'sub': 'Kamalpur', 'dist': 'Kamrup'}]
    assert ac.match_village('Outala', 'Kamalpur', pool)['lgd_id'] is None


def test_manipur_councils_are_drawn_by_their_hill_districts():
    rows = ac.manipur_features()
    by = {}
    for r in rows:
        by.setdefault(r['council'], []).append((r['name'], r['match']))
    assert len(by) == 6
    assert by['Ukhrul Autonomous District Council'] == [('Ukhrul', 'district'), ('Kamjong', 'district_carved_2016')]
    assert all(r['legal_basis'].startswith('Manipur (Hill Areas) District Councils Act, 1971') for r in rows)
    assert all(r['lgd_layer'] == 'lgd_districts' and r['mapped'] for r in rows)


def test_gta_is_its_hill_subdivisions_plus_the_named_siliguri_mouzas():
    subs, mouzas = ac.gta_parts()
    assert [s[0] for s in subs][:3] == ['Darjeeling Pulbazar', 'Rangli Rangliot', 'Jorebunglow Sukiapokhri']
    assert len(subs) == 8 and len(mouzas) == 18
    assert mouzas[0] == 'Lohagarh Tea Garden' and mouzas[-1] == 'Nipania'


def test_sinlung_villages_are_listed_without_geometry_since_mizoram_has_no_village_polygons():
    rows = ac.sinlung_features()
    assert len(rows) == 31
    assert rows[0]['name'] == 'Daido' and rows[0]['district'] == 'Saitual' and rows[0]['circle'] == 'Phullen'
    assert not any(r['mapped'] for r in rows)
    assert all('no village polygons' in r['why_unmapped'] for r in rows)


def test_roman_part_numbers_and_one_sided_numbers_are_different_villages():
    assert not ac.plausible('Nayapara Pt I', 'Nayapara Pt II')
    assert not ac.plausible('KharijaDolaigaon Pt I', 'Kharija Dalaigaon Pt.2')
    assert ac.plausible('KharijaDolaigaon Pt II', 'Kharija Dalaigaon Pt.2')
    assert not ac.plausible('Tekeri Block NC', 'Tekeri Gaon Block No.1')
    assert not ac.plausible('Hiloidhari Te 15/47 Nlr', 'Hiloidhari T.E. Grant')


def test_exact_in_circle_still_needs_the_same_part_number():
    pool = [{'id': 1, 'name': 'Nayapara Pt II', 'sub': 'Bijni', 'dist': 'X'},
            {'id': 2, 'name': 'Nayapara Pt I', 'sub': 'Other', 'dist': 'X'}]
    assert ac.match_village('Nayapara Pt I', 'Bijni', pool)['lgd_id'] != 1


def test_a_village_with_two_polygons_is_one_candidate_not_two():
    pool = [{'id': 7, 'name': 'Baghjan Gaon', 'sub': 'Doom Dooma', 'dist': 'Tinsukia'},
            {'id': 7, 'name': 'Baghjan Gaon', 'sub': 'Doom Dooma', 'dist': 'Tinsukia'}]
    assert ac.match_village('Baghjan Gaon', 'Doomdooma', pool) == {'match': 'exact', 'lgd_id': 7}


def test_a_match_through_a_bracketed_name_says_so():
    pool = [{'id': 3, 'name': 'Baligaon', 'sub': 'Titabar', 'dist': 'Jorhat'}]
    assert ac.match_village('Rungajan (Baligaon)', '', pool) == {'match': 'exact_alias', 'lgd_id': 3}
