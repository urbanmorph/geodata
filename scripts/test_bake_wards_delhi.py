"""wards_delhi from Geospatial Delhi Ltd: the 250 MCD wards of the 2022 delimitation as GSDL publishes them, plus
NDMC and Delhi Cantonment as single areas (GSDL publishes no current charges or cantonment wards).

Run: PYTHONPATH=scripts PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_wards_delhi.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_wards_delhi as b  # noqa: E402

SQ = [[[77.0, 28.6, 0, None], [77.01, 28.6, 0, None], [77.01, 28.61, 0, None], [77.0, 28.6, 0, None]]]


def ward(no, name='W', zone='West Zone'):
    return {'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': SQ},
            'properties': {'OBJECTID': no, 'AC_No': 28, 'AC_Name': 'HARI NAGAR', 'Ward_No': no, 'WardName': name,
                           'TotalPop': 100, 'SC_Pop': 5, 'Zone2022': zone, 'Dist_Name': ''}}


def zone(name):
    return {'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': SQ},
            'properties': {'OBJECTID': 1, 'LB': name, 'Zone_2022': name}}


ALL = [ward(n) for n in range(1, 251)]
ZONES = [zone('WEST'), zone('NEW DELHI'), zone('DELHI CANTT')]


def test_the_wards_are_kept_as_published_with_the_local_body_added():
    f = b.layer_features(ALL, ZONES)[0]
    assert {k: f['properties'][k] for k in ('Ward_No', 'WardName', 'AC_Name', 'Zone2022', 'TotalPop')} == {
        'Ward_No': 1, 'WardName': 'W', 'AC_Name': 'HARI NAGAR', 'Zone2022': 'West Zone', 'TotalPop': 100}
    assert f['properties']['local_body'] == 'Municipal Corporation of Delhi'


def test_ndmc_and_the_cantonment_follow_as_single_areas_named_for_their_body():
    fs = b.layer_features(ALL, ZONES)
    assert len(fs) == 252
    extra = {f['properties']['local_body']: f['properties'] for f in fs[250:]}
    assert set(extra) == {'New Delhi Municipal Council', 'Delhi Cantonment Board'}
    assert all(p['Ward_No'] is None and p['WardName'] is None for p in extra.values())
    assert extra['New Delhi Municipal Council']['Zone2022'] == 'NEW DELHI'


def test_coordinates_lose_the_z_and_m_values_only():
    g = b.layer_features(ALL, ZONES)[0]['geometry']
    assert g['coordinates'][0][0] == [77.0, 28.6] and g['type'] == 'Polygon'


@pytest.mark.parametrize('wards, msg', [
    (ALL[:-1], '249'),
    (ALL[:-1] + [ward(1)], 'twice'),
])
def test_anything_but_wards_1_to_250_once_each_is_refused(wards, msg):
    with pytest.raises(ValueError, match=msg):
        b.layer_features(wards, ZONES)


def test_a_missing_ndmc_or_cantonment_area_is_refused():
    with pytest.raises(ValueError, match='DELHI CANTT'):
        b.layer_features(ALL, ZONES[:2])


def test_the_entry_credits_gsdl_under_cc_by_and_says_what_changed():
    prev = {'id': 'wards_delhi', 'level': 'wards_delhi', 'category': 'city-wards', 'provenance': 'curated',
            'refresh': {'class': 'regular'}, 'licence': 'CC-BY-SA-2.5-IN', 'rows': 290,
            'parquet': {'url': 'x', 'upstream_url': 'y', 'bytes': 1}}
    s = {'rows': 252, 'names': {f: f'wards_delhi.abcd1234.{e}' for f, e in b.EXT.items()},
         'sizes': {f: 1 for f in b.EXT}, 'fetched_at': '2026-12-06T16:00:00+00:00'}
    e = b.catalog_entry(prev, s)
    assert e['licence'] == 'CC-BY-4.0' and e['rows'] == 252 and e['source'] == 'GSDL'
    assert 'Geospatial Delhi' in e['attribution']['primary']['name'] and 'gsdl.org.in' in e['attribution']['primary']['url']
    assert 'upstream_url' not in str(e) and e['refresh'] == {'class': 'regular'}
    n = e['notes']
    assert '250' in n and '2022' in n and 'NDMC' in n and 'Cantonment' in n and '—' not in n


def test_the_level_says_250_mcd_wards_of_2022_and_credits_gsdl():
    m = b.level_meta()
    assert '250' in m['seo_title'] and '2022' in m['seo_title'] and '290' not in str(m)
    assert m['source_org'].startswith('Geospatial Delhi') and 'gsdl.org.in' in m['source_url']
    assert len(m['seo_description']) <= 158 and '—' not in str(m)
