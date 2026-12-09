"""Tests for scripts/build_wards_derived.py (no network).

Two derived datasets for the home ward search, kept apart because their licences differ:
  A. official ward names (government lists, CC-BY-4.0) for ward maps that carry only numbers, matched by number;
  B. a neighbourhood index (OpenStreetMap place names, ODbL), each name placed in the ward that contains it.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_wards_derived.py -q
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_wards_derived as b  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


# ── name keys: the same spelling-tolerant key as web/src/ward-names.ts ──────

def test_name_key_matches_the_web_search_key_on_the_shared_cases():
    cases = json.loads((ROOT / 'shared' / 'name_key_cases.json').read_text())['cases']
    assert len(cases) >= 8
    for text, key in cases:
        assert b.name_key(text) == key, text


# ── the OpenStreetMap extract ────────────────────────────────────────────────

def test_the_extract_keeps_every_named_place_kind_and_named_localities():
    sql = b.PLACE_FILTER_SQL
    assert "tags['name'] IS NOT NULL" in sql
    for kind in ('suburb', 'neighbourhood', 'quarter', 'locality', 'hamlet', 'village'):
        assert f"'{kind}'" in sql
    assert "tags['landuse'] = 'locality'" in sql                 # catches "Ramganj" in Lucknow


def test_a_local_extract_is_recorded_by_its_date_and_md5(tmp_path):
    pbf = tmp_path / 'india-261127.osm.pbf'
    pbf.write_bytes(b'osm')
    rec = b.extract_record(pbf)
    assert rec['as_of'] == '2026-11-27' and rec['md5'] == hashlib.md5(b'osm').hexdigest()
    assert rec['url'] == 'https://download.geofabrik.de/asia/india/india-261127.osm.pbf'


@pytest.fixture
def osm_cache(tmp_path):
    """A tiny extract cache: node 1 in the box, node 2 outside, way 10 (nodes 101-104, a closed square) in the box,
    relation 20 whose outer ring is way 30 (nodes 301-304), also in the box."""
    con = b.connect()
    d = tmp_path / 'osm'
    d.mkdir()
    con.execute(f"""COPY (SELECT * FROM (VALUES
        ('node', 1::BIGINT, MAP {{'place': 'suburb', 'name': 'Aminabad'}}, []::BIGINT[], []::VARCHAR[], []::VARCHAR[], 0.5, 0.5),
        ('node', 2, MAP {{'place': 'suburb', 'name': 'Far'}}, [], [], [], 5.0, 5.0),
        ('way', 10, MAP {{'landuse': 'locality', 'name': 'Ramganj'}}, [101, 102, 103, 104, 101], [], [], NULL, NULL),
        ('relation', 20, MAP {{'place': 'quarter', 'name': 'Old Town', 'type': 'multipolygon'}}, [30], ['way'], ['outer'],
         NULL, NULL)
        ) t(kind, id, tags, refs, ref_types, ref_roles, lat, lon)) TO '{d / 'tagged.parquet'}' (FORMAT parquet)""")
    con.execute(f"""COPY (SELECT * FROM (VALUES (30::BIGINT, [301, 302, 303, 304, 301]::BIGINT[])) t(id, refs))
                    TO '{d / 'member_ways.parquet'}' (FORMAT parquet)""")
    con.execute(f"""COPY (SELECT * FROM (VALUES
        (101::BIGINT, 0.1, 0.1), (102, 0.3, 0.1), (103, 0.3, 0.3), (104, 0.1, 0.3),
        (301, 0.6, 0.6), (302, 0.9, 0.6), (303, 0.9, 0.9), (304, 0.6, 0.9)) t(id, lon, lat))
                    TO '{d / 'way_nodes.parquet'}' (FORMAT parquet)""")
    return con, d


def test_a_city_s_elements_are_its_nodes_ways_and_relations_with_their_geometry(osm_cache):
    con, d = osm_cache
    els = b.city_elements(con, d, (0.0, 0.0, 1.0, 1.0))
    by = {(e['type'], e['id']): e for e in els}
    assert sorted(by) == [('node', 1), ('relation', 20), ('way', 10)]
    assert by[('way', 10)]['geometry'][:2] == [{'lon': 0.1, 'lat': 0.1}, {'lon': 0.3, 'lat': 0.1}]
    assert by[('relation', 20)]['members'][0]['role'] == 'outer'
    names = sorted(f['name'] for f in b.features({'elements': els}))
    assert names == ['Aminabad', 'Old Town', 'Ramganj']


# ── features from an answer ──────────────────────────────────────────────────

SQUARE = [{'lat': 0.1, 'lon': 0.1}, {'lat': 0.1, 'lon': 0.3}, {'lat': 0.3, 'lon': 0.3}, {'lat': 0.3, 'lon': 0.1},
          {'lat': 0.1, 'lon': 0.1}]


def test_names_prefer_latin_keep_the_local_script_and_collect_distinct_alternatives():
    name, alts, local = b.feature_names({'name': 'रामगंज', 'name:en': 'Ramganj', 'alt_name': 'Ram Ganj;Ramgunj',
                                         'old_name': 'Ramganj', 'name:hi': 'रामगंज'})
    assert name == 'Ramganj' and local == 'रामगंज'
    assert alts == ['Ramgunj']          # "Ram Ganj" has Ramganj's key; the old name repeats it


def test_a_name_only_in_a_local_script_stays_but_has_no_search_key():
    name, alts, local = b.feature_names({'name': 'রাজারহাট'})
    assert (name, alts, local) == ('রাজারহাট', [], 'রাজারহাট')
    assert b.name_key(name) == ''


def test_features_take_nodes_closed_ways_and_relations_and_skip_junk():
    answer = {'elements': [
        {'type': 'node', 'id': 1, 'lat': 0.5, 'lon': 0.5, 'tags': {'place': 'suburb', 'name': 'Aminabad', 'wikidata': 'Q1'}},
        {'type': 'way', 'id': 2, 'geometry': SQUARE, 'bounds': {}, 'tags': {'landuse': 'locality', 'name': 'Ramganj'}},
        {'type': 'relation', 'id': 3, 'tags': {'place': 'quarter', 'name': 'Old Town'},
         'members': [{'type': 'way', 'role': 'outer', 'geometry': SQUARE[:3]},
                     {'type': 'way', 'role': 'outer', 'geometry': SQUARE[2:]}]},
        {'type': 'node', 'id': 4, 'lat': 0.5, 'lon': 0.5, 'tags': {'place': 'locality', 'name': "friend's house"}},
        {'type': 'node', 'id': 5, 'lat': 0.5, 'lon': 0.5, 'tags': {'place': 'city', 'name': 'Lucknow'}},
    ]}
    fs = {f['osm_id']: f for f in b.features(answer)}
    assert sorted(fs) == [1, 2, 3]
    assert fs[1]['kind'] == 'suburb' and fs[1]['wkt'] is None and (fs[1]['lon'], fs[1]['lat']) == (0.5, 0.5)
    assert fs[1]['wikidata'] == 'Q1'
    assert fs[2]['kind'] == 'locality (landuse)' and fs[2]['wkt'].startswith('POLYGON')
    assert 0.1 < fs[2]['lon'] < 0.3 and 0.1 < fs[2]['lat'] < 0.3        # a point inside the area
    assert fs[3]['wkt'].startswith(('POLYGON', 'MULTIPOLYGON'))           # outer ways joined into a ring


def test_an_unclosed_way_keeps_its_middle_point_and_no_area():
    f, = b.features({'elements': [{'type': 'way', 'id': 9, 'tags': {'place': 'locality', 'name': 'Line Bazar'},
                                   'geometry': SQUARE[:3], 'bounds': {'minlat': 0.1, 'minlon': 0.1, 'maxlat': 0.3,
                                                                      'maxlon': 0.3}}]})
    assert f['wkt'] is None and (f['lon'], f['lat']) == (0.2, 0.2)


# ── the city of each ward map, current map first ─────────────────────────────

def test_city_layers_read_ward_places_in_order():
    ts = """export const WARD_PLACES = {
  wards_pune: { city: 'Pune', mugilu: 'pune' },
  wards_lucknow: { city: 'Lucknow', mugilu: 'lucknow' },
  wards_pune_2025: { city: 'Pune', mugilu: 'pune' },
};"""
    assert b.city_layers(ts) == {'Pune': ['wards_pune', 'wards_pune_2025'], 'Lucknow': ['wards_lucknow']}


# ── placing each name in its ward ────────────────────────────────────────────

@pytest.fixture
def two_wards(tmp_path):
    """Ward 1 is the square (0,0)-(1,1), ward 2 the square (1,0)-(2,1)."""
    pq = tmp_path / 'wards_test.parquet'
    con = b.connect()
    con.execute(f"""COPY (SELECT * FROM (VALUES
        ('1', ST_GeomFromText('POLYGON((0 0,1 0,1 1,0 1,0 0))')),
        ('2', ST_GeomFromText('POLYGON((1 0,2 0,2 1,1 1,1 0))'))) t(ward_no, geom)) TO '{pq}' (FORMAT parquet)""")
    return con, pq


def feat(osm_id, name, lon, lat, wkt=None, kind='suburb'):
    return {'osm_type': 'node' if wkt is None else 'way', 'osm_id': osm_id, 'name': name, 'alt_names': [],
            'name_local': '', 'kind': kind, 'wikidata': '', 'lon': lon, 'lat': lat, 'wkt': wkt}


def test_each_point_goes_to_the_ward_that_contains_it_and_outside_points_are_left_out(two_wards):
    con, pq = two_wards
    wards = b.ward_polygons(con, 'wards_test', pq, number_col='ward_no')
    rows = b.assign(con, [feat(1, 'Aminabad', 0.5, 0.5), feat(2, 'Chowk', 1.5, 0.5), feat(3, 'Far', 5, 5)],
                    wards, {'1': 'Hussainabad'})
    by = {r['osm_id']: r for r in rows}
    assert sorted(by) == [1, 2]
    assert (by[1]['ward_no'], by[1]['ward_name']) == ('1', 'Hussainabad')
    assert (by[2]['ward_no'], by[2]['ward_name']) == ('2', '')
    assert by[1]['spans_wards'] is False and by[1]['wards_spanned'] == []


def test_an_area_across_a_ward_boundary_is_flagged_with_the_wards_it_spans(two_wards):
    con, pq = two_wards
    wards = b.ward_polygons(con, 'wards_test', pq, number_col='ward_no')
    across = feat(7, 'Across', 0.9, 0.5, 'POLYGON((0.5 0.2,1.5 0.2,1.5 0.8,0.5 0.8,0.5 0.2))')
    inside = feat(8, 'Inside', 0.3, 0.3, 'POLYGON((0.2 0.2,0.4 0.2,0.4 0.4,0.2 0.4,0.2 0.2))')
    sliver = feat(9, 'Sliver', 0.5, 0.5, 'POLYGON((0.1 0.1,1.01 0.1,1.01 0.9,0.1 0.9,0.1 0.1))')
    by = {r['osm_id']: r for r in b.assign(con, [across, inside, sliver], wards, {})}
    assert by[7]['spans_wards'] is True and by[7]['wards_spanned'] == ['1', '2']
    assert by[8]['spans_wards'] is False
    assert by[9]['spans_wards'] is False      # 1% over the line is a drawing difference, not a span


# ── checks ───────────────────────────────────────────────────────────────────

def test_containment_is_rechecked_independently_and_a_wrong_ward_is_reported(two_wards):
    con, pq = two_wards
    wards = b.ward_polygons(con, 'wards_test', pq, number_col='ward_no')
    rows = b.assign(con, [feat(1, 'Aminabad', 0.5, 0.5)], wards, {})
    assert b.recheck_containment(rows, wards) == []
    rows[0]['ward_no'] = rows[0]['ward_key'] = '2'
    bad, = b.recheck_containment(rows, wards)
    assert bad['osm_id'] == 1 and bad['problem'] == 'point not in assigned ward'


def row(name, ward, city='Lucknow', layer='wards_lucknow', osm_id=1):
    return {'name': name, 'alt_names': [], 'city': city, 'ward_layer': layer, 'ward_no': ward, 'osm_id': osm_id,
            'osm_type': 'node'}


def test_a_name_twice_in_a_city_in_different_wards_is_ambiguous_but_once_per_ward_is_not():
    rows = [row('Ramganj', '10', osm_id=1), row('Ram Ganj', '12', osm_id=2), row('Chowk', '3', osm_id=3),
            row('Chowk', '3', osm_id=4), row('Ramganj', '10', city='Jaipur', layer='wards_jaipur', osm_id=5)]
    dup, = b.duplicate_names(rows)
    assert (dup['city'], dup['key'], dup['wards']) == ('Lucknow', 'ramganj', ['10', '12'])


def test_only_the_city_s_current_map_counts_for_ambiguity():
    rows = [row('Koramangala', '151', 'Bengaluru', 'wards_bengaluru_gba', 1),
            row('Koramangala', '68', 'Bengaluru', 'wards_bengaluru_bbmp_2022', 1)]
    assert b.duplicate_names(rows, current={'Bengaluru': 'wards_bengaluru_gba'}) == []


def test_a_neighbourhood_named_like_a_ward_is_reported_same_ward_or_other_ward():
    ward_names = {'layers': [['wards_lucknow', 'Lucknow', 111, '']],
                  'wards': [[0, '59', 'Hussainabad'], [0, '20', 'Ramganj']]}
    rows = [row('Husainabad', '59', osm_id=1), row('Ramganj', '30', osm_id=2), row('Chowk', '3', osm_id=3)]
    hits = {h['name']: h for h in b.ward_name_collisions(rows, ward_names)}
    assert sorted(hits) == ['Husainabad', 'Ramganj']
    assert hits['Husainabad']['same_ward'] is True
    assert hits['Ramganj']['same_ward'] is False and hits['Ramganj']['ward_named'] == '20'


def test_the_review_sample_is_fixed_for_the_same_rows_and_spread_over_cities():
    rows = [row(f'Place {i}', '1', city=f'City {i % 5}', osm_id=i) for i in range(400)]
    s1, s2 = b.review_sample(rows, 50), b.review_sample(list(reversed(rows)), 50)
    assert [r['osm_id'] for r in s1] == [r['osm_id'] for r in s2] and len(s1) == 50
    assert len({r['city'] for r in s1}) == 5


def test_a_sampled_name_agrees_with_overture_when_a_division_of_the_same_key_is_near():
    sample = [dict(row('Aminabad', '1', osm_id=1), lon=80.92, lat=26.85, wikidata='Q42'),
              dict(row('Nowhere', '1', osm_id=2), lon=80.92, lat=26.85, wikidata='')]
    overture = [{'name': 'Aminabad', 'lon': 80.925, 'lat': 26.851, 'id': 'ov1'},
                {'name': 'Nowhere', 'lon': 81.5, 'lat': 26.85, 'id': 'ov2'}]          # 58 km away
    r = {x['osm_id']: x for x in b.review_against_overture(sample, overture)}
    assert r[1]['overture'] == 'same name within 1.5 km' and r[1]['overture_id'] == 'ov1' and r[1]['wikidata'] == 'Q42'
    assert r[2]['overture'] == 'no division of this name nearby'


# ── Dataset A: official ward names ──────────────────────────────────────────

def official_rows(*pairs):
    return [{'ward_no': n, 'name': name, 'name_local': '', 'areas_described': '', 'source_id': 's1', 'locator': ''}
            for n, name in pairs]


def test_official_names_that_agree_in_both_passes_and_fit_the_map_are_accepted():
    p1 = official_rows(('1', 'Gandhi Nagar'), ('2', 'Shastri Nagar'))
    p2 = official_rows(('1', 'Gandhi Nagar'), ('2', 'Shastri  Nagar'))
    names, issues = b.check_official('wards_x', ['1', '2'], p1, p2, official_count=2)
    assert names == [{'ward_no': '1', 'name': 'Gandhi Nagar', 'name_local': '', 'source_id': 's1', 'name_checked': True,
                      'part_of': ''},
                     {'ward_no': '2', 'name': 'Shastri Nagar', 'name_local': '', 'source_id': 's1', 'name_checked': True,
                      'part_of': ''}]
    assert issues == []


def test_every_official_disagreement_is_an_issue_and_never_resolved():
    p1 = official_rows(('1', 'Gandhi Nagar'), ('2', 'Shastri Nagar'), ('2', 'Nehru Nagar'), ('9', 'Lost Ward'),
                       ('3', 'Kamla Nagar'))
    p2 = official_rows(('1', 'Gandhi Nagar'), ('2', 'Shastri Nagar'), ('3', 'Kamala Nagar Extn'))
    names, issues = b.check_official('wards_x', ['1', '2', '3', '4'], p1, p2, official_count=5)
    assert [n['ward_no'] for n in names] == ['1']
    kinds = sorted((i['ward_no'], i['kind']) for i in issues)
    assert kinds == [('', 'count differs from map'), ('', 'count differs from official count'),
                     ('2', 'more than one name'), ('3', 'passes disagree'), ('4', 'no official name'),
                     ('9', 'not a ward on the map')]


def test_passes_are_compared_field_by_field_and_a_name_read_once_is_flagged():
    p1 = [{'ward_no': '1', 'name': 'Navi Sangvi', 'name_local': 'नवी सांगवी', 'source_id': 's1'},
          {'ward_no': '2', 'name': 'Nehru Nagar', 'name_local': 'नेहरुनगर', 'source_id': 's1'}]
    p2 = [{'ward_no': '1', 'name': '', 'name_local': 'नवी सांगवी', 'source_id': 's3'},
          {'ward_no': '2', 'name': '', 'name_local': 'नेहरूनगर', 'source_id': 's3'}]
    names, issues = b.check_official('wards_x', ['1', '2'], p1, p2, official_count=2)
    assert [(n['ward_no'], n['name'], n['name_checked']) for n in names] == [('1', 'Navi Sangvi', False)]
    kinds = sorted((i['ward_no'], i['kind']) for i in issues)
    assert kinds == [('1', 'name read in one pass only'), ('2', 'passes disagree')]


def test_local_script_passes_agree_through_joiners_spaces_and_punctuation_but_not_spelling():
    assert b.local_key('चर्‍होली') == b.local_key('चर्होली')
    assert b.local_key('कै. मधुकर पवळे') == b.local_key('कै.मधुकर पवळे')
    assert b.local_key('तापकीरनगर श्रीनगर') == b.local_key('तापकीरनगर-श्रीनगर')
    assert b.local_key('नेहरुनगर') != b.local_key('नेहरूनगर')


def test_passes_that_differ_only_in_spacing_are_accepted_and_the_difference_logged():
    p1 = official_rows(('1', 'Kausa Stadium,STP'))
    p2 = official_rows(('1', 'Kausa Stadium, STP'))
    names, issues = b.check_official('wards_x', ['1'], p1, p2, official_count=1)
    assert [n['name'] for n in names] == ['Kausa Stadium,STP']
    assert [i['kind'] for i in issues] == ['passes differ in spacing or punctuation only']


def test_a_map_ward_drawn_in_parts_takes_its_ward_s_name_and_says_so():
    p = official_rows(('58', 'Navi Sangvi'), ('59', 'Pimple Gurav'))
    names, issues = b.check_official('wards_x', ['58_1', '58_2', '59'], p, p, official_count=2)
    assert [(n['ward_no'], n['name'], n['part_of']) for n in names] == [
        ('58_1', 'Navi Sangvi', '58'), ('58_2', 'Navi Sangvi', '58'), ('59', 'Pimple Gurav', '')]
    assert [(i['ward_no'], i['kind']) for i in issues] == [('58', 'map draws this ward in parts')]


def test_a_ward_name_is_plausible_when_an_osm_place_of_the_same_key_sits_in_or_near_the_ward():
    near = {'1': {'gandhinagar', 'civillines'}, '2': {'chowk'}}
    assert b.name_plausible('Gandhi Nagar', near['1']) is True
    assert b.name_plausible('Civil Lines - Gandhi Nagar', near['1']) is True     # any part of a joined name
    assert b.name_plausible('Gandhi Nagar', near['2']) is False


# ── the update path: versions, hashes, idempotent outputs ────────────────────

REC = {'as_of': '2026-11-27', 'md5': 'abc', 'url': 'u'}


def test_a_city_cut_from_the_same_extract_and_box_is_not_cut_again(tmp_path):
    dest = tmp_path / 'lucknow.json'
    dest.write_text(json.dumps({'extract': REC, 'bbox': [1, 2, 3, 4], 'elements': []}))
    assert b.city_answer(dest, REC, (1, 2, 3, 4), lambda: pytest.fail('cut the city again')) == 'cached'


def test_a_city_records_its_extract_and_box_and_is_written_whole(tmp_path):
    dest = tmp_path / 'lucknow.json'
    assert b.city_answer(dest, REC, (1, 2, 3, 4), lambda: [{'type': 'node'}]) == '1 elements'
    saved = json.loads(dest.read_text())
    assert saved['extract'] == REC and saved['bbox'] == [1, 2, 3, 4] and saved['elements'] == [{'type': 'node'}]
    assert not list(tmp_path.glob('*.part*'))


def test_a_newer_extract_or_a_changed_box_cuts_the_city_again(tmp_path):
    dest = tmp_path / 'lucknow.json'
    dest.write_text(json.dumps({'extract': REC, 'bbox': [1, 2, 3, 4], 'elements': []}))
    assert b.city_answer(dest, {**REC, 'md5': 'new'}, (1, 2, 3, 4), lambda: []) == '0 elements'
    assert b.city_answer(dest, {**REC, 'md5': 'new'}, (1, 2, 3, 5), lambda: []) == '0 elements'


def test_outputs_are_written_only_when_their_bytes_change(tmp_path):
    rows = [{'b': 2, 'a': 1}]
    assert b.write_rows_json(tmp_path / 'x.json', rows) is True
    assert b.write_rows_json(tmp_path / 'x.json', [{'a': 1, 'b': 2}]) is False


def test_the_manifest_records_each_input_s_version_and_hash(tmp_path):
    f = tmp_path / 'osm' / 'Lucknow.json'
    f.parent.mkdir()
    f.write_text(json.dumps({'query': 'q', 'osm_base': '2026-12-08T10:00:00Z', 'elements': []}))
    entry = b.input_entry('overpass', f, version='2026-12-08T10:00:00Z', city='Lucknow')
    assert entry['kind'] == 'overpass' and entry['version'] == '2026-12-08T10:00:00Z'
    assert len(entry['sha256']) == 64 and entry['city'] == 'Lucknow'


def test_the_compact_search_file_keeps_one_entry_per_name_and_ward(tmp_path):
    rows = [dict(row('Ramganj', '10', osm_id=1), spans_wards=False, alt_names=['Ramgunj']),
            dict(row('Ramganj', '10', osm_id=2), spans_wards=False, alt_names=[]),
            dict(row('রাজারহাট', '5', osm_id=3), spans_wards=False),
            dict(row('Koramangala', '68', 'Bengaluru', 'wards_bengaluru_bbmp_2022', 4), spans_wards=True)]
    idx = b.search_file(rows, current={'Lucknow': 'wards_lucknow', 'Bengaluru': 'wards_bengaluru_gba'})
    assert idx['licence'] == 'ODbL-1.0' and 'OpenStreetMap contributors' in idx['credit']
    assert idx['layers'] == ['wards_lucknow']
    assert idx['names'] == [['Ramganj', 0, '10', 0, ['Ramgunj']]]


def test_a_ring_left_open_is_closed_and_a_closed_one_is_left_alone():
    assert b.close_rings('POLYGON Z ((0 0 0, 1 0 0, 1 1 0))') == 'POLYGON Z ((0 0 0, 1 0 0, 1 1 0, 0 0 0))'
    assert b.close_rings('POLYGON ((0 0, 1 0, 1 1, 0 0))') == 'POLYGON ((0 0, 1 0, 1 1, 0 0))'


def test_a_local_copy_is_used_only_when_no_other_layer_shares_its_file_name(tmp_path, monkeypatch):
    (tmp_path / 'wards_hyderabad.parquet').write_bytes(b'x')
    (tmp_path / 'wards_lucknow.parquet').write_bytes(b'x')
    monkeypatch.setenv('GEODATA_SOURCES', str(tmp_path))
    monkeypatch.setattr(b.pipeline, 'find_parquet', lambda layer: None)
    downloads = []
    monkeypatch.setattr(b.pipeline, 'download', lambda url, dest: downloads.append(url))
    monkeypatch.setattr(b, 'DATA', tmp_path / 'data')
    cat = {'wards_hyderabad': {'parquet': {'url': 'https://x/ghmc/wards_hyderabad.parquet'}},
           'wards_hyderabad_osm': {'parquet': {'url': 'https://x/osm/wards_hyderabad.96248f7d.parquet'}},
           'wards_lucknow': {'parquet': {'url': 'https://x/l/wards_lucknow.a8990615.parquet'}}}
    assert b.ward_parquet(cat['wards_lucknow'], cat) == tmp_path / 'wards_lucknow.parquet'
    b.ward_parquet(cat['wards_hyderabad'], cat)
    assert downloads == ['https://x/ghmc/wards_hyderabad.parquet']


# ── official names and localities merged into the ward-index sidecars ───────

def test_a_locality_list_splits_on_commas_or_semicolons_and_and_but_not_inside_brackets():
    assert b.split_localities('16, 17 and 22', 'Sector ') == ['Sector 16', 'Sector 17', 'Sector 22']
    assert b.split_localities('25, (Aman, Chaman & Ambedkar Colony), 38 (West)', 'Sector ') == [
        'Sector 25', 'Aman, Chaman & Ambedkar Colony', 'Sector 38 (West)']
    assert b.split_localities('Part of Sodilapur; Dahan Garigaon; ; Itabhata ( Part of Itanagar)') == [
        'Sodilapur (part)', 'Dahan Garigaon', 'Itabhata ( Part of Itanagar)']
    # a name the source repeats ("SECTOR 40, Sector 40") is listed once; a bare number stays without a prefix
    assert b.split_localities('SECTOR 40, Sector 40, Kanhai, Kanhai Village.') == ['SECTOR 40', 'Kanhai', 'Kanhai Village']
    assert b.split_localities('12, Kajheri') == ['12', 'Kajheri']
    assert b.split_localities('') == []


def official(**over):
    return {'credit': 'Some Corporation, 2015 ward formation', 'lang': 'mr', **over}


def test_official_names_fill_a_number_only_sidecar_matched_by_ward_number():
    side = {'id': 'wards_x', 'place': 'X', 'nameLabel': None, 'rows': [
        {'no': '1', 'name': '', 'areas': ['Osm Place']}, {'no': '2', 'name': ''}, {'no': '9001', 'name': ''}]}
    names = {'1': {'name': 'Umbarde, Wadeghar,', 'name_local': 'उंबर्डे', 'localities': ''},
             '2': {'name': '', 'name_local': 'भोपर- संदप', 'localities': ''},
             '7': {'name': 'Not On The Map', 'name_local': '', 'localities': ''}}
    out = b.merge_official(side, names, official())
    r1, r2, r3 = out['rows']
    assert r1 == {'no': '1', 'name': 'Umbarde, Wadeghar', 'nameLocal': 'उंबर्डे', 'areas': ['Osm Place']}
    assert r2 == {'no': '2', 'name': '', 'nameLocal': 'भोपर- संदप'}       # Marathi only: no romanisation invented
    assert r3 == {'no': '9001', 'name': ''}
    assert out['nameLabel'] == 'Name' and out['nameLocalLang'] == 'mr'
    assert out['namesSource'] == {'what': 'Ward names', 'credit': 'Some Corporation, 2015 ward formation',
                                  'licence': 'CC-BY-4.0'}
    assert b.merge_official(out, names, official()) == out                  # idempotent
    assert side['rows'][0] == {'no': '1', 'name': '', 'areas': ['Osm Place']}   # the input is left as it was


def test_localities_are_listed_and_credited_and_a_name_that_is_only_the_ward_code_is_left_out():
    side = {'id': 'wards_m', 'place': 'M', 'nameLabel': None,
            'rows': [{'no': 'A', 'name': ''}, {'no': 'L', 'name': ''}, {'no': 'F/N', 'name': ''}]}
    names = {'A': {'name': 'Ward A', 'name_local': '', 'localities': ''},
             'L': {'name': 'Ward L', 'name_local': '', 'localities': 'Kurla, Chandivali, part of Powai'},
             'F/N': {'name': 'Ward F North', 'name_local': '', 'localities': ''}}
    out = b.merge_official(side, names, {'credit': 'BMC'})
    assert [r['name'] for r in out['rows']] == ['', '', 'Ward F North']
    assert out['rows'][1]['localities'] == ['Kurla', 'Chandivali', 'Powai (part)']
    assert out['namesSource']['what'] == 'Ward names and localities'
    assert 'nameLocalLang' not in out
    only_places = b.merge_official({**side, 'rows': [{'no': 'L', 'name': ''}]}, names, {'credit': 'BMC'})
    assert only_places['namesSource']['what'] == 'Localities' and only_places['nameLabel'] is None


def test_a_layer_with_its_own_names_is_never_overwritten():
    side = {'id': 'wards_l', 'place': 'L', 'nameLabel': 'Area', 'rows': [{'no': '59', 'name': 'Hussainabad'}]}
    assert b.merge_official(side, {'59': {'name': 'Other', 'name_local': '', 'localities': 'A, B'}},
                            official()) == side


def test_the_names_file_rows_are_read_per_layer(tmp_path):
    f = tmp_path / 'names.csv'
    f.write_text('layer_id,city,ward_no,name,name_local,source_id,name_checked,part_of,osm_plausible\n'
                 'wards_t,T,1,"Ovala, Kavesar",,s1,True,,True\n'
                 'wards_p,P,58_1,Navi Sangvi,नवी सांगवी,s1;s2,False,58,False\n', encoding='utf-8')
    assert b.official_rows(f, 'wards_p') == {'58_1': {'name': 'Navi Sangvi', 'name_local': 'नवी सांगवी',
                                                      'localities': ''}}


def test_the_sidecar_step_merges_writes_once_and_records_its_sources(tmp_path, monkeypatch):
    data, idx = tmp_path / 'data', tmp_path / 'ward-index'
    (data / 'c' / 'raw').mkdir(parents=True)
    idx.mkdir()
    (data / 'c' / 'names.csv').write_text('layer_id,ward_no,name,name_local,localities\nwards_c,3,,,"16, 17 and 22"\n',
                                          encoding='utf-8')
    (data / 'c' / 'raw' / 'report.pdf').write_bytes(b'pdf')
    (idx / 'wards_c.json').write_text(json.dumps({'id': 'wards_c', 'place': 'C', 'nameLabel': None,
                                                  'rows': [{'no': '3', 'name': ''}]}))
    cfg = {'licence': 'CC-BY-4.0', 'source_check': {'method': 'manual'}, 'refresh': {'class': 'frozen'},
           'layers': {'wards_c': {'file': 'c/names.csv', 'credit': 'C Administration', 'bare_number': 'Sector ',
                                  'sources': [{'url': 'https://c.gov.in/r.pdf', 'date': '2006-10-25',
                                               'file': 'c/raw/report.pdf'}]},
                      'wards_absent': {'file': 'none.csv', 'credit': 'x', 'sources': []}}}
    monkeypatch.setattr(b, 'DATA', data)
    monkeypatch.setattr(b, 'WARD_INDEX', idx)
    manifest = tmp_path / 'manifest.json'
    assert b.step_sidecars(cfg, manifest) == ['wards_c']
    side = json.loads((idx / 'wards_c.json').read_text())
    assert side['rows'][0]['localities'] == ['Sector 16', 'Sector 17', 'Sector 22']
    m = json.loads(manifest.read_text())['layers']['wards_c']
    assert m['sources'] == [{'url': 'https://c.gov.in/r.pdf', 'date': '2006-10-25', 'file': 'c/raw/report.pdf',
                             'sha256': hashlib.sha256(b'pdf').hexdigest()}]
    assert m['names_file']['sha256'] == b.sha256(data / 'c' / 'names.csv')
    assert m['source_check'] == {'method': 'manual'} and m['refresh'] == {'class': 'frozen'}
    stamps = [p.stat().st_mtime_ns for p in (idx / 'wards_c.json', manifest)]
    assert b.step_sidecars(cfg, manifest) == []                              # a second run changes nothing
    assert [p.stat().st_mtime_ns for p in (idx / 'wards_c.json', manifest)] == stamps


def test_a_rebuilt_sidecar_takes_its_official_names_when_the_names_file_is_here(tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'DATA', tmp_path)
    cfg = {'layers': {'wards_c': {'file': 'n.csv', 'credit': 'C', 'sources': []}}}
    idx = {'id': 'wards_c', 'place': 'C', 'nameLabel': None, 'rows': [{'no': '3', 'name': ''}]}
    assert b.apply_official(idx, cfg) is idx                                 # no names file: as built
    assert b.apply_official({**idx, 'id': 'wards_other'}, cfg)['id'] == 'wards_other'
    (tmp_path / 'n.csv').write_text('layer_id,ward_no,name\nwards_c,3,Kolshet\n', encoding='utf-8')
    assert b.apply_official(idx, cfg)['rows'] == [{'no': '3', 'name': 'Kolshet'}]


def test_the_repo_config_names_a_credit_and_sources_for_every_layer():
    cfg = json.loads((ROOT / 'scripts' / 'ward_official_names.json').read_text())
    assert cfg['refresh']['class'] == 'frozen' and cfg['source_check']['method'] == 'manual'
    for lid, c in cfg['layers'].items():
        assert lid.startswith('wards_') and c['credit'] and '—' not in c['credit']
        assert c['sources'] and all(s['url'].startswith('https://') and s['date'] for s in c['sources'])
