"""Lake and drain buffers around Bengaluru: the law's table, and which plots make one lake."""
from shapely.geometry import LineString, Point, Polygon, box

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


def test_a_drain_plot_takes_the_class_that_runs_along_it_not_the_one_that_crosses():
    plot = box(0, 0, 500, 12)
    along, across = LineString([(0, 20), (500, 20)]), LineString([(250, -100), (250, 100)])
    assert b.class_of(plot, [('secondary', along), ('primary', across)])[0] == 'secondary'
    assert b.class_of(plot, [('primary', across)]) == (None, 0)
    assert b.class_of(plot, []) == (None, 0)


def test_a_drain_plot_shared_by_two_classes_says_how_sure_it_is():
    plot = box(0, 0, 500, 12)
    lines = [('primary', LineString([(0, 6), (300, 6)])), ('secondary', LineString([(300, 6), (500, 6)]))]
    kind, share = b.class_of(plot, lines)
    assert kind == 'primary' and 0.55 < share < 0.65


def test_a_mapped_drain_is_loose_only_where_no_plot_or_lake_holds_it():
    line = LineString([(0, 0), (1000, 0)])
    left = b.loose_part(line, [box(0, -5, 400, 5), box(700, -50, 1000, 50)])
    assert 250 < left.length < 300
    assert b.loose_part(line, [box(0, -5, 1000, 5)]).is_empty


def test_a_drain_is_sure_only_with_a_plot_and_one_class():
    for basis, kind, share, sure, widest in (
            ('survey plot', 'secondary', 0.95, 'good', 10), ('survey plot', 'secondary', 0.6, 'doubtful', 15),
            ('survey plot', None, 0, 'doubtful', 15), ('mapped line', 'primary', 1, 'doubtful', 15 + b.HALF_WIDTH)):
        got = b.drain_sure(basis, kind, share)
        assert (got['sure'], got['check_m']) == (sure, widest), (basis, kind, share)


def test_the_sheets_write_acres_and_guntas():
    assert [b.sheet_acres(t) for t in ('9-29', '0-38', '103-22', '1-00')] == [9.725, 0.95, 103.55, 1]


SIDE = ACRE ** 0.5


def plot(n, x, acres, sno, lgd=1):
    return dict(id=n, lgd=lgd, sno=sno, shape=box(x * SIDE, 0, (x + acres) * SIDE, SIDE))


def lake(acres, waters=(), sno=7, lgd=1):
    part = plot(1, 0, acres, sno, lgd)
    rows = [b.lake_row(part['shape'], [part])]
    b.settle(rows, list(waters))
    return [rows[0][k] for k in ('official_acres', 'buffer_m', 'check_m', 'sure')]


def test_a_lake_near_a_cut_off_is_doubtful_and_says_the_wider_buffer():
    assert lake(50) == [None, 24, 24, 'fair']
    assert lake(24) == [None, 12, 24, 'doubtful']
    assert lake(0.2) == [None, 3, 3, 'doubtful']         # acre or gunta
    assert lake(1.0002) == [None, 6, 6, 'doubtful']     # just past a cut-off, though it rounds to 1.000


def test_a_lake_smaller_than_its_mapped_water_is_doubtful():
    assert lake(8, [plot(0, 0, 20, None)['shape']]) == [None, 6, 12, 'doubtful']
    assert lake(8, [plot(0, 0, 7, None)['shape']]) == [None, 6, 6, 'fair']
    assert lake(8, [plot(0, 60, 90, None)['shape']]) == [None, 6, 6, 'fair']      # another lake's water


def test_a_checked_survey_sheet_sets_the_buffer():
    assert lake(25.5, sno=104, lgd=613105) == [21.475, 12, 24, 'fair']   # and still told to check up to 24 m
    assert lake(9.46, sno=73, lgd=613034) == [10.075, 12, 12, 'fair']
    assert lake(25.5, sno=104) == [None, 24, 24, 'doubtful']             # the same number in another village
    assert all(b.sheet_acres(a) for a in b.SHEETS.values())


def test_the_gaps_are_the_land_with_no_plots_and_the_water_with_no_tank_plot():
    city = box(0, 0, 1000, 1000)
    plots = [box(0, 0, 1000, 495), box(0, 505, 600, 1000)]       # a 10 m road between them is no gap
    held, lost, away = box(50, 50, 150, 150), box(300, 100, 400, 200), box(5000, 0, 5100, 100)
    got = b.gaps(city, plots, [held, lost, away], [box(40, 40, 160, 160)])
    assert [g['reason'] for g in got] == ['no survey plots', 'water with no tank plot']
    assert got[0]['shape'].contains(Point(800, 800)) and not got[0]['shape'].intersects(Point(300, 500))
    assert got[1]['shape'].contains(Point(430, 150)) and not got[1]['shape'].intersects(Point(100, 100))


def test_water_that_only_touches_a_tank_plot_is_still_not_known():
    city = box(0, 0, 2000, 2000)
    lost, patch = box(500, 500, 700, 700), box(690, 500, 760, 560)
    got = b.gaps(city, [city], [lost], [patch])
    assert [g['reason'] for g in got] == ['water with no tank plot'] and got[0]['shape'].contains(Point(550, 600))
    assert b.gaps(city, [city], [lost], [box(490, 490, 690, 690)]) == []      # an outline that does not quite agree
