"""Tests for scripts/bake_livingatlas_wards.py (no network).

The layer holds the Living Atlas ward maps of the towns no other ward map we publish has (Agartala, Aizawl,
Imphal...): a town another map already holds stays out, so the search never answers a town twice.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_livingatlas_wards.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_livingatlas_wards as b  # noqa: E402


def test_a_town_another_map_holds_stays_out():
    cover = {'Agartala Ward Boundary': (102, 0), 'PortBlair Ward Boundary': (24, 1), 'Pali Ward Boundary': (65, 50),
             'Greater Mumbai Wards': (227, 227)}
    assert b.new_towns(cover) == ['Agartala Ward Boundary', 'PortBlair Ward Boundary']


def test_the_share_that_counts_as_held_is_the_constant():
    n = 100
    held = int(b.HELD_SHARE * n)
    assert b.new_towns({'a': (n, held - 1)}) == ['a']
    assert b.new_towns({'a': (n, held)}) == []


def test_the_maps_compared_are_every_other_ward_map():
    catalog = {'layers': [{'id': 'sbm_wards', 'category': 'city-wards'}, {'id': 'wards_vizag', 'category': 'city-wards'},
                          {'id': 'electoral_wards_mumbai_2017', 'category': 'city-wards'},
                          {'id': b.LAYER_ID, 'category': 'city-wards'}, {'id': 'lgd_districts', 'category': 'boundaries'},
                          {'id': 'bda_jurisdiction', 'category': 'city-wards'}, {'id': 'zones_pune', 'category': 'city-wards'}]}
    assert b.other_ward_maps(catalog) == ['sbm_wards', 'wards_vizag', 'electoral_wards_mumbai_2017']  # not a zone or authority


def test_the_catalog_entry_credits_esri_india_and_the_compiler():
    summ = {'rows': 973, 'towns': {'Agartala': ['Tripura', 102]}, 'source_towns': 154,
            'names': {'parquet': 'x.1.parquet', 'pmtiles': 'x.1.pmtiles'},
            'sizes': {'parquet': 1, 'pmtiles': 2},
            'pull': {'pulled_at': '2026-12-20T00:00:00+00:00', 'sha256': 'ab' * 32, 'updated_at': '2026-03-09T00:37:20Z',
                     'size': 12147260}}
    e = b.catalog_entry(summ, {}, 'https://data.example')
    assert e['category'] == 'city-wards' and e['licence'] == 'CC0-1.0' and e['provenance'] == 'curated'
    assert e['attribution']['primary']['name'].startswith('Esri India')
    assert 'ramSeraph' in e['attribution']['publisher']['name']
    assert e['parquet']['url'] == 'https://data.example/boundaries/livingatlas-wards/x.1.parquet'
    assert e['fetched_at'] == '2026-12-20T00:00:00+00:00'
    assert e['source_check']['fingerprint'] == 'updated_at=2026-03-09T00:37:20Z size=12147260'
    assert 'Agartala' in e['tags'] and 'Agartala' in e['notes'] and '154 towns' in e['notes']
    assert '\u2014' not in e['notes'] + b.description()
