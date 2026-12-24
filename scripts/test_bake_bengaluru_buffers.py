"""Lake and drain buffers around Bengaluru: the law's table, and which plots make one lake."""
from shapely.geometry import Polygon, box

import bake_bengaluru_buffers as b

ACRE = 4046.8564224


def test_the_law_s_table_puts_an_exact_limit_in_the_lower_band():
    for acres, metres in ((0.05, 0), (0.08, 1), (0.1, 1), (0.5, 3), (1, 3), (1.01, 6), (10, 6), (10.1, 12),
                          (25, 12), (25.1, 24), (100, 24), (100.1, 30), (1000, 30)):
        assert b.lake_buffer(acres) == metres, acres


def test_the_unit_is_unclear_only_where_acre_and_gunta_give_different_buffers():
    # 0.05 "in acre/gunta" is 0.05 acre or 5 guntas (0.125 acre); 0.10 is 0.1 acre or 10 guntas (0.25 acre)
    assert [a for a in (0.04, 0.06, 0.11, 0.2, 0.25, 0.3, 5) if b.unit_unclear(a)] == [0.06, 0.11, 0.2, 0.25]


def test_a_lake_near_a_limit_is_marked():
    assert [a for a in (0.95, 5, 10.5, 24, 60, 95, 109, 130) if b.near_limit(a)] == [0.95, 10.5, 24, 95, 109]


def test_plots_that_meet_make_one_lake_and_others_do_not():
    west, east, far = box(0, 0, 100, 100), box(101, 0, 200, 100), box(300, 0, 400, 100)
    assert sorted(map(sorted, b.join_plots([west, east, far], gap=2))) == [[0, 1], [2]]


def test_a_lake_keeps_its_plots_and_measures_its_own_area():
    side = ACRE ** 0.5
    lake = b.lake_of([box(0, 0, side * 3, side), box(side * 3, 0, side * 6, side)], gap=2)
    assert round(lake.area / ACRE, 2) == 6


def test_a_ring_is_the_buffer_only():
    lake = box(0, 0, 100, 100)
    ring = b.ring(lake, 10)
    assert ring.intersection(lake).area < 1e-6 and ring.bounds == (-10, -10, 110, 110)
    assert b.ring(lake, 0).is_empty


def test_a_stream_plot_between_two_lakes_is_a_primary_drain():
    lakes = [box(0, 0, 100, 100), box(200, 0, 300, 100)]
    joins, spur = box(100, 40, 200, 45), box(300, 40, 400, 45)
    assert [b.lakes_met(s, lakes, gap=2) for s in (joins, spur)] == [[0, 1], [1]]


def test_a_plot_with_a_stray_line_keeps_only_its_area():
    spike = Polygon([(0, 0), (10, 0), (10, 10), (5, 10), (5, 20), (5, 10), (0, 10)])
    fixed = b.area_of(spike)
    assert fixed.is_valid and fixed.geom_type == 'Polygon' and fixed.area == 100
