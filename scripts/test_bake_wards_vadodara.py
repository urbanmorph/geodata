"""wards_vadodara from the city's own drawing: the 19 election wards read from the line work of the Vadodara Municipal
Corporation map PDF and placed on the ground by the village boundaries the city's edge follows.

Run: PYTHONPATH=scripts PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_wards_vadodara.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_wards_vadodara as b  # noqa: E402


def grid(cols=19, rows=1, size=100):
    """Lines of a grid of cells and a WARD label in each: 19 by default."""
    lines = [LineString([(0, r * size), (cols * size, r * size)]) for r in range(rows + 1)]
    lines += [LineString([(c * size, 0), (c * size, rows * size)]) for c in range(cols + 1)]
    cells = [(c, r) for r in range(rows) for c in range(cols)]
    labels = [(f'WARD - {i + 1}', Point(c * size + 50, r * size + 50)) for i, (c, r) in enumerate(cells)]
    return lines, labels


def test_each_ward_is_the_closed_shape_its_label_stands_in():
    wards = b.wards_from_lines(*grid())
    assert sorted(wards) == list(range(1, 20))
    assert wards[7].equals(box(600, 0, 700, 100))


def test_a_missing_label_or_two_labels_in_one_shape_are_refused():
    lines, labels = grid()
    with pytest.raises(ValueError, match='not 1 to 19'):
        b.wards_from_lines(lines, labels[:-1])
    with pytest.raises(ValueError, match='same shape'):
        b.wards_from_lines(lines, labels[:-1] + [('WARD 19', Point(60, 60))])


def test_a_ward_number_drawn_twice_is_refused():
    lines, labels = grid()
    with pytest.raises(ValueError, match='twice'):
        b.wards_from_lines(lines, labels + [('WARD 3', Point(450, 50))])


def test_a_sliver_between_lines_joins_the_ward_it_borders_most_and_a_larger_leftover_is_refused():
    lines, labels = grid()
    with pytest.raises(ValueError, match='no label'):
        b.wards_from_lines(lines + [LineString([(100, 0), (110, 50), (100, 100)])], labels)
    wards = b.wards_from_lines(lines + [LineString([(100, 0), (100.5, 50), (100, 100)])], labels)
    assert sum(w.area for w in wards.values()) == pytest.approx(190000)
    assert unary_union(list(wards.values())).equals(box(0, 0, 1900, 100))


def test_the_local_grid_goes_there_and_back_and_measures_metres():
    x, y = b.to_metres(np.array([73.1, 73.3]), np.array([22.2, 22.4]))
    lon, lat = b.to_lonlat(x, y)
    assert np.allclose(lon, [73.1, 73.3], atol=1e-9) and np.allclose(lat, [22.2, 22.4], atol=1e-9)
    x, y = b.to_metres(np.array([73.2, 73.21]), np.array([22.3, 22.3]))
    assert abs((x[1] - x[0]) - 1031) < 3     # a hundredth of a degree of longitude at 22.3 N


def test_the_fit_finds_scale_turn_and_shift_though_part_of_the_edge_follows_no_village():
    rng = np.random.default_rng(1)
    t = np.linspace(0, 2 * np.pi, 600, endpoint=False)
    r = 1000 + 150 * np.sin(3 * t) + 90 * np.cos(7 * t) + 60 * np.sin(11 * t)
    page = np.c_[r * np.cos(t), r * np.sin(t)]
    k, shift = 9.6 * np.exp(1j * np.radians(0.6)), complex(500, -300)
    ground = b.place(page, k, shift)
    ground = np.r_[ground[60:], rng.uniform(-20000, 20000, (200, 2))]    # a tenth of the edge has no line
    k2, s2, d = b.fit(page, ground, 9.5 + 0j, complex(300, -100), b.NEAR_VILLAGES_M)
    assert abs(k2 - k) < 0.01 and abs(s2 - shift) < 10
    assert np.median(d) < 5


def test_a_poor_start_still_finds_the_place():
    t = np.linspace(0, 2 * np.pi, 600, endpoint=False)
    r = 1000 + 150 * np.sin(3 * t) + 90 * np.cos(7 * t)
    page = np.c_[r * np.cos(t), r * np.sin(t)]
    k, shift = 9.6 + 0j, complex(1500, 900)
    k2, s2, _ = b.fit(page, b.place(page, k, shift), 9.4 + 0j, 0j, b.NEAR_VILLAGES_M)
    assert abs(k2 - k) < 0.01 and abs(s2 - shift) < 5


def test_the_place_is_checked_against_lines_the_fit_never_used():
    rail = np.c_[np.zeros(400), np.arange(400) * 10.0]
    along = rail + [12, 0]                                        # the ward line runs beside the track
    far = np.c_[np.full(400, 900.0), np.arange(400) * 10.0]       # and other lines run nowhere near it
    ok = b.check_place(np.r_[along, far], rail, np.full(50, 6.0), np.full(50, 30.0))
    assert ok == {'roads_median_m': 6, 'rail_median_m': 12, 'edge_to_villages_median_m': 30}
    with pytest.raises(ValueError, match='rail'):
        b.check_place(np.r_[along + [30, 0], far], rail, np.full(50, 6.0), np.full(50, 30.0))
    with pytest.raises(ValueError, match='villages'):
        b.check_place(along, rail, np.full(50, 6.0), np.full(50, 90.0))
    with pytest.raises(ValueError, match='no ward line'):
        b.check_place(far, rail, np.full(50, 6.0), np.full(50, 30.0))


def test_a_ward_lists_the_villages_it_holds_a_real_part_of_largest_part_first():
    wards = {1: box(0, 0, 100, 100), 2: box(100, 0, 200, 100)}
    villages = [('Small', box(10, 10, 20, 20)), ('Wide', box(40, 0, 190, 100)), ('Edge', box(195, 0, 900, 900)),
                (None, box(0, 0, 50, 50))]
    assert b.villages_of(wards, villages) == {1: ['Wide', 'Small'], 2: ['Wide']}


def test_the_features_carry_number_villages_and_a_closed_lonlat_shape():
    fs = b.features({n: box(n, 0, n + 1, 1) for n in range(1, 20)}, {1: ['Chhani', 'Gorva']})
    assert [f['properties']['ward_no'] for f in fs] == list(range(1, 20))
    assert fs[0]['properties'] == {'ward_no': 1, 'villages': 'Chhani, Gorva'}
    assert fs[1]['properties']['villages'] is None
    lon, lat = fs[0]['geometry']['coordinates'][0][0]
    assert 73 < lon < 74 and 22 < lat < 23


def test_the_entry_credits_the_corporation_and_says_how_it_was_placed():
    prev = {'id': 'wards_vadodara', 'level': 'wards_vadodara', 'category': 'city-wards', 'provenance': 'curated',
            'tags': ['gujarat', 'vmc'], 'refresh': {'class': 'regular'}, 'source': 'DataMeet', 'rows': 12,
            'parquet': {'url': 'x', 'upstream_url': 'y', 'bytes': 1}}
    s = {'rows': 19, 'names': {f: f'wards_vadodara.abcd1234.{e}' for f, e in b.EXT.items()},
         'sizes': {f: 1 for f in b.EXT}, 'fetched_at': '2026-12-25T15:35:00+00:00',
         'fit': {'roads_median_m': 6, 'rail_median_m': 14, 'edge_to_villages_median_m': 30}}
    e = b.catalog_entry(prev, s)
    assert e['rows'] == 19 and e['licence'] == 'CC-BY-4.0' and e['tags'] == ['gujarat', 'vmc']
    assert e['attribution']['primary']['name'] == 'Vadodara Municipal Corporation'
    assert 'upstream_url' not in str(e) and 'DataMeet' not in str(e['attribution'])
    assert '8 m' in e['notes'] and '3 October 2020' in e['notes'] and '—' not in e['notes']


def test_the_level_says_19_wards():
    m = b.level_meta()
    assert '19' in m['seo_title'] and '12 wards' not in str(m) and 'vmc.gov.in' in m['source_url']
    assert 'villages' in m['seo_description'] and len(m['seo_description']) <= 158 and '—' not in str(m)
