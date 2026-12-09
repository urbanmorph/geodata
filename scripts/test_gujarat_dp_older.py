"""The 9 older-delimitation districts: sources, the TP-order main table read as Annexure-2, the 2015 bundle's
superseded talukas dropped, and the extra checks (seat lists agree, villages now urban).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_older.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import older, reconcile, tables  # noqa: E402


def test_sources_list_2020_orders_then_one_2015_bundle_a_district():
    src = older.tp_sources()
    assert ('ahmedabad', 'Daskroi-TPS-2020.pdf', 'https://sec.gujarat.gov.in/images/Daskroi-TPS-2020.pdf') in src
    assert ('patan', 'Patan-TPS-2015.pdf', 'https://sec.gujarat.gov.in/images/Patan-TPS-2015.pdf') in src
    assert sum(1 for d, f, _ in src if f.endswith('-2015.pdf')) == 9
    assert all(d in older.DISTRICTS for d, _, _ in src)


def _cell(r0, c0, text, digits='', r1=None):
    return {'r0': r0, 'r1': r0 if r1 is None else r1, 'c0': c0, 'c1': c0, 'text': text, 'digits': digits}


def wide_table():
    """A TP order's main table: seat no | 'no-name' | village no | village | pop | SC | % | ST | % | r1 | r2."""
    cells = [_cell(0, 0, 'મતદાર મંડળનો ક્રમાંક'), _cell(0, 1, 'મતદાર મંડળનું નામ'), _cell(0, 3, 'ગામનું નામ'),
             _cell(0, 4, 'વસ્તી'),
             _cell(1, 0, '૧૧', '11', r1=3), _cell(1, 1, '૧૧-કાશીન્દ્રા', r1=3), _cell(1, 2, '૧', '1'),
             _cell(1, 3, 'કાશીન્દ્રા'), _cell(1, 4, '૬૬૧૭', '6617'), _cell(1, 5, '૬૦૭', '607'),
             _cell(2, 2, '૨', '2'), _cell(2, 3, 'મોટાભગપરા'), _cell(2, 4, '૧૩૮૬', '1386'),
             _cell(3, 3, 'કુલ'), _cell(3, 4, '૮૦૦૩', '8003'), _cell(3, 9, '૧૪', '14')]
    return {'rows': list(range(0, 500, 100)), 'cols': list(range(0, 1200, 100)), 'above': '', 'cells': cells}


def test_a_tp_order_main_table_becomes_a_four_column_annexure_2():
    t = older.as_annex2(wide_table())
    assert len(t['cols']) == 5
    assert all(c['c0'] <= 3 for c in t['cells'])
    names = {(c['r0'], c['c0']): c['text'] for c in t['cells']}
    assert names[(1, 1)] == 'કાશીન્દ્રા'                 # the "11-" before the seat name goes
    assert (3, 3) not in names                              # the total row is not a village


def test_the_converted_table_reads_as_one_seat_with_its_villages():
    seats, _ = tables.read_annex2([(1, 0, older.as_annex2(wide_table()))])
    assert [(s.no, s.name, [v.text for v in s.villages]) for s in seats] == \
        [(1, 'કાશીન્દ્રા', ['કાશીન્દ્રા', 'મોટાભગપરા'])]


def test_the_main_table_is_told_from_the_seat_count_summary():
    assert older.is_tp_main(wide_table())
    summary = {**wide_table(), 'cells': [_cell(0, 0, 'તાલુકા પંચાયતનું નામ'), _cell(0, 1, 'કુલ બેઠકો')]}
    assert not older.is_tp_main(summary)
    narrow = {**wide_table(), 'cols': [0, 100, 200, 300, 400]}
    assert not older.is_tp_main(narrow)


def test_seat_totals_are_read_from_the_total_rows():
    assert older.seat_totals(wide_table()) == [8003]


def test_page_ids_are_unique_across_sources():
    assert older.page_id(0, 7) == 7
    assert older.page_id(2, 7) == 2007
    assert older.source_page(2007) == (2, 7)


def test_bundle_pages_of_a_taluka_with_a_2020_order_are_dropped():
    # (page, sub-district its villages lie in): pages 3-4 hold a superseded taluka's 2015 order
    votes = [(1, 'Bavla'), (2, 'Bavla'), (3, 'Daskroi'), (4, 'Daskroi'), (5, 'Dholka'), (6, None)]
    assert older.pages_to_drop(votes, {'Daskroi'}) == {3, 4}


def test_a_page_with_no_village_evidence_goes_with_the_page_before():
    votes = [(1, 'Daskroi'), (2, None), (3, 'Bavla')]
    assert older.pages_to_drop(votes, {'Daskroi'}) == {1, 2}


def test_seat_lists_compared_name_by_name():
    order = {1: ('આણંદપર', 'રાજકોટ'), 2: ('આટકોટ', 'જસદણ'), 3: ('બેડી', 'રાજકોટ')}
    rot = {1: ('આણંદપર', 'રાજકોટ'), 2: ('આટકોટ', 'જસદણ'), 4: ('બેડલા', 'રાજકોટ')}
    diffs = older.compare_seats(order, rot, 'rotation 2026')
    assert ('missing', 3) in [(d['kind'], d['dp_no']) for d in diffs]
    assert ('extra', 4) in [(d['kind'], d['dp_no']) for d in diffs]
    assert not [d for d in diffs if d['dp_no'] in (1, 2)]


def test_a_spelling_variant_is_reported_but_marked_alike():
    diffs = older.compare_seats({1: ('કોટડાપીઠા', 'બાબરા')}, {1: ('કોટડા પીઠા', 'બાબરા')}, 'x')
    assert diffs == [{'kind': 'name_variant', 'dp_no': 1, 'source': 'x', 'order': 'કોટડાપીઠા',
                      'other': 'કોટડા પીઠા', 'taluka_order': 'બાબરા', 'taluka_other': 'બાબરા'}]


def test_a_different_name_is_a_name_difference():
    diffs = older.compare_seats({5: ('ભાડલા', 'જસદણ')}, {5: ('સાણથલી', 'જસદણ')}, 'x')
    assert [d['kind'] for d in diffs] == ['name_differs']


def test_the_rotation_schedule_is_read_by_seat_number():
    text = '#ROWS 2\n1|રાજકોટ|૧|આણંદપર|32|29|બિનઅનામત સામાન્ય\n2|જસદણ|2|આટકોટ|27|17|સામાન્ય સ્ત્રી  # p4\n'
    got = older.parse_rot2026(text)
    assert got[1] == {'name': 'આણંદપર', 'taluka': 'રાજકોટ', 'reservation': 'બિનઅનામત સામાન્ય'}
    assert got[2]['reservation'] == 'સામાન્ય સ્ત્રી'


def test_reservations_carry_the_labels_of_the_25_districts():
    assert older.reservation_label('બિનઅનામત સામાન્ય') == 'Unreserved (General)'
    assert older.reservation_label('સામાન્ય સ્ત્રી') == 'General (Women)'
    assert older.reservation_label('સા.શૈ.પછાતવર્ગ સ્ત્રી') == 'SEBC (Women)'
    assert older.reservation_label('અનુસૂચિત જાતિ સ્ત્રી') == 'SC (Women)'
    assert older.reservation_label('અનુસૂચિત આદિજાતિ') == 'ST'
    assert older.reservation_label('???') == ''


def test_polling_lists_are_compared_village_by_village_on_tp_and_dp_seat():
    rows = [{'final_code': '1', 'status': 'confirmed', 'dp_no': '3', 'tp_no': '5', 'tp_name_gu': 'અ'},
            {'final_code': '2', 'status': 'confirmed', 'dp_no': '3', 'tp_no': '6', 'tp_name_gu': 'બ'},
            {'final_code': '3', 'status': 'confirmed', 'dp_no': '4', 'tp_no': '7', 'tp_name_gu': 'ક'},
            {'final_code': '3', 'status': 'confirmed', 'dp_no': '4', 'tp_no': '8', 'tp_name_gu': 'ખ'},
            {'final_code': '4', 'status': 'review', 'dp_no': '4', 'tp_no': '9', 'tp_name_gu': 'ગ'}]
    poll = [{'lgd_code': '1', 'dp_no': '3', 'tp_no': '5'}, {'lgd_code': '2', 'dp_no': '3', 'tp_no': '9'},
            {'lgd_code': '3', 'dp_no': '4', 'tp_no': '7'}, {'lgd_code': '4', 'dp_no': '4', 'tp_no': '9'},
            {'lgd_code': '5', 'dp_no': '', 'tp_no': ''}]
    got = older.polling_tp_agreement(rows, poll)
    assert (got['compared'], got['agree'], got['dp_agree']) == (2, 1, 2)     # split village 3, review 4 left out
    assert [d['lgd_code'] for d in got['differ']] == ['2']


def test_a_split_tp_seat_sends_each_village_to_its_own_dp_seat():
    bb = {'dps': {1: {'dp_no': 1, 'name_gu': 'આહવા-૧', 'name_latin': 'Ahwa-1'},
                  2: {'dp_no': 2, 'name_gu': 'આહવા-૨', 'name_latin': 'Ahwa-2'}},
          'rows': [{'id': 'Ahwa:3:1', 'dp_no': 2, 'dp_name_gu': 'આહવા-૨', 'dp_name_latin': 'Ahwa-2', 'tp_join': 'name'},
                   {'id': 'Ahwa:3:2', 'dp_no': 2, 'dp_name_gu': 'આહવા-૨', 'dp_name_latin': 'Ahwa-2', 'tp_join': 'name'}]}
    n = reconcile.apply_splits(bb['rows'], bb['dps'], [{'district': 'dang', 'row_id': 'Ahwa:3:1', 'dp_no': '1'}])
    assert n == 1
    assert (bb['rows'][0]['dp_no'], bb['rows'][0]['dp_name_latin'], bb['rows'][0]['tp_join']) == (1, 'Ahwa-1', 'split')
    assert bb['rows'][1]['dp_no'] == 2


def test_log_lines_already_in_the_log_are_not_added_again():
    line = {'district': 'botad', 'row_id': 'Botad:9:2', 'decision_code': '1;2', 'status': 'probable', 'note': 'x'}
    assert older.new_log_lines([line], [line, {**line, 'row_id': 'Botad:9:3'}]) == \
        [{**{f: '' for f in older.LOG_FIELDS}, **line, 'row_id': 'Botad:9:3'}]


def test_a_now_urban_row_is_logged_undrawn_unless_the_third_look_changed_it():
    urban = [{'id': 'a', 'final_code': '1', 'final_name': 'A', 'status': 'confirmed', 'village_gu': 'અ', 'evidence': 'e'},
             {'id': 'b', 'final_code': '2', 'final_name': 'B', 'status': 'probable', 'village_gu': 'બ', 'evidence': 'e'}]
    log = [{'district': 'rajkot', 'row_id': 'b', 'decision_code': '9', 'geometry': '', 'note': 'n', 'page': '3'}]
    got = older.urban_log_lines('rajkot', urban, log)
    assert [(x['row_id'], x['decision_code'], x['status'], x['geometry']) for x in got] == [('a', '1', 'confirmed', 'none')]
    assert got[0]['note'].startswith('now_urban: e')


def test_printed_village_populations_are_read_from_pass_b_comments():
    raw = ('#TALUKA રાજકોટ|Rajkot\n# source: x\n@1|આણંદપર-૧  #total 7587 p2\nઆણંદપર  # 5,000\nનાકરાવાડી  # ૨૫૮૭\n'
           '@2|બેડી  #total 10\nબેડી\n')
    assert older.printed_village_populations(raw) == {'Rajkot:1:1': 5000, 'Rajkot:1:2': 2587}


def test_a_village_whose_printed_population_is_not_its_census_figure_is_listed():
    rows = [{'id': 'a', 'final_code': '1', 'part': 'False'}, {'id': 'b', 'final_code': '2', 'part': 'False'},
            {'id': 'c', 'final_code': '3', 'part': 'True'}, {'id': 'd', 'final_code': '4', 'part': 'False'},
            {'id': 'e', 'final_code': '4', 'part': 'False'}]
    got = older.village_population_check(rows, {'a': 1000, 'b': 500, 'c': 10, 'd': 1, 'e': 1},
                                         {'1': 1010, '2': 900, '3': 99, '4': 2})
    assert (got['compared'], got['within']) == (2, 1)
    assert [(x['id'], x['printed'], x['census_diff_band']) for x in got['off']] == \
        [('b', 500, 'Census sum above printed by over 50%')]
    assert 'census' not in {k for x in got['off'] for k in x if k != 'census_diff_band'}
    assert 'census_diff_pct' not in older.POP_FIELDS


def test_villages_now_urban_are_those_lgd_files_as_urban_or_under_a_city_sub_district():
    lgd = {'1': {'category': 'Urban', 'subdistrict': 'Rajkot'},
           '2': {'category': 'Rural', 'subdistrict': 'Rajkot East'},
           '3': {'category': 'Rural', 'subdistrict': 'Rajkot'},
           '4': {'category': 'Both', 'subdistrict': 'Gondal'}}
    rows = [{'id': f'r{c}', 'final_code': c, 'status': 'confirmed'} for c in '1234'] + \
        [{'id': 'r5', 'final_code': '', 'status': 'review'}]
    got = {r['id']: why for r, why in older.now_urban(rows, lgd)}
    assert set(got) == {'r1', 'r2'}
    assert 'Urban' in got['r1'] and 'Rajkot East' in got['r2']
