"""Tests for bake_place_index.py: one file from many layers, districts before villages, extents from tile headers."""
import gzip
import json
import struct

import pytest

import bake_place_index as p


def test_tiers_name_layers_that_can_be_searched_and_no_shops():
    specs = json.loads(p.names.SPEC.read_text())
    ids = [lid for tiers in p.TIERS.values() for lid, _, _ in tiers]
    assert len(ids) == len(set(ids)) and all(i == 'towns' or 'name' in specs[i] for i in ids)
    assert not any('overture' in i for i in ids)        # shops and people's names are not places to look up


def test_a_town_of_two_ward_maps_is_one_place():
    rows = p.town_rows()
    keys = [(r['name'].lower(), r['state']) for r in rows]
    assert len(keys) == len(set(keys)) > 3000


def test_entries_of_many_layers_merge_by_key_with_the_bigger_place_first(tmp_path):
    a = list(p.tier_entries(0, [['goa', 0, 'Goa', '', 73.7, 14.9, 74.3, 15.8]]))
    b = list(p.tier_entries(3, [['goa', 0, 'Goa', 'Kendrapara, Odisha', 86, 20], ['goal', 1, 'Old Goal', 'X', 87, 21]]))
    out = tmp_path / 'x.idx'
    m = p.names.pack(p.heapq.merge(b, a, key=lambda r: (r[0], r[1])), out)
    data = out.read_bytes()
    rows = json.loads(gzip.decompress(data[:m['dir'][0]]))
    assert [(r[0], r[1]) for r in rows] == [('goa', 0), ('goa', 30), ('goal', 31)]


def test_extent_is_read_from_the_tile_header(monkeypatch):
    head = b'PMTiles\x03' + b'\0' * 94 + struct.pack('<4i', 737000000, 149000000, 743000000, 158000000) + b'\0' * 9
    assert len(head) == 127

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return head
    monkeypatch.setattr(p.urllib.request, 'urlopen', lambda *a, **k: Answer())
    assert p.tile_extent('https://x/y.pmtiles') == [73.7, 14.9, 74.3, 15.8]
    head = b'<html>'
    monkeypatch.setattr(p.pipeline, 'with_retries', lambda f: f())
    with pytest.raises(ValueError, match='not a PMTiles'):
        p.tile_extent('https://x/y.pmtiles')
