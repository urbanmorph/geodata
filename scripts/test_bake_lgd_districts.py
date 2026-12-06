"""lgd_districts from NIC Bharatmaps' current district map (the map LGD's own GIS view draws): rows as NIC
publishes them, plus a row without geometry for each LGD district NIC does not draw yet.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_lgd_districts.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_lgd_districts as b  # noqa: E402

SQUARE = {'type': 'Polygon', 'coordinates': [[[77, 28], [77.1, 28], [77.1, 28.1], [77, 28.1], [77, 28]]]}


def nic(code, name, state=37, stname='Ladakh', **kw):
    props = {'OBJECTID': code, 'dtname': name, 'stname': stname, 'stcode11': '38', 'dtcode11': '003',
             'year_stat': '2011_c', 'dist_lgd': code, 'state_lgd': state, 'remarks': ' ', **kw}
    return {'type': 'Feature', 'properties': props, 'geometry': SQUARE}


def lgd(code, name, state='37', state_name='Ladakh'):
    return {'district_code': str(code), 'district_name': name, 'state_code': state, 'state_name': state_name}


# ── rows ─────────────────────────────────────────────────────────────────────

def test_nic_features_are_kept_as_nic_publishes_them():
    rows = b.layer_features([nic(9, 'Leh Ladakh', New_Name='Leh Ladakh', mached='-1')], [lgd(9, 'Leh Ladakh')])
    assert len(rows) == 1
    p = rows[0]['properties']
    assert {k: p[k] for k in ('dtname', 'dist_lgd', 'year_stat', 'remarks', 'New_Name', 'mached')} == {
        'dtname': 'Leh Ladakh', 'dist_lgd': 9, 'year_stat': '2011_c', 'remarks': ' ', 'New_Name': 'Leh Ladakh',
        'mached': '-1'}
    assert p['note'] is None and rows[0]['geometry'] == SQUARE


def test_an_lgd_district_nic_does_not_draw_is_a_row_without_geometry_that_says_why():
    rows = b.layer_features([nic(9, 'Leh Ladakh')], [lgd(9, 'Leh Ladakh'), lgd(799, 'Nubra')])
    nubra = next(r for r in rows if r['properties']['dist_lgd'] == 799)
    assert nubra['geometry'] is None
    p = nubra['properties']
    assert (p['dtname'], p['state_lgd'], p['stname'], p['stcode11']) == ('Nubra', 37, 'Ladakh', '38')
    assert p['OBJECTID'] is None and p['dtcode11'] is None and p['year_stat'] is None
    assert 'not drawn' in p['note'] and 'NIC' in p['note']


def test_the_missing_rows_follow_nic_and_keep_lgd_order():
    rows = b.layer_features([nic(9, 'Leh Ladakh')], [lgd(802, 'Sankoo'), lgd(9, 'Leh Ladakh'), lgd(797, 'Sham')])
    assert [r['properties']['dist_lgd'] for r in rows] == [9, 797, 802]


def test_areas_nic_draws_without_an_lgd_district_stay_as_published():
    # NIC draws two areas with dist_lgd 0 (Mirpur, Muzaffarabad); the layer shows what the source publishes
    rows = b.layer_features([nic(0, 'Mirpur', state=1, stname='Jammu & Kashmir'), nic(9, 'Leh Ladakh')],
                            [lgd(9, 'Leh Ladakh')])
    assert [r['properties']['dtname'] for r in rows] == ['Mirpur', 'Leh Ladakh']


def test_a_district_nic_draws_twice_is_refused():
    with pytest.raises(ValueError, match='twice'):
        b.layer_features([nic(9, 'Leh Ladakh'), nic(9, 'Leh')], [lgd(9, 'Leh Ladakh')])


def test_a_district_nic_draws_that_lgd_does_not_list_is_refused():
    with pytest.raises(ValueError, match='not in LGD'):
        b.layer_features([nic(9, 'Leh Ladakh'), nic(5, 'Gone')], [lgd(9, 'Leh Ladakh')])


# ── fetching ─────────────────────────────────────────────────────────────────

def test_pages_cover_every_object_id_in_order():
    assert b.pages(list(range(1, 46)), 20) == [list(range(1, 21)), list(range(21, 41)), list(range(41, 46))]


def test_a_page_is_cached_and_not_fetched_again(tmp_path):
    calls = []

    def get(params):
        calls.append(params)
        ids = [int(x) for x in params['objectIds'].split(',')]
        return {'type': 'FeatureCollection', 'features': [nic(i, f'd{i}') for i in ids]}

    b.fetch_pages(tmp_path, [1, 2, 3], get, step=2, pause=0)
    b.fetch_pages(tmp_path, [1, 2, 3], get, step=2, pause=0)
    assert len(calls) == 2
    assert [f['properties']['dist_lgd'] for f in b.read_pages(tmp_path)] == [1, 2, 3]


def test_a_short_page_is_not_saved(tmp_path):
    def get(params):
        return {'type': 'FeatureCollection', 'features': [nic(1, 'd1')]}

    with pytest.raises(RuntimeError, match='1 of 2'):
        b.fetch_pages(tmp_path, [1, 2], get, step=2, pause=0)
    assert not list(tmp_path.glob('page_*.geojson'))


# ── catalog entry ────────────────────────────────────────────────────────────

PREV = {'id': 'lgd_districts', 'level': 'district', 'source': 'LGD', 'rows': 785,
        'parquet': {'url': 'https://data.bharatlas.com/admin/districts/LGD_Districts.f7cd82af.parquet',
                    'upstream_url': 'https://github.com/x', 'bytes': 1},
        'licence': 'CC0-1.0', 'category': 'boundaries', 'provenance': 'curated', 'fetched_at': '2026-05-19',
        'notes': 'old', 'tags': ['district'], 'refresh': {'class': 'slow'},
        'source_check': {'method': 'github_release', 'url': 'https://github.com/x'}}
SUMMARY = {'rows': 792, 'drawn': 786, 'not_drawn': ['Sham', 'Nubra'], 'lgd_date': '2026-12-05',
           'fetched_on': '2026-12-06',
           'names': {f: f'LGD_Districts.abcd1234.{e}' for f, e in b.EXT.items()},
           'sizes': {f: 10 for f in b.EXT}}


def test_the_entry_names_the_new_files_and_nic_as_the_source():
    e = b.catalog_entry(PREV, SUMMARY, '2026-12-06T10:00:00+00:00')
    assert e['parquet'] == {'url': 'https://data.bharatlas.com/admin/districts/LGD_Districts.abcd1234.parquet',
                            'bytes': 10}
    assert set(b.EXT) <= set(e) and 'upstream_url' not in json.dumps(e)
    assert e['rows'] == 792 and e['fetched_at'] == '2026-12-06T10:00:00+00:00'
    assert 'mapservice.gov.in' in e['attribution']['primary']['url'] and e['attribution']['publisher'] is None
    assert e['licence'] == 'CC-BY-4.0'
    assert e['source_check']['method'] == 'manual' and 'Admin_Boundary_District' in e['source_check']['url']
    # what the layer was, kept: id, level, category, tags, refresh class
    assert (e['id'], e['level'], e['category'], e['tags'], e['refresh']) == (
        'lgd_districts', 'district', 'boundaries', ['district'], {'class': 'slow'})


def test_the_notes_say_where_the_map_comes_from_and_what_is_not_drawn():
    n = b.catalog_entry(PREV, SUMMARY, '2026-12-06T10:00:00+00:00')['notes']
    assert 'NIC Bharatmaps' in n and "LGD's own website" in n and '786' in n
    assert 'Sham, Nubra' in n and '—' not in n
    assert 'CC BY 4.0' in n and 'credit' in n and 'CC0' in n   # the licence, and what bharatlas adds is CC0
    assert 'accurately' in n   # LGD's own condition, kept in view
    assert ' rows' not in n   # the site counts features, never rows


def test_a_supporter_or_requester_credit_survives_a_rebuild():
    prev = {**PREV, 'supported_by': [{'name': 'Org A', 'until': '2027-12-31'}], 'requested_by': {'name': 'B'}}
    e = b.catalog_entry(prev, SUMMARY, '2026-12-06T10:00:00+00:00')
    assert e['supported_by'] == prev['supported_by'] and e['requested_by'] == {'name': 'B'}
