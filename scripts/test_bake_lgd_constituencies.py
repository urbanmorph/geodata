"""Tests for bake_lgd_constituencies.py: the pure steps (the geometry ones run in the bake and are checked there)."""
from __future__ import annotations

import gzip

import pytest

import bake_lgd_constituencies as b


def test_eci_results_map_js_is_read_gzipped_or_plain():
    js = 'var json_All_AC = {"type":"FeatureCollection","features":[]};\n'
    assert b.eci_js_text(_write(js.encode())) == '{"type":"FeatureCollection","features":[]}'
    assert b.eci_js_text(_write(gzip.compress(js.encode()))) == '{"type":"FeatureCollection","features":[]}'


def _write(data: bytes):
    import tempfile
    from pathlib import Path
    p = Path(tempfile.mkdtemp()) / 'S12.js'
    p.write_bytes(data)
    return p


def test_seat_counts_must_match_each_state_and_be_distinct_numbers():
    rows = [{'st_name': 'ASSAM', 'ac_no': i, 'is_seat': True} for i in range(1, 127)]
    rows.append({'st_name': 'ASSAM', 'ac_no': 0, 'is_seat': False})
    assert b.check_seats(rows, 'ac_no', {'ASSAM': 126}) == {'ASSAM': 126}
    rows[5]['ac_no'] = 7                                   # two shapes numbered 7, none numbered 6
    with pytest.raises(ValueError, match='ASSAM'):
        b.check_seats(rows, 'ac_no', {'ASSAM': 126})


def test_notes_name_every_correction_and_keep_the_house_style():
    s = {'not_seats': 28, 'seats': {'ASSAM': 14, 'X': 529}}
    for lid in b.LAYERS:
        text = b.notes(lid, s)
        assert '—' not in text and 'catalog' not in text.lower()
    ac = b.notes('lgd_assembly', s)
    for word in ('Telangana', 'Assam', '2023', 'Jammu and Kashmir', '2022', 'Indore', 'Gingee', 'Ellisbridge', '28 shapes'):
        assert word in ac
    assert '543 seats' in b.notes('lgd_parliament', s)


def test_every_source_is_pinned_by_sha256():
    assert all(sha and len(sha) == 64 for _, sha in b.SOURCES.values())
