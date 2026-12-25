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
    assert b.class_of(plot, [('primary', across)]) == (None, 0, None)
    assert b.class_of(plot, []) == (None, 0, None)


def test_a_drain_plot_shared_by_two_classes_says_how_sure_it_is():
    plot = box(0, 0, 500, 12)
    lines = [('primary', LineString([(0, 6), (300, 6)])), ('secondary', LineString([(300, 6), (500, 6)]))]
    kind, share, _ = b.class_of(plot, lines)
    assert kind == 'primary' and 0.55 < share < 0.65


def test_a_mapped_drain_is_loose_only_where_no_plot_or_lake_holds_it():
    line = LineString([(0, 0), (1000, 0)])
    left = b.loose_part(line, [box(0, -5, 400, 5), box(700, -50, 1000, 50)])
    assert 250 < left.length < 300
    assert b.loose_part(line, [box(0, -5, 1000, 5)]).is_empty


def test_the_inventory_writes_acres_and_guntas():
    for text, acres in (('9.29', 9.725), ('0.05', 0.125), ('≈ 0.07', 0.175), ('43.10 (SSLR)', 43.25),
                        ('(SSLR) 9.20', 9.5), ('0.04 1/2', 0.1125), ('116', 116), ('', None), ('No', None),
                        ('3.55', None)):
        assert b.inventory_acres(text) == acres, text


def test_the_inventory_s_points_and_survey_numbers_are_read_through_its_spacing():
    assert round(b.degrees('77° 36\' 05.9"'), 5) == 77.60164
    assert round(b.degrees("13°08'43. 4 \""), 5) == 13.14539
    assert round(b.degrees('99ʹ') or 0) == 0
    assert b.survey_numbers('50 (Medi Agrahara) & 41 (Bylakere)') == [50, 41]
    assert b.survey_numbers('163 (Huskur 2), 51/3 & In Sy no 50') == [163, 51, 50]
    assert b.survey_numbers('No Survey No.') == []


def test_a_recorded_lake_is_matched_by_survey_number_before_distance():
    lakes = [dict(shape=box(0, 0, 100, 100), numbers={7}), dict(shape=box(150, 0, 400, 100), numbers={80})]
    assert b.match_lake(Point(110, 50), [80], lakes) == (1, 'survey number')
    assert b.match_lake(Point(50, 50), [], lakes) == (0, 'place')
    assert b.match_lake(Point(50, 50), [99], lakes) == (0, 'place')
    assert b.match_lake(Point(5000, 50), [80], lakes) == (None, '')


def test_a_small_pond_s_record_is_not_the_big_lake_beside_it():
    side = ACRE ** 0.5
    lakes = [dict(shape=box(0, 0, side * 6, side * 6), numbers={7})]
    assert b.match_lake(Point(5, 5), [7], lakes, 0.8) == (None, '')
    assert b.match_lake(Point(5, 5), [7], lakes, 30) == (0, 'survey number')


def test_of_two_lakes_with_the_number_the_one_of_the_recorded_size_is_meant():
    side = ACRE ** 0.5
    lakes = [dict(shape=box(0, 0, side * 2, side), numbers={48}),
             dict(shape=box(150, 0, 150 + side * 4, side * 4), numbers={48})]
    assert b.match_lake(Point(10, 10), [48], lakes, 18) == (1, 'survey number')


def test_a_point_without_its_degree_sign_is_read():
    assert round(b.degrees('77 46ʹ 31.2ʺ'), 4) == 77.7753


def test_cells_that_slipped_one_column_are_put_back():
    row = ['1427', 'Bang. South', 'Begur', 'Bellekanahalli', 'Bellekanahalli Kere', 'No', 'X', 'BBMP']
    good = ["12°54'16.1\"", "77°36'19.6\"", '4.39', '12', 'Seasonal']
    for cells in (good, ['', *good], [good[0], '', *good[1:]]):
        assert b.record_of(row + cells + ['1957'], 9)['extent'] == '4.39'
        assert b.record_of(row + cells + ['1957'], 9)['lon'] == good[1]


def test_a_lake_is_sure_only_when_its_record_agrees():
    for acres, recorded, sure, widest in (
            (50, 48, 'good', 24),        # same buffer, about the same area
            (24, 24.5, 'good', 24),    # drawn at 12, but 24 is checked
            (50, None, 'fair', 24),      # nothing to compare with
            (24, None, 'doubtful', 24),  # 10% more would change the buffer
            (63.7, 108.5, 'doubtful', 30),
            (300, 490, 'doubtful', 30),  # same buffer, but a part may be missing
            (0.2, 0.2, 'doubtful', 3)):  # acre or gunta
        got = b.lake_sure(acres, recorded)
        assert (got['sure'], got['check_m']) == (sure, widest), (acres, recorded, got)
        assert bool(got['why']) == (sure != 'good')


def test_a_drain_is_sure_only_with_a_plot_and_one_class():
    for basis, kind, share, sure, widest in (
            ('survey plot', 'secondary', 0.95, 'good', 10), ('survey plot', 'secondary', 0.6, 'doubtful', 15),
            ('survey plot', None, 0, 'doubtful', 15),
            ('mapped line', 'primary', 1, 'doubtful', 15 + b.HALF_WIDTH['primary'])):
        got = b.drain_sure(basis, kind, share)
        assert (got['sure'], got['check_m']) == (sure, widest), (basis, kind, share)


def test_the_gaps_are_the_land_with_no_plots_and_the_lakes_not_drawn():
    city = box(0, 0, 1000, 1000)
    plots = [box(0, 0, 1000, 495), box(0, 505, 600, 1000)]       # a 10 m road between them is no gap
    left = [dict(point=Point(100, 100), acres=5, name='Lost Kere', number=9)]
    got = b.gaps(city, plots, left, [], [])
    assert [g['reason'] for g in got] == ['no survey plots', 'recorded lake not drawn']
    assert got[0]['shape'].contains(Point(800, 800)) and not got[0]['shape'].intersects(Point(300, 500))
    assert got[1]['name'] == 'Lost Kere' and got[1]['shape'].contains(Point(250, 100))


SIDE = ACRE ** 0.5


def plot(n, x, acres, sno, lgd=1):
    return dict(id=n, lgd=lgd, sno=sno, shape=box(x * SIDE, 0, (x + acres) * SIDE, SIDE))


def test_two_recorded_lakes_whose_plots_meet_are_two_lakes():
    parts = [plot(1, 0, 6, 2), plot(2, 6, 4, 4)]
    two = [dict(numbers=[2], acres=5.8), dict(numbers=[4], acres=4.2)]
    assert b.split_by_records(parts, two) == [[parts[0]], [parts[1]]]


def test_a_lake_is_split_only_when_the_record_fits_its_own_plots_and_not_the_whole():
    parts = [plot(1, 0, 13, 11), plot(2, 13, 12, 60)]
    assert b.split_by_records(parts, [dict(numbers=[11], acres=12.4)]) == [[parts[0]], [parts[1]]]
    assert b.split_by_records(parts, [dict(numbers=[11], acres=24)]) == [parts]      # the record is of the whole
    assert b.split_by_records(parts, [dict(numbers=[11], acres=40)]) == [parts]      # fits neither
    assert b.split_by_records(parts, []) == [parts]
    nameless = [parts[0], plot(3, 13, 6, None)]
    assert b.split_by_records(nameless, [dict(numbers=[11], acres=12.4)]) == [nameless]


def test_a_lake_short_of_its_record_gains_the_adjoining_plots_the_record_names():
    lake = plot(1, 0, 3, None)
    named, further, big, apart = plot(2, 3, 8, 298), plot(3, 11, 3, 298), plot(4, -30, 30, 298), plot(5, 20, 2, 298)
    got = b.grow(lake['shape'], 13.35, [298], [named, further, big, apart])
    assert [p['id'] for p in got] == [2, 3]
    assert b.grow(lake['shape'], 13.35, [7], [named]) == []
    assert b.grow(lake['shape'], 3, [298], [named]) == []


def test_a_number_two_villages_share_is_the_one_that_fits_the_record():
    a, b21, c, d = plot(1, 0, 14.4, 8, lgd=83), plot(2, 14.4, 77.7, 21, lgd=84), plot(3, 92.1, 35.2, 8, lgd=84), \
        plot(4, 127.3, 9.2, 151, lgd=94)
    two = [dict(numbers=[21, 8], acres=96.65), dict(numbers=[8, 151], acres=43.8)]
    assert b.split_by_records([a, b21, c, d], two) == [[a, b21], [c, d]]


def test_a_plot_with_no_number_goes_with_the_larger_lake_it_meets():
    small, big, slip = plot(1, 0, 1.2, 5), plot(2, 1.2, 120, 54), plot(3, 121.2, 5, None)
    assert b.split_by_records([small, big, slip], [dict(numbers=[5], acres=1.25)]) == [[small], [big, slip]]


def test_a_small_patch_does_not_take_the_name_of_a_much_larger_recorded_lake():
    def run(parcels):
        part = plot(1, 0, 3, None)
        lakes = [b.lake_row(part['shape'], [part], 'tank plot')]
        record = dict(number=5, name='Big Kere', survey='In Sy no 64', numbers=[64], acres=18, point=Point(5, 5))
        return lakes, b.add_records(lakes, [record], parcels)
    lakes, left = run([plot(9, 900, 1, 64)])
    assert lakes[0]['name'] == '' and lakes[0]['recorded_acres'] is None and [r['number'] for r in left] == [5]
    lakes, left = run([plot(9, 3, 15, 64)])
    assert lakes[0]['name'] == 'Big Kere' and round(lakes[0]['acres']) == 18 and left == []


def test_when_the_two_areas_disagree_the_wider_buffer_is_drawn():
    def buffers(acres, recorded):
        part = plot(1, 0, acres, 7)
        lakes = [b.lake_row(part['shape'], [part], 'tank plot')]
        b.add_records(lakes, [dict(number=5, name='K', survey='7', numbers=[7], acres=recorded, point=Point(5, 5))], [])
        return lakes[0]['measured_buffer_m'], lakes[0]['recorded_buffer_m'], lakes[0]['buffer_m'], lakes[0]['sure']
    assert buffers(25.5, 24.9) == (24, 12, 24, 'doubtful')
    assert buffers(99.9, 131.8) == (24, 30, 30, 'doubtful')
    assert buffers(50, 48) == (24, 24, 24, 'good')
    assert buffers(1.0002, 0.9) == (6, 3, 6, 'doubtful')   # just past a cut-off, though it rounds to 1.000


def test_a_checked_survey_sheet_sets_the_buffer():
    def lake(numbers):
        part = plot(1, 0, 25.5, 104)
        lakes = [b.lake_row(part['shape'], [part], 'tank plot')]
        b.add_records(lakes, [dict(number=n, name=f'K{n}', survey='104', numbers=[104], acres=21.475, point=Point(5, 5))
                              for n in numbers], [])
        return [lakes[0][k] for k in ('official_acres', 'buffer_m', 'check_m', 'sure')]
    assert lake([824]) == [21.475, 12, 24, 'fair']          # the sheet's area, and still told to check up to 24 m
    assert lake([5]) == [None, 24, 24, 'doubtful']          # no sheet: the wider of the two
    assert lake([824, 5]) == [None, 24, 24, 'doubtful']     # the sheet is for one of two recorded lakes
    assert all(b.inventory_acres(a) for a in b.SHEETS.values())


def test_water_with_no_lake_or_that_only_touches_one_is_not_known():
    city = box(0, 0, 2000, 2000)
    lost, patch = box(500, 500, 700, 700), box(690, 500, 760, 560)
    for lakes in ([patch], []):
        got = b.gaps(city, [city], [], [lost], lakes)
        assert [g['reason'] for g in got] == ['water with no lake drawn'] and got[0]['shape'].contains(Point(550, 600))
    assert b.gaps(city, [city], [], [lost], [box(490, 490, 690, 690)]) == []      # an outline that does not quite agree
    assert b.gaps(city, [city], [], [box(5000, 0, 5100, 100)], []) == []


def test_mapped_water_larger_than_the_lake_widens_what_to_check():
    def lake(acres, *waters, official=None):
        rows = [dict(shape=plot(1, 0, acres, 7)['shape'], acres=acres, buffer_m=b.lake_buffer(acres), sure='good', why='',
                     check_m=b.lake_buffer(acres), official_acres=official)]
        b.widen_by_water(rows, list(waters))
        return rows[0]['check_m'], rows[0]['sure']
    assert lake(8, plot(0, 0, 20, None)['shape']) == (12, 'doubtful')
    assert lake(8, plot(0, 0, 8.5, None)['shape']) == (6, 'good')       # a little larger
    assert lake(8, plot(0, 0, 9.5, None)['shape']) == (6, 'doubtful')   # the same buffer, but a part lies outside
    assert lake(8, plot(0, 60, 90, None)['shape']) == (6, 'good')       # another lake's water
    assert lake(8, plot(0, 0, 20, None)['shape'], official=8) == (12, 'good')


def test_a_sheet_is_also_found_by_village_and_survey_number():
    part = plot(1, 0, 9.46, 73, lgd=613034)
    lakes = [b.lake_row(part['shape'], [part], 'tank plot')]
    b.add_records(lakes, [], [])
    assert [lakes[0][k] for k in ('official_acres', 'buffer_m', 'check_m', 'sure')] == [10.075, 12, 12, 'fair']


def test_large_water_beside_a_big_lake_is_not_known_though_it_is_a_small_share():
    city, lake, water = box(0, 0, 5000, 5000), box(100, 100, 2100, 2100), box(100, 100, 2300, 2100)
    got = b.gaps(city, [city], [], [water], [lake])
    assert [g['reason'] for g in got] == ['water outside the lake drawn'] and got[0]['shape'].contains(Point(2250, 1000))
    assert b.gaps(city, [city], [], [box(100, 100, 2115, 2100)], [lake]) == []


def test_a_river_is_not_known_as_the_rules_give_it_no_width():
    got = b.gaps(box(0, 0, 900, 900), [box(0, 0, 900, 900)], [], [], [], [box(0, 0, 900, 40), box(5000, 0, 5900, 40)])
    assert [g['reason'] for g in got] == ['river: the rules give no width'] and got[0]['shape'].contains(Point(400, 65))


def test_one_water_over_two_lakes_widens_both_unless_a_record_says_their_size():
    def lakes(**more):
        rows = [dict(shape=plot(n, x, a, 7)['shape'], acres=a, buffer_m=24, check_m=24, sure='fair', why='',
                     official_acres=None, recorded_acres=None, **more) for n, x, a in ((1, 0, 40), (2, 41, 67))]
        b.widen_by_water(rows, [plot(0, 0, 108, None)['shape']])
        return [(r['check_m'], r['sure']) for r in rows]
    assert lakes() == [(30, 'doubtful')] * 2


def test_a_recorded_lake_on_two_tank_plots_gives_both_its_buffer():
    parts = [plot(1, 0, 30.2, 55), plot(2, 30.7, 20.3, 47)]
    lakes = [b.lake_row(p['shape'], [p], 'tank plot') for p in parts]
    b.add_records(lakes, [dict(number=668, name='K', survey='47 & 55', numbers=[47, 55], acres=45.975,
                               point=Point(5, 5))], [])
    assert [(r['name'], r['buffer_m'], r['sure']) for r in lakes] == [('K', 24, 'doubtful')] * 2


def test_a_patch_beside_a_larger_recorded_lake_is_checked_that_far():
    part = plot(1, 0, 0.518, 25)
    lakes = [b.lake_row(part['shape'], [part], 'tank plot')]
    left = b.add_records(lakes, [dict(number=507, name='K', survey='25', numbers=[25], acres=3.025, point=Point(5, 5))], [])
    assert (lakes[0]['check_m'], lakes[0]['sure'], len(left)) == (6, 'doubtful', 1)
    assert lakes[0]['why'] == 'a larger lake is recorded here'


def test_a_pond_at_the_point_that_fits_comes_before_a_far_one_with_the_number():
    far, here = plot(1, 4, 0.75, 30), plot(2, 0, 0.29, None)
    lakes = [b.lake_row(p['shape'], [p], 'tank plot') for p in (far, here)]
    assert b.match_lake(Point(2, 5), [30], lakes, 0.3) == (1, 'place')


def test_an_unreadable_record_is_said_to_be_so():
    part = plot(1, 0, 22, 6)
    lakes = [b.lake_row(part['shape'], [part], 'tank plot')]
    b.add_records(lakes, [dict(number=1149, name='K', survey='6', numbers=[6], acres=None, point=Point(5, 5))], [])
    assert lakes[0]['sure'] == 'fair' and lakes[0]['why'] == 'its recorded area cannot be read'


def test_a_drain_that_links_lakes_or_also_carries_a_wider_class_is_checked_at_15():
    assert b.drain_sure('survey plot', 'secondary', 0.84, 'primary')['check_m'] == 15
    got = b.drain_sure('survey plot', 'secondary', 1, 'secondary', links=True)
    assert (got['check_m'], got['sure']) == (15, 'doubtful')
    assert b.drain_sure('survey plot', 'primary', 1, 'primary', links=True)['sure'] == 'good'


def test_drains_from_plots_and_from_the_map():
    lakes, river = [box(0, 0, 100, 100), box(400, 0, 500, 100)], [box(-600, 0, -500, 10)]
    stream = [dict(id=n, cat='Stream', lgd=1, sno=None, shape=box(x, 40, x + 150, 50)) for n, x in ((1, 100), (2, 250))]
    lone = dict(id=3, cat='Stream', lgd=1, sno=None, shape=box(0, 900, 300, 910))
    lines = [('secondary', LineString([(-50, 45), (450, 45)]))]
    got = {r['drain']: r for r in b.make_drains([*stream, lone], lines, lakes, river)}
    assert [(got[n]['drain_class'], got[n]['buffer_m'], got[n]['check_m'], got[n]['sure']) for n in (1, 2, 3)] == [
        ('secondary', 10, 15, 'doubtful'), ('secondary', 10, 15, 'doubtful'), (None, None, 15, 'doubtful')]
    assert got[-1]['shape'].distance(Point(-30, 45)) == 0          # the part of the line beside the first lake is kept
    rings = b.drain_rings(list(got.values()))
    assert {r['drain']: r['ring_m'] for r in rings}[3] == 15       # no class is not no buffer


def test_no_place_with_water_a_drain_or_a_river_is_left_without_an_answer():
    lake, line = dict(shape=box(0, 0, 100, 100), check_m=6), LineString([(300, 0), (300, 900)])
    out = dict(lakes=[lake], drains=[], gaps=[])
    assert b.holes(out, dict(water=[box(0, 0, 100, 100)])) == dict(water=0)
    assert b.holes(out, dict(line=[line], record=[Point(103, 50), Point(400, 400)]))['record'] == 0.5
    assert b.holes(out, dict(line=[line]))['line'] == 1


def test_what_is_written_reads_back_as_valid_lon_lat(tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'WORK', tmp_path)
    q = b.connect()
    x, y = 780000, 1435000
    b.write(q, 'one', [dict(lake=1, name='K', shape=box(x, y, x + 100, y + 100))])
    got = q.execute(f"""select name, st_x(st_centroid(g)), st_y(st_centroid(g)), st_isvalid(g) from (select name,
        ST_GeomFromWKB(ST_AsWKB(geometry)) g from '{tmp_path}/one.parquet')""").fetchone()
    assert got[0] == 'K' and 77 < got[1] < 78 and 12 < got[2] < 13.5 and got[3]


def test_the_build_is_not_called_up_to_date_when_a_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'WORK', tmp_path)
    (tmp_path / 'stamp.txt').write_text('x')
    assert not b.is_done('x')
    for name in b.OUTPUTS:
        (tmp_path / f'{name}.parquet').write_text('')
    assert b.is_done('x') and not b.is_done('y')


def test_one_layer_answers_a_point_with_the_kind_of_place_it_is():
    lake = dict(lake=7, name='K', shape=box(0, 0, 100, 100), buffer_m=6, check_m=12, sure='doubtful', why='w', acres=2.5,
                recorded_acres=None, official_acres=None, survey_numbers='1:2')
    tiny = {**lake, 'lake': 8, 'shape': box(900, 900, 905, 905), 'buffer_m': 0, 'check_m': 0}
    same = dict(sure='doubtful', why='w', check_m=15, village_lgd=1)
    plot_ = dict(drain=1, basis='survey plot', drain_class=None, buffer_m=None, shape=box(500, 0, 510, 100), **same)
    line = dict(drain=-2, basis='mapped line', drain_class='tertiary', buffer_m=5,
                shape=LineString([(700, 0), (700, 99)]), **same)
    gap = dict(reason='no survey plots', name='', acres=None, shape=box(2000, 0, 2100, 100))
    rows = b.one_layer([lake, tiny], [plot_, line], [gap])

    def at(x, y):
        return [r['kind'] for r in rows if r['shape'].contains(Point(x, y))]
    assert [at(50, 50), at(50, 104), at(50, 110), at(50, 113)] == [['Lake'], ['Lake buffer'], ['Get it checked'], []]
    assert [at(505, 50), at(520, 50)] == [['Drain'], ['Get it checked']]       # no class: never a rule's buffer
    assert [at(703, 50), at(710, 50)] == [['Possible drain buffer'], ['Get it checked']]
    assert [at(2050, 50), at(902, 902)] == [['Not known'], ['Lake']]
    assert {r['kind'] for r in rows} <= set(b.KINDS)
    assert all(r['shape'].geom_type in ('Polygon', 'MultiPolygon') and not r['shape'].is_empty for r in rows)
    assert len({r['id'] for r in rows}) == len(rows)
    assert next(r for r in rows if r['kind'] == 'Not known')['why'] == 'no survey plots'
    known = {**plot_, 'drain_class': 'secondary', 'buffer_m': 10, 'shape': box(95, 0, 105, 100)}
    rows = b.one_layer([lake], [known], [])
    assert set(at(110, 50)) == {'Drain buffer', 'Get it checked'}
    assert set(at(98, 50)) == {'Lake', 'Drain'}        # places that overlap keep every answer
