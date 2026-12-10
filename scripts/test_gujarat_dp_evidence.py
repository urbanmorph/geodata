"""Evidence beyond the two readings of a Gujarat DP order: printed populations against Census 2011, LGD's
duplicate village codes, and village polygons that cannot be right.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_evidence.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import evidence as ev  # noqa: E402


def row(i, code, seat='T:1', dp=1, status='confirmed', **kw):
    r = {'id': i, 'final_code': code, 'seat': seat, 'dp_no': dp, 'status': status, 'evidence': '', 'part': False,
         'shared_ok': False, 'resolved_by': '', 'a_code': '', 'b_code': '', 'a_method': '', 'village_gu': '',
         'latin': '', 'no_polygon': False}
    r.update(kw)
    return r


POP = {'1': 1000, '2': 2000, '3': 500, '4': 700, '5': 300, '6': 1300}


def test_closes_is_exact_or_within_half_a_percent():
    assert ev.closes(7000, 7000) == 'exact'
    assert ev.closes(7000, 7030) == 'close'
    assert ev.closes(7000, 7040) == ''
    assert ev.closes(None, 7000) == ''


def test_a_seat_is_compared_only_when_every_row_is_resolved_and_its_villages_are_its_own():
    rows = [row('a', '1'), row('b', '2'), row('c', '3', seat='T:2'), row('d', '', seat='T:2', status='review'),
            row('e', '4', seat='T:3'), row('f', '4', seat='T:4', part=True)]
    got = {r['seat']: r for r in ev.population_seats(rows, {'T:1': 3000, 'T:2': 900, 'T:3': 700, 'T:4': 1}, POP,
                                                     'tp')}
    assert got['T:1']['result'] == 'exact'
    assert got['T:2']['result'] == 'unresolved'
    assert got['T:3']['result'] == 'shared' and got['T:4']['result'] == 'shared'
    assert 'census_sum' not in got['T:1']          # Census totals are never written out


def test_a_seat_closing_raises_its_whole_village_rows_to_confirmed_but_not_a_hamlet():
    rows = [row('a', '1', status='probable'), row('b', '2', status='probable'),
            row('c', '2', status='probable', shared_ok=True)]
    seats = ev.population_seats(rows, {'T:1': 3010}, POP, 'tp')
    n = ev.raise_by_population(rows, seats)
    assert n == 2 and [r['status'] for r in rows] == ['confirmed', 'confirmed', 'probable']
    assert 'population' in rows[0]['evidence'] and '3000' not in rows[0]['evidence']
    # a close seat names the tolerance, not its own difference (with the printed total that would give the
    # Census sum away)
    assert 'within 0.5%' in rows[0]['evidence'] and '0.33' not in rows[0]['evidence']


def test_a_seat_off_does_not_raise_anything():
    rows = [row('a', '1', status='probable'), row('b', '2', status='probable')]
    assert ev.raise_by_population(rows, ev.population_seats(rows, {'T:1': 4000}, POP, 'tp')) == 0
    assert rows[0]['status'] == 'probable'


def test_the_one_open_row_of_a_seat_takes_the_only_candidate_that_closes_the_printed_total():
    rows = [row('a', '1'), row('b', '', status='review', latin='kotda')]
    cands = {'b': {'3': 'stray touching the seat', '4': 'stray touching the seat', '5': 'a'}}
    lgd = {'3': 'Kotda', '4': 'Rampura', '5': 'Kotdi'}
    got = ev.fill_by_population(rows, {'tp': {'T:1': 1500}, 'dp': {}}, POP, cands, lgd)
    assert got == ['b'] and rows[1]['final_code'] == '3' and rows[1]['status'] == 'confirmed'
    assert 'population' in rows[1]['evidence']


def test_no_fill_when_two_candidates_close_or_the_closing_one_has_no_name_likeness():
    rows = [row('a', '1'), row('b', '', status='review', latin='kotda')]
    two = {'b': {'3': 's', '7': 's'}}
    assert ev.fill_by_population(rows, {'tp': {'T:1': 1500}, 'dp': {}}, {**POP, '7': 500}, two,
                                 {'3': 'Kotda', '7': 'Kotdi'}) == []
    unlike = {'b': {'4': 's'}}
    assert ev.fill_by_population(rows, {'tp': {'T:1': 1700}, 'dp': {}}, POP, unlike, {'4': 'Rampura'}) == []
    assert rows[1]['final_code'] == ''


def test_a_fill_on_a_weaker_name_is_probable_and_says_inferred():
    rows = [row('a', '1'), row('b', '', status='review', latin='ratoti')]
    got = ev.fill_by_population(rows, {'tp': {'T:1': 1300}, 'dp': {}}, POP, {'b': {'5': 's'}}, {'5': 'Ratoli'})
    assert got == ['b'] and rows[1]['status'] == 'probable' and 'inferred' in rows[1]['evidence']


def test_a_fill_never_touches_a_third_look_row_and_falls_back_to_the_dp_seat():
    rows = [row('a', '1'), row('b', '', status='review', latin='kotda', resolved_by='third_look')]
    assert ev.fill_by_population(rows, {'tp': {'T:1': 1500}, 'dp': {}}, POP, {'b': {'3': 's'}}, {'3': 'Kotda'}) == []
    rows = [row('a', '1'), row('b', '', status='review', latin='kotda'), row('c', '2', seat='T:2')]
    got = ev.fill_by_population(rows, {'tp': {}, 'dp': {1: 3500}}, POP, {'b': {'3': 's'}}, {'3': 'Kotda'})
    assert got == ['b']


def test_a_row_the_population_chose_is_not_raised_by_the_same_figure():
    rows = [row('a', '1'), row('b', '5', status='probable', resolved_by='population')]
    assert ev.raise_by_population(rows, ev.population_seats(rows, {'T:1': 1300}, POP, 'tp')) == 0


def test_a_row_the_owner_ruled_probable_stays_probable():
    rows = [row('a', '1'), row('b', '5', status='probable', resolved_by='third_look', owner_probable=True)]
    assert ev.raise_by_population(rows, ev.population_seats(rows, {'T:1': 1300}, POP, 'tp')) == 0
    assert rows[1]['status'] == 'probable'


def test_closing_notes_list_every_candidate_that_would_close_a_seat_for_the_third_look():
    rows = [row('a', '1'), row('b', '', status='review', latin='kotda')]
    cands = {'b': {'3': 'stray touching the seat', '7': 'a'}}
    got = ev.closing_notes(rows, {'tp': {'T:1': 1500}, 'dp': {1: 9}}, {**POP, '7': 502}, cands,
                           {'3': 'Kotda', '7': 'Kotdi'})
    assert got['b'].startswith('TP T:1: 3 Kotda (exact; stray touching the seat), 7 Kotdi (close; a)')
    assert 'DP 1: no candidate closes it' in got['b']


def test_closing_swaps_name_the_single_substitutions_and_additions():
    rows = [row('a', '1'), row('b', '4')]
    cands = {'a': {'6': 's'}, 'b': {'5': 's'}}
    got = ev.closing_swaps(rows, 2000, POP, cands, strays=['3'])
    assert 'a: 1 -> 6' in got                    # 1300 + 700
    assert ev.closing_swaps(rows, 2200, POP, cands, strays=['3']) == ['add 3']


def test_a_code_without_polygon_or_census_gives_way_to_a_same_taluka_stray_with_a_polygon_touching_the_seat():
    lgd = {'10': {'name': 'Vansda', 'subdistrict': 'Bansda', 'census2011': ''},
           '11': {'name': 'Bansda (Ct)', 'subdistrict': 'Bansda', 'census2011': '800'},
           '12': {'name': 'Kosamba', 'subdistrict': 'Bansda', 'census2011': '801'},
           '20': {'name': 'Ambapada', 'subdistrict': 'Bansda', 'census2011': '802'}}
    polys = {'11': box(1, 0, 2, 1), '12': box(5, 5, 6, 6), '20': box(0, 0, 1, 1)}
    nb = ev.Neighbours(polys)
    rows = [row('a', '10', latin='vansda', status='confirmed'), row('b', '20')]
    got = ev.swap_duplicate_codes(rows, lgd, polys, nb, strays={'11', '12'})
    assert got == ['a'] and rows[0]['final_code'] == '11' and rows[0]['lgd_code_alt'] == '10'
    assert rows[0]['status'] == 'probable' and 'duplicate' in rows[0]['evidence']


def test_a_duplicate_code_stays_when_no_stray_or_two_strays_fit():
    lgd = {'10': {'name': 'Vansda', 'subdistrict': 'Bansda', 'census2011': ''},
           '11': {'name': 'Bansda (Ct)', 'subdistrict': 'Bansda', 'census2011': '800'},
           '13': {'name': 'Vansdi', 'subdistrict': 'Bansda', 'census2011': '803'},
           '20': {'name': 'Ambapada', 'subdistrict': 'Bansda', 'census2011': '802'}}
    polys = {'11': box(1, 0, 2, 1), '13': box(0, 1, 1, 2), '20': box(0, 0, 1, 1)}
    rows = [row('a', '10', latin='vansda'), row('b', '20')]
    assert ev.swap_duplicate_codes(rows, lgd, polys, ev.Neighbours(polys), strays={'11', '13'}) == []
    assert rows[0]['final_code'] == '10'


def test_a_polygon_far_from_its_seat_or_outside_the_district_is_a_source_error():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05),
             '3': box(71.0, 21.6, 71.05, 21.65), '4': box(72.1, 21.0, 72.15, 21.05)}
    dist = {'1': 'Navsari', '2': 'Navsari', '3': 'Amreli', '4': 'Surat'}
    rows = [row('a', '1'), row('b', '2'), row('c', '3', status='confirmed'), row('d', '4', status='probable')]
    errs = ev.polygon_sanity(rows, polys, dist, 'Navsari', ev.Neighbours(polys))
    got = {e['row_id']: e for e in errs}
    assert set(got) == {'c'} and 'km' in got['c']['problem'] and 'Amreli' in got['c']['problem']
    assert rows[2]['no_polygon'] is True and rows[2]['status'] == 'confirmed'
    assert rows[3]['no_polygon'] is False          # another district's name, but it touches the seat: a transfer


def test_a_far_polygon_on_an_unconfirmed_row_is_sent_to_review():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05), '3': box(71.0, 21.6, 71.05, 21.65)}
    dist = {c: 'Navsari' for c in polys}
    rows = [row('a', '1'), row('b', '2'), row('c', '3', status='probable')]
    errs = ev.polygon_sanity(rows, polys, dist, 'Navsari', ev.Neighbours(polys))
    assert errs == [] and rows[2]['status'] == 'review' and 'km' in rows[2]['evidence']   # may be a wrong match


def test_district_names_accept_the_parent_of_a_new_district_and_spelling_variants():
    assert ev.same_district('Banas Kantha', 'Vav-Tharad')
    assert ev.same_district('Dohad', 'Dahod')
    assert not ev.same_district('Amreli', 'Navsari')


def test_a_row_the_log_keeps_undrawn_or_decided_is_still_listed_and_never_demoted():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05), '3': box(71.0, 21.6, 71.05, 21.65)}
    dist = {c: 'Navsari' for c in polys}
    rows = [row('a', '1'), row('b', '2'), row('c', '3', status='probable', resolved_by='third_look', no_polygon=True)]
    errs = ev.polygon_sanity(rows, polys, dist, 'Navsari', ev.Neighbours(polys))
    assert [e['row_id'] for e in errs] == ['c'] and rows[2]['status'] == 'probable'


def test_lgd_new_codes_carry_census_code_zero_and_a_shared_census_code_still_marks_a_duplicate():
    lgd = {'10': {'name': 'Bhagda Khrud', 'subdistrict': 'Valsad', 'census2011': '802618'},
           '11': {'name': 'Bhagdakhurd (Og)', 'subdistrict': 'Valsad', 'census2011': '802618'},
           '12': {'name': 'Kosamba', 'subdistrict': 'Valsad', 'census2011': '0'},
           '13': {'name': 'Kosamba (Og)', 'subdistrict': 'Valsad', 'census2011': '523321'},
           '20': {'name': 'Ambapada', 'subdistrict': 'Valsad', 'census2011': '802'}}
    polys = {'11': box(1, 0, 2, 1), '13': box(0, 1, 1, 2), '20': box(0, 0, 1, 1)}
    rows = [row('a', '10', latin='bhagadakhurd'), row('b', '12', latin='kosamba'), row('c', '20')]
    got = ev.swap_duplicate_codes(rows, lgd, polys, ev.Neighbours(polys), strays={'11', '13'})
    assert got == ['a', 'b'] and [r['final_code'] for r in rows] == ['11', '13', '20']


def test_name_likeness_also_reads_the_lgd_name_without_its_qualifier():
    assert ev.name_likeness('vada', 'Wada (Sisodra)') == 1.0


def test_the_good_village_of_a_two_village_seat_is_not_blamed_for_its_far_partner():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05), '3': box(71.0, 21.6, 71.05, 21.65)}
    dist = {c: 'Navsari' for c in polys}
    rows = [row('a', '1'), row('c', '3'), row('b', '2', seat='T:2')]
    errs = ev.polygon_sanity(rows, polys, dist, 'Navsari', ev.Neighbours(polys))
    assert [e['row_id'] for e in errs] == ['c']


def test_a_fill_against_pass_3_is_only_probable():
    rows = [row('a', '1'), row('b', '', status='review', latin='kotda', c_note='pass 3: 3 in DP [7]')]
    assert ev.fill_by_population(rows, {'tp': {'T:1': 1500}, 'dp': {}}, POP, {'b': {'3': 'a'}}, {'3': 'Kotda'}) == ['b']
    assert rows[1]['status'] == 'probable' and 'pass 3' in rows[1]['evidence']


def test_a_polygon_the_third_look_rejected_is_listed_even_when_it_looks_plausible():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05)}
    rows = [row('a', '1'), row('b', '2', resolved_by='third_look', no_polygon=True)]
    errs = ev.polygon_sanity(rows, polys, {'1': 'Kheda', '2': 'Kheda'}, 'Kheda', ev.Neighbours(polys))
    assert [e['row_id'] for e in errs] == ['b'] and 'third look' in errs[0]['problem']


def test_a_block_of_villages_still_filed_under_their_old_district_is_not_an_error():
    # Amreli: Piparadi, Ghoba and Hipavadli moved from Bhavnagar; their polygons touch each other only
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05), '9': box(72.1, 21.0, 72.15, 21.05)}
    dist = {'1': 'Bhavnagar', '2': 'Bhavnagar', '9': 'Bhavnagar'}
    rows = [row('a', '1'), row('b', '2')]
    assert ev.polygon_sanity(rows, polys, dist, 'Amreli', ev.Neighbours(polys), own={'1', '2'}) == []


def test_a_village_part_printed_in_another_seat_and_kept_undrawn_is_not_a_source_error():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05)}
    rows = [row('a', '1'), row('b', '2', resolved_by='third_look', no_polygon=True, shared_ok=True)]
    assert ev.polygon_sanity(rows, polys, {'1': 'K', '2': 'K'}, 'K', ev.Neighbours(polys)) == []


def test_a_village_printed_in_two_orders_kept_undrawn_here_is_not_a_source_error():
    # Sabarkantha prints Lokhan, which LGD files under Aravalli and Aravalli's order also prints: drawn there only
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(73.0, 22.0, 73.05, 22.05)}
    rows = [row('a', '1'), row('b', '2', resolved_by='third_look', no_polygon=True, shared_ok=True)]
    assert ev.polygon_sanity(rows, polys, {'1': 'K', '2': 'A'}, 'K', ev.Neighbours(polys)) == []


# ---------------------------------------------------------------- swapped polygons (geometry_from)

def test_a_swapped_pair_is_drawn_and_checked_with_each_others_polygon():
    # Kheda Rampura: each code is right by name and Census, but its polygon lies in the other's seat
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '4': box(72.05, 21.0, 72.1, 21.05),
             '3': box(72.3, 21.0, 72.35, 21.05), '2': box(72.35, 21.0, 72.4, 21.05)}
    rows = [row('a', '1'), row('b', '2', geometry_from='4', resolved_by='third_look', log_note='swap: map p20'),
            row('c', '3', seat='T:2', dp=2),
            row('d', '4', seat='T:2', dp=2, geometry_from='2', resolved_by='third_look', log_note='swap: map p20')]
    assert ev.draw_code(rows[1]) == '4' and ev.draw_code(rows[0]) == '1'
    assert ev.mates(rows, rows[0], polys) == {'4'} and ev.mates(rows, rows[2], polys) == {'2'}
    errs = ev.polygon_sanity(rows, polys, {c: 'Kheda' for c in polys}, 'Kheda', ev.Neighbours(polys))
    got = {e['row_id']: e for e in errs}
    assert set(got) == {'b', 'd'} and got['b']['status'] == 'corrected' and got['b']['swapped_with'] == '4'
    assert got['b']['lgd_code'] == '2' and got['b']['evidence'] == 'swap: map p20'
    assert rows[1]['no_polygon'] is False


def test_the_swapped_pairs_are_listed_once_each_for_reporting_upstream():
    errs = [{'district': 'kheda', 'row_id': 'b', 'lgd_code': '2', 'lgd_name': 'Rampura', 'status': 'corrected',
             'swapped_with': '4', 'evidence': 'e1'},
            {'district': 'kheda', 'row_id': 'd', 'lgd_code': '4', 'lgd_name': 'Rampura (S)', 'status': 'corrected',
             'swapped_with': '2', 'evidence': 'e2'},
            {'district': 'kheda', 'row_id': 'x', 'lgd_code': '9', 'lgd_name': 'Far', 'status': 'not drawn',
             'swapped_with': '', 'evidence': ''}]
    assert ev.upstream_swaps(errs) == [{'district': 'kheda', 'code_a': '2', 'name_a': 'Rampura', 'row_a': 'b',
                                        'code_b': '4', 'name_b': 'Rampura (S)', 'row_b': 'd',
                                        'problem': 'LGD village polygons swapped: each code carries the other '
                                                   "village's polygon", 'evidence': 'e1'}]


def test_an_undrawn_polygon_is_listed_as_not_drawn():
    polys = {'1': box(72.0, 21.0, 72.05, 21.05), '2': box(72.05, 21.0, 72.1, 21.05)}
    rows = [row('a', '1'), row('b', '2', resolved_by='third_look', no_polygon=True)]
    errs = ev.polygon_sanity(rows, polys, {'1': 'K', '2': 'K'}, 'K', ev.Neighbours(polys))
    assert errs[0]['status'] == 'not drawn' and errs[0]['swapped_with'] == ''


# ---------------------------------------------------------------- listed in the order, no polygon of its own

class FakeNb:
    def __init__(self, touch: dict):
        self.touch = touch

    def touches(self, code, others):
        return bool(self.touch.get(code, set()) & set(others))


POLYS = {c: box(int(c), 0, int(c) + 1, 1) for c in '123456789'}


def test_a_hamlet_with_no_population_and_no_alike_village_is_listed_without_geometry():
    # Kachchh: વાલાવારી વાંઢ under TP 2; TP 2 closes exactly with its revenue villages
    rows = [row('a', '1'), row('b', '2'), row('h', '', status='review', village_gu='વાલાવારી વાંઢ',
                                              latin='valavari vandh')]
    got = ev.list_unpopulated(rows, {'tp': {'T:1': 3000}, 'dp': {}}, POP, {'h': set()}, FakeNb({}), POLYS)
    assert got == ['h'] and rows[2]['status'] == ev.LISTED and rows[2]['final_code'] == ''
    assert 'no polygon of its own' in rows[2]['listed_note'] and 'closes exactly' in rows[2]['evidence']
    assert 'vandh' in rows[2]['listed_note']


def test_a_hamlet_falls_back_to_its_dp_seat_and_every_open_row_of_a_closing_seat_is_listed():
    rows = [row('a', '1'), row('b', '2', seat='T:2'), row('h', '', status='review', latin='x', village_gu='ક'),
            row('k', '', seat='T:2', status='review', latin='y', village_gu='ખ')]
    got = ev.list_unpopulated(rows, {'tp': {}, 'dp': {1: 3000}}, POP, {}, FakeNb({}), POLYS)
    assert sorted(got) == ['h', 'k']


def test_a_row_stays_in_review_when_its_seat_does_not_close():
    rows = [row('a', '1'), row('b', '2'), row('h', '', status='review', latin='x', village_gu='ક')]
    assert ev.list_unpopulated(rows, {'tp': {'T:1': 3500}, 'dp': {1: 3500}}, POP, {}, FakeNb({}), POLYS) == []
    assert rows[2]['status'] == 'review'


def test_a_row_stays_in_review_when_an_unassigned_alike_village_has_no_census_population():
    # Lakhpat ગુનાય: an unassigned LGD village of a like name with Census 0: it may be this place
    rows = [row('a', '1'), row('b', '2'), row('h', '', status='review', latin='gunay', village_gu='ગુનાય')]
    got = ev.list_unpopulated(rows, {'tp': {'T:1': 3000}, 'dp': {}}, {**POP, '7': 0}, {'h': {'7'}}, FakeNb({}),
                              POLYS)
    assert got == [] and rows[2]['status'] == 'review' and '7' in rows[2]['evidence']


def test_a_row_stays_in_review_when_its_candidate_parents_span_two_dp_seats():
    # a like-named village held by another DP seat touches this seat: the entry may be its part
    rows = [row('a', '1'), row('b', '2'), row('h', '', status='review', latin='x', village_gu='ક'),
            row('z', '6', seat='T:9', dp=2)]
    got = ev.list_unpopulated(rows, {'tp': {'T:1': 3000}, 'dp': {}}, POP, {'h': {'6'}}, FakeNb({'6': {'1'}}), POLYS)
    assert got == [] and 'DP 2' in rows[2]['evidence']


def test_a_ward_part_or_unreadable_row_is_never_listed():
    rows = [row('a', '1'), row('b', '2'), row('h', '', status='review', latin='', village_gu='?'),
            row('p', '', status='review', latin='x', village_gu='ક', part=True)]
    assert ev.list_unpopulated(rows, {'tp': {'T:1': 3000}, 'dp': {}}, POP, {}, FakeNb({}), POLYS) == []


def test_listed_rows_count_for_nothing_in_a_seats_population():
    rows = [row('a', '1'), row('b', '2'), row('h', '', status=ev.LISTED)]
    got = ev.population_seats(rows, {'T:1': 3000}, POP, 'tp')
    assert got[0]['result'] == 'exact'
    assert ev.fill_by_population(rows, {'tp': {'T:1': 3500}, 'dp': {}}, POP, {'h': {'3': 'a'}}, {'3': 'X'}) == []
