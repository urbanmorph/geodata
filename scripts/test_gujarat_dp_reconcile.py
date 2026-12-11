"""Reconciling pass 1 (OCR) and pass 2 (read from page images) of the Gujarat DP delimitation orders.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_reconcile.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import reconcile as rc  # noqa: E402

RAW_DP = """# demo: main table pages 2-3
#GRANDTOTAL 30000
#ANNEX1_ROWS 2
1|અડવાણા|પોરબંદર|સામાન્ય સ્ત્રી|પોરબંદર:1:અડવાણા;પોરબંદર:2:બખરલા (જૂનું)|16940  # p2
2|બળેજ|પોરબંદર|અનુસૂચિત જાતિ|પોરબંદર:3:બળેજ|?
"""


def test_parse_raw_dp_reads_seats_tp_names_and_totals():
    got = rc.parse_raw_dp(RAW_DP)
    assert got['annex1_rows'] == 2 and got['grand_total'] == 30000
    d1, d2 = got['dps']
    assert d1['dp_no'] == 1 and d1['taluka_gu'] == 'પોરબંદર' and d1['total'] == 16940
    assert d1['tps'] == [('પોરબંદર', 1, 'અડવાણા'), ('પોરબંદર', 2, 'બખરલા (જૂનું)')]
    assert d2['total'] is None


def test_join_by_number_when_names_agree():
    main = [(1, 'T', 1, 'અડવાણા'), (1, 'T', 2, 'બખરલા'), (2, 'T', 3, 'બળેજ')]
    annex = {('T', 1): 'અડવાણા', ('T', 2): 'બખરલા', ('T', 3): 'બળેજ'}
    joins, left = rc.join_tps(main, annex)
    assert left == []
    assert joins[('T', 2)]['dp_no'] == 1 and joins[('T', 2)]['how'] == 'number'
    assert joins[('T', 3)]['main_no'] == 3


def test_join_by_name_when_annexure_numbers_differ():
    # Annexure-2 numbers its seats in its own order (Panchamahal, Godhra): join on the name
    main = [(1, 'T', 1, 'અંબાલી'), (1, 'T', 3, 'મહુલીયા'), (2, 'T', 2, 'ગદુકપુર')]
    annex = {('T', 1): 'અંબાલી', ('T', 2): 'મહુલીયા', ('T', 3): 'ગદુકપુર'}
    joins, left = rc.join_tps(main, annex)
    j = joins[('T', 2)]
    assert (j['dp_no'], j['main_no'], j['how']) == (1, 3, 'name')
    assert joins[('T', 3)]['dp_no'] == 2
    assert left == []


def test_join_keeps_seat_numbers_apart_and_reports_leftovers():
    main = [(1, 'T', 1, 'સાજીવાવ-૧'), (2, 'T', 2, 'સાજીવાવ-૨'), (2, 'T', 3, 'ખટુકપુર')]
    annex = {('T', 1): 'સાજીવાવ-૨', ('T', 2): 'સાજીવાવ-૧', ('T', 3): 'ગાંગડીયા'}
    joins, left = rc.join_tps(main, annex)
    assert joins[('T', 1)]['dp_no'] == 2 and joins[('T', 2)]['dp_no'] == 1
    assert ('T', 3) not in joins                         # nothing alike: not joined, never guessed
    assert left == [(2, 'T', 3, 'ખટુકપુર')]


def test_join_a_leftover_by_number_where_the_taluka_numbers_alike_and_names_are_related():
    main = [(1, 'T', 1, 'અડવાણા'), (1, 'T', 2, 'બખરલા'), (2, 'T', 3, 'બળેજ'), (2, 'T', 4, 'ભાલેજ-૩'),
            (3, 'T', 5, 'દેગામ'), (3, 'T', 6, 'મોચા')]
    annex = {('T', 1): 'અડવાણા', ('T', 2): 'બખરલા', ('T', 3): 'બળેજ', ('T', 4): 'ભાલેજ', ('T', 5): 'દેગામ',
             ('T', 6): 'ગરેજ'}
    joins, left = rc.join_tps(main, annex)
    assert joins[('T', 4)]['how'] == 'number_weak' and joins[('T', 4)]['dp_no'] == 2
    assert ('T', 6) not in joins and left == [(3, 'T', 6, 'મોચા')]      # unrelated names stay apart


def test_the_last_seat_left_on_both_sides_with_the_same_number_is_joined():
    # Chhotaudepur, Kavant: Annexure-2 prints TP 4 as હાંફ, the main table as હાફેશ્વર
    main = [(1, 'T', 1, 'અડવાણા'), (1, 'T', 2, 'બખરલા'), (14, 'T', 4, 'હાફેશ્વર')]
    annex = {('T', 1): 'અડવાણા', ('T', 2): 'બખરલા', ('T', 4): 'હાંફ'}
    joins, left = rc.join_tps(main, annex)
    assert left == [] and joins[('T', 4)]['dp_no'] == 14 and joins[('T', 4)]['how'] == 'number_weak'
    main2 = [(1, 'T', 1, 'અડવાણા'), (1, 'T', 2, 'બખરલા'), (14, 'T', 5, 'હાફેશ્વર')]       # numbers differ: never joined
    assert rc.join_tps(main2, annex)[1] == [(14, 'T', 5, 'હાફેશ્વર')]


def test_join_by_number_when_name_is_unreadable():
    joins, _ = rc.join_tps([(4, 'T', 7, '?')], {('T', 7): 'નાડા'})
    assert joins[('T', 7)]['dp_no'] == 4 and joins[('T', 7)]['how'] == 'number_only'


def m(code, score=1.0, method='exact', name='X'):
    return {'code': code, 'score': score, 'method': method, 'name': name}


NONE = {'code': '', 'score': 0.0, 'method': 'unmatched', 'name': ''}


def test_classify_agreement_levels():
    no_c = {'agree': '', 'contradict': set()}
    assert rc.classify(m('5'), m('5', 0.9, 'close'), no_c)[:2] == ('5', 'confirmed')
    assert rc.classify(m('5', 0.78, 'weak'), m('5', 0.78, 'weak'), no_c)[:2] == ('', 'review')
    assert rc.classify(m('5'), m('6'), no_c)[:2] == ('', 'review')
    assert rc.classify(m('5'), None, no_c)[:2] == ('5', 'probable')
    assert rc.classify(m('5'), NONE, no_c)[:2] == ('5', 'probable')
    assert rc.classify(NONE, m('6', 0.9, 'close'), no_c)[:2] == ('6', 'probable')
    assert rc.classify(m('5', 0.8, 'weak'), None, no_c)[:2] == ('', 'review')
    assert rc.classify(m('5', 0.9, 'other_taluka'), m('5', 0.9, 'other_taluka'), no_c)[:2] == ('', 'review')
    assert rc.classify(m('5', 0.95, 'duplicate'), None, no_c)[:2] == ('', 'review')
    assert rc.classify(NONE, NONE, no_c)[:2] == ('', 'review')


def test_a_printed_qualifier_settles_a_same_name_sibling_but_nothing_else():
    no_c = {'agree': '', 'contradict': set()}
    a = m('31', 0.95, 'qualifier', 'Kotda Deodar')
    got = rc.classify(a, m('30', 1.0, 'exact', 'Kotda'), no_c)
    assert got[:2] == ('31', 'probable') and 'qualifier' in got[2]
    assert rc.classify(a, m('31', 0.9, 'close', 'Kotda Deodar'), no_c)[:2] == ('31', 'confirmed')
    assert rc.classify(a, m('77', 1.0, 'exact', 'Chamanpura'), no_c)[:2] == ('', 'review')
    assert rc.classify(a, None, no_c)[:2] == ('31', 'probable')


def test_classify_with_polling_stations():
    # pass 3 agreeing settles a disagreement; pass 3 placing the village in another seat blocks it
    assert rc.classify(m('5'), m('6'), {'agree': '6', 'contradict': set()})[:2] == ('6', 'confirmed')
    assert rc.classify(m('5', 0.8, 'weak'), None, {'agree': '5', 'contradict': set()})[:2] == ('5', 'confirmed')
    assert rc.classify(m('5'), m('5'), {'agree': '', 'contradict': {'5'}})[:2] == ('', 'review')
    assert rc.classify(m('5'), None, {'agree': '', 'contradict': {'5'}})[:2] == ('', 'review')


def test_pass3_evidence_for_a_row():
    p3 = {'5': {'dp': {3}}, '6': {'dp': {4}}, '7': {'dp': {3}}}
    assert rc.pass3_evidence(p3, 3, ['5', '6']) == {'agree': '5', 'contradict': {'6'}}
    assert rc.pass3_evidence(p3, 9, ['8']) == {'agree': '', 'contradict': set()}
    assert rc.pass3_evidence({}, 3, ['5']) == {'agree': '', 'contradict': set()}


def test_flag_shared_villages_across_seats_unless_split():
    rows = [
        {'id': 'a', 'final_code': '5', 'seat': 'T:1', 'part': False, 'status': 'confirmed', 'evidence': ''},
        {'id': 'b', 'final_code': '5', 'seat': 'T:2', 'part': False, 'status': 'probable', 'evidence': ''},
        {'id': 'c', 'final_code': '7', 'seat': 'T:1', 'part': True, 'status': 'confirmed', 'evidence': ''},
        {'id': 'd', 'final_code': '7', 'seat': 'T:3', 'part': True, 'status': 'confirmed', 'evidence': ''},
        {'id': 'e', 'final_code': '8', 'seat': 'T:3', 'part': False, 'status': 'confirmed', 'evidence': '',
         'shared_ok': True},
        {'id': 'f', 'final_code': '8', 'seat': 'T:4', 'part': False, 'status': 'confirmed', 'evidence': '',
         'shared_ok': True},
    ]
    rc.flag_shared(rows)
    assert [r['status'] for r in rows] == ['review', 'review', 'confirmed', 'confirmed', 'confirmed', 'confirmed']
    assert 'shared' in rows[0]['evidence']


def test_a_hamlet_logged_on_its_village_in_the_same_seat_keeps_the_village_row():
    def row(i, code, gu, ok=False):
        return {'id': i, 'final_code': code, 'seat': 'T:12', 'part': False, 'status': 'confirmed', 'evidence': '',
                'village_gu': gu, 'shared_ok': ok}
    rows = [row('a', '5', 'કુંજરાવ'), row('b', '5', 'કણભાઇપુરા', ok=True),
            row('c', '6', 'મોગર'), row('d', '6', 'મોગરી')]           # two names, no third-look acceptance
    rc.flag_shared(rows)
    assert [r['status'] for r in rows] == ['confirmed', 'confirmed', 'review', 'review']


def test_align_pairs_rows_by_taluka_and_name():
    rows = [{'taluka_lgd': 'Porbandar', 'tp_name_gu': 'અડવાણા', 'village_gu': 'ભેટકડી'},
            {'taluka_lgd': 'Porbandar', 'tp_name_gu': 'અડવાણા', 'village_gu': 'મોરાણા'},
            {'taluka_lgd': 'Porbandar', 'tp_name_gu': 'બખરલા', 'village_gu': 'ઝઝઝઝ'}]
    p1 = [{'taluka': 'Porbandar', 'tp_name': 'અડવાણા', 'village_gu': 'મોરાણા'},
          {'taluka': 'Porbandar', 'tp_name': 'અડવાણા', 'village_gu': 'ભેટકડ્રી'},
          {'taluka': 'Ranavav', 'tp_name': 'x', 'village_gu': 'કોલીખડા'}]
    assert rc.align(rows, p1) == [1, 0, None]


def test_align_prefers_the_same_tp_seat_for_a_repeated_name():
    rows = [{'taluka_lgd': 'T', 'tp_name_gu': 'પલાસા', 'village_gu': 'ભાદરોલી ખુર્દ'},
            {'taluka_lgd': 'T', 'tp_name_gu': 'ખરસાલીયા', 'village_gu': 'ભાદરોલી ખુર્દ'}]
    p1 = [{'taluka': 'T', 'tp_name': 'ખરસાલીયા', 'village_gu': 'ભાદરોલી ખુર્દ'},
          {'taluka': 'T', 'tp_name': 'પલાસા', 'village_gu': 'ભાદરોલી ખુર્દ'}]
    assert rc.align(rows, p1) == [1, 0]


def test_fragments_ignore_village_exclaves_and_islands():
    from shapely.geometry import MultiPolygon, box
    polys = {'1': box(0, 0, 1, 1), '2': box(1, 0, 2, 1), '3': box(5, 5, 6, 6),
             '4': MultiPolygon([box(2, 0, 3, 1), box(8, 8, 8.5, 8.5)]),   # a village with its own exclave
             '9': box(20, 20, 21, 21)}                                    # touches no village: an island
    islands = {'9'}
    assert rc.fragments(['1', '2', '4'], polys, islands)['parts'] == 1
    got = rc.fragments(['1', '2', '3'], polys, islands)
    assert got['parts'] == 2 and got['stray'] == [['3']]
    assert rc.fragments(['1', '9'], polys, islands)['parts'] == 1
    assert rc.fragments([], polys, islands)['parts'] == 0


def test_fragments_are_bridged_by_land_no_other_seat_holds():
    from shapely.geometry import box
    polys = {'1': box(0, 0, 1, 1), '2': box(1, 0, 2, 1), '3': box(2, 0, 3, 1)}
    # 2 is unassigned (a town, an unresolved village): 1 and 3 are one seat; 2 in another seat splits them
    assert rc.fragments(['1', '3'], polys, set(), bridge=['2'])['parts'] == 1
    assert rc.fragments(['1', '3'], polys, set())['parts'] == 2


def test_seat_name_similarity_ignores_a_ward_note():
    assert rc.seat_sim('છત્રાલ-૧ વોર્ડ નં. ૧ થી ૧૨', 'છત્રાલ-૧') >= rc.JOIN_OK
    assert rc.seat_sim('છત્રાલ-૧ વોર્ડ નં. ૧ થી ૧૨', 'છત્રાલ-૨') < rc.JOIN_OK


def test_a_village_named_by_a_numbered_seat_is_split_between_seats():
    assert rc.numbered_split('સરીગામ-૨', 'સરીગામ -૨')
    assert rc.numbered_split('સંજાણ', 'સંજાણ-૨')
    assert rc.numbered_split('મોટાપોંઢા', 'મોટાપોંઢા - ૧')
    assert not rc.numbered_split('સંજાણ', 'સંજાણ')            # seat not numbered
    assert not rc.numbered_split('વાડા', 'ચંદ્રવાસણસુપા-૨')     # another village's seat


def test_locate_uses_the_neighbouring_villages_to_pick_between_same_names():
    def cell(r, text):
        return {'r0': r, 'r1': r, 'c0': 3, 'c1': 3, 'text': text, 'digits': ''}
    table = {'rows': list(range(0, 900, 100)), 'cols': [0, 100, 200, 300, 400], 'above': '',
             'cells': [cell(0, 'ગાંગુણ'), cell(1, 'માનપુરા'), cell(2, 'વાવડી'),
                       cell(4, 'સોની'), cell(5, 'માનપુરા (જા)'), cell(6, 'મેરા')]}
    recs = [{'page': 20, 'tables': [table]}]
    got = rc.locate(recs, 'માનપુરા (જા)', [20], before='સોની', after='મેરા')
    assert got['r0'] == 5
    assert rc.locate(recs, 'માનપુરા', [20], before='ગાંગુણ', after='વાવડી')['r0'] == 1


def test_hint_pages_come_from_the_row_then_its_seat_then_the_nearest_rows():
    def r(tp, page):
        return {'taluka_gu': 'T', 'tp_no': tp, 'b_page': page}           # as read back from villages.csv
    rows = [r('1', '22'), r('1', ''), r('2', '23'), r('3', ''), r('4', '')]
    assert rc.hint_pages(rows, 0, [1, 2]) == [22]
    assert rc.hint_pages(rows, 1, [1, 2]) == [22]
    assert rc.hint_pages(rows, 3, [1, 2]) == [23]
    assert rc.hint_pages([r('9', '')], 0, [1, 2]) == [1, 2]


def test_locate_prefers_the_hinted_page_over_a_same_name_elsewhere():
    # Vav-Tharad: માનપુરા (જા) on p23, OCR lost its bracket; a bare માનપુરા on p20 must not win
    def table(texts):
        return {'rows': list(range(0, 900, 100)), 'cols': [0, 100, 200, 300, 400], 'above': '',
                'cells': [{'r0': i, 'r1': i, 'c0': 3, 'c1': 3, 'text': t, 'digits': ''} for i, t in enumerate(texts)]}
    recs = [{'page': 20, 'tables': [table(['ગાંગુણ', 'માનપુરા', 'વાવડી'])]},
            {'page': 23, 'tables': [table(['જસાલી', 'નવાપુરા', 'માનપુરા', 'સુરાણા'])]}]
    got = rc.locate(recs, 'માનપુરા (જા)', [23], before='નવાપુરા', after='')
    assert (got['page'], got['r0']) == (23, 2)


def test_apply_review_log_overrides_a_row():
    rows = [{'id': 'T:1:2', 'final_code': '', 'status': 'review', 'evidence': 'a!=b', 'a_code': '5', 'b_code': '6'}]
    log = [{'row_id': 'T:1:2', 'decision_code': '6', 'status': 'confirmed', 'reading_gu': 'ભેટકડી', 'page': '9',
            'note': 'crop reads ...ડી; b is right', 'shared_ok': ''}]
    rc.apply_log(rows, log)
    assert rows[0]['final_code'] == '6' and rows[0]['status'] == 'confirmed'
    assert rows[0]['resolved_by'] == 'third_look' and 'third look p9' in rows[0]['evidence']


def test_an_owner_decision_logged_probable_is_marked_to_stay_probable():
    rows = [{'id': 'T:1:2', 'final_code': '', 'status': 'review', 'evidence': ''},
            {'id': 'T:1:3', 'final_code': '', 'status': 'review', 'evidence': ''}]
    log = [{'row_id': 'T:1:2', 'decision_code': '6', 'status': 'probable', 'reading_gu': 'x', 'page': '9',
            'note': 'step 3, owner decision 2026-12-10: assigned', 'shared_ok': ''},
           {'row_id': 'T:1:3', 'decision_code': '7', 'status': 'probable', 'reading_gu': 'y', 'page': '9',
            'note': 'inferred', 'shared_ok': ''}]
    rc.apply_log(rows, log)
    assert rows[0]['owner_probable'] is True and rows[1]['owner_probable'] is False


def test_review_log_can_keep_a_code_but_not_its_wrong_polygon():
    rows = [{'id': 'G:8:2', 'final_code': '', 'status': 'review', 'evidence': '', 'a_code': '43', 'b_code': '43'},
            {'id': 'G:8:1', 'final_code': '7', 'status': 'confirmed', 'evidence': '', 'a_code': '7', 'b_code': '7'}]
    log = [{'row_id': 'G:8:2', 'decision_code': '43', 'status': 'confirmed', 'reading_gu': 'આંતલીયા', 'page': '20',
            'note': 'polygon lies in another district', 'shared_ok': '', 'geometry': 'none'}]
    rc.apply_log(rows, log)
    assert rows[0]['final_code'] == '43' and rows[0]['no_polygon'] is True and rows[1]['no_polygon'] is False
    assert rc.drawn_codes(rows, {'43': 1, '7': 1}) == ['7']


def test_a_code_is_drawn_when_any_row_of_it_keeps_its_polygon():
    # a hamlet row may carry its village's code without a polygon of its own; the village's row still draws it
    rows = [{'final_code': '5', 'no_polygon': True}, {'final_code': '5', 'no_polygon': False},
            {'final_code': '6'}, {'final_code': ''}, {'final_code': '9'}]
    assert rc.drawn_codes(rows, {'5': 1, '6': 1}) == ['5', '6']


def test_one_printed_entry_naming_two_villages_becomes_two_rows():
    # Kheda: પુનાજ/કુંજરા is one printed entry for two LGD villages, Punaj and Kunjara
    rows = [{'id': 'Matar:4:4', 'final_code': '', 'status': 'review', 'evidence': '', 'a_code': '45',
             'b_code': '', 'village_gu': 'પુનાજ/કુંજરા', 'seat': 'M:4'},
            {'id': 'Matar:4:5', 'final_code': '9', 'status': 'confirmed', 'evidence': '', 'a_code': '9',
             'b_code': '9', 'village_gu': 'ભલાડા', 'seat': 'M:4'}]
    log = [{'row_id': 'Matar:4:4', 'decision_code': '46;45', 'status': 'confirmed', 'reading_gu': 'પુનાજ/કુંજરા',
            'page': '19', 'note': 'two villages', 'shared_ok': ''}]
    rc.apply_log(rows, log)
    assert [(r['id'], r['final_code']) for r in rows] == [('Matar:4:4', '46'), ('Matar:4:4/2', '45'),
                                                          ('Matar:4:5', '9')]
    assert rows[1]['status'] == 'confirmed' and rows[1]['resolved_by'] == 'third_look'
    assert rows[1]['seat'] == 'M:4' and 'second village' in rows[1]['evidence']


def test_apply_review_log_keeps_review_when_undecided():
    rows = [{'id': 'x', 'final_code': '', 'status': 'review', 'evidence': 'weak', 'a_code': '5', 'b_code': ''}]
    rc.apply_log(rows, [{'row_id': 'x', 'decision_code': '', 'status': 'review', 'reading_gu': '?', 'page': '3',
                         'note': 'illegible', 'shared_ok': ''}])
    assert rows[0]['status'] == 'review' and rows[0]['final_code'] == '' and rows[0]['resolved_by'] == 'third_look'


def test_readme_states_licences_counts_and_ranks_districts():
    rows = [{'district': 'x', 'villages': 10, 'confirmed': 8, 'probable': 1, 'review': 1, 'dp_seats': 3,
             'tp_seats': 9, 'tp_joined': 9, 'third_look_rows': 2, 'third_look_resolved': 1, 'fragmented_seats': 0,
             'order': 'final', 'checks_failed': 'unassigned'},
            {'district': 'y', 'villages': 5, 'confirmed': 1, 'probable': 1, 'review': 3, 'dp_seats': 2,
             'tp_seats': 4, 'tp_joined': 3, 'third_look_rows': 0, 'third_look_resolved': 0, 'fragmented_seats': 1,
             'order': 'preliminary', 'checks_failed': 'tp_in_one_dp'}]
    text = rc.readme(rows)
    assert 'CC-BY-4.0' in text and 'CC0' in text and 'Census' in text
    assert '15 printed village rows: 9 confirmed, 2 probable, 4 review, 0 listed without geometry' in text
    assert text.index('| x |') < text.index('| y |')


def test_input_digest_changes_with_inputs(tmp_path):
    a = tmp_path / 'a.csv'
    a.write_text('x')
    d1 = rc.digest([a, tmp_path / 'missing.csv'])
    a.write_text('y')
    assert rc.digest([a, tmp_path / 'missing.csv']) != d1


def test_pass_3_folders_spelled_their_own_way_are_found(tmp_path):
    (tmp_path / 'polling' / 'mehsana').mkdir(parents=True)
    (tmp_path / 'polling' / 'kheda').mkdir()
    assert rc.polling_dir(tmp_path, 'mahesana').name == 'mehsana'
    assert rc.polling_dir(tmp_path, 'kheda').name == 'kheda'
    assert rc.polling_dir(tmp_path, 'amreli').name == 'amreli'


def test_review_sheets_of_named_rows_do_not_overwrite_each_other(tmp_path):
    # review-sheet --rows a,b and --rows c each get their own file names; the default sheet keeps sheet_NN
    assert rc.sheet_tag(None) == 'sheet'
    one, two = rc.sheet_tag(['T:1:2', 'T:1:3']), rc.sheet_tag(['T:4:1'])
    assert one != two and one.startswith('rows-') and one == rc.sheet_tag(['T:1:3', 'T:1:2'])
    for name in (f'{one}_00.png', f'{one}-crop000.png', f'{two}_00.png', 'sheet_00.png', 'sheet-crop000.png'):
        (tmp_path / name).write_text('x')
    rc.clear_sheet(tmp_path, two)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        [f'{one}_00.png', f'{one}-crop000.png', 'sheet_00.png', 'sheet-crop000.png'])


def test_review_log_can_draw_a_code_with_its_swap_partners_polygon():
    rows = [{'id': 'K:20:3', 'final_code': '', 'status': 'review', 'evidence': '', 'a_code': '50', 'b_code': '50'},
            {'id': 'K:22:2', 'final_code': '', 'status': 'review', 'evidence': '', 'a_code': '65', 'b_code': '65'}]
    log = [{'row_id': 'K:20:3', 'decision_code': '50', 'status': 'confirmed', 'reading_gu': 'રામપુરા', 'page': '20',
            'note': 'swap: map p20', 'shared_ok': '', 'geometry': 'geometry_from=65'},
           {'row_id': 'K:22:2', 'decision_code': '65', 'status': 'confirmed', 'reading_gu': 'રામપુરા', 'page': '21',
            'note': 'swap: map p20', 'shared_ok': '', 'geometry': 'geometry_from=50'}]
    rc.apply_log(rows, log)
    assert rows[0]['geometry_from'] == '65' and rows[0]['no_polygon'] is False and rows[0]['log_note'] == 'swap: map p20'
    assert rc.drawn_codes(rows[:1], {'50': 1, '65': 1}) == ['65']
    assert rc.drawn_codes(rows[:1], {'50': 1}) == []          # a partner without a polygon draws nothing


def test_review_log_can_list_a_submerged_village_without_geometry():
    rows = [{'id': 'Ukai:1:1', 'final_code': '', 'status': 'review', 'evidence': '', 'a_code': '', 'b_code': ''}]
    log = [{'row_id': 'Ukai:1:1', 'decision_code': '', 'status': 'listed_no_geometry', 'reading_gu': 'જુની સેલ્ટીપાડા',
            'page': '23', 'note': 'submerged/depopulated: under the Ukai reservoir', 'shared_ok': '', 'geometry': ''}]
    rc.apply_log(rows, log)
    assert rows[0]['status'] == 'listed_no_geometry' and rows[0]['final_code'] == ''
    assert rows[0]['listed_note'] == 'named in the order, no polygon of its own (submerged/depopulated)'


def test_a_village_absent_from_lgd_is_listed_with_that_reason():
    rows = [{'id': 'Daskroi:16:4', 'final_code': '', 'status': 'review', 'evidence': '', 'a_code': '', 'b_code': ''}]
    log = [{'row_id': 'Daskroi:16:4', 'decision_code': '', 'status': 'listed_no_geometry', 'reading_gu': 'મુક્તિપુરા',
            'page': '1002', 'note': 'not in LGD: DP 1 is certain from the order', 'shared_ok': '', 'geometry': ''}]
    rc.apply_log(rows, log)
    assert rows[0]['listed_note'] == 'named in the order, not in LGD'


OVERRIDES = [{'district': 'panchamahal', 'taluka_gu': 'શ', 'annex_tp': '4', 'village_gu': '', 'dp_no': '2',
              'main_tp': '4/5', 'note': 'A2 TP 4 + 12 = main TP 4/5'},
             {'district': 'panchamahal', 'taluka_gu': 'શ', 'annex_tp': '12', 'village_gu': '', 'dp_no': '2',
              'main_tp': '4/5', 'note': 'A2 TP 4 + 12 = main TP 4/5'},
             {'district': 'panchamahal', 'taluka_gu': 'શ', 'annex_tp': '11', 'village_gu': 'ભુનીદ્રા', 'dp_no': '5',
              'main_tp': '13', 'note': 'Bhunidra is main TP 13'}]


def test_join_overrides_join_annexure_seats_the_main_table_numbers_its_own_way():
    joins = {('શ', 14): {'dp_no': 5, 'main_no': 13, 'main_name': 'ખટુકપુર', 'sim': 0.9, 'how': 'name'},
             ('શ', 11): {'dp_no': 21, 'main_no': '21/22', 'main_name': '', 'sim': 0.0, 'how': 'override'}}
    left = [(2, 'શ', 4, 'બોડીદ્રા ખુર્દ - ૧'), (2, 'શ', 5, 'બોડીદ્રા ખુર્દ - ૨'), (9, 'ક', 3, 'x')]
    got, rest = rc.override_joins(joins, left, OVERRIDES)
    assert got[('શ', 4)]['dp_no'] == 2 and got[('શ', 12)]['how'] == 'override' and rest == [(9, 'ક', 3, 'x')]
    dps = {2: {'name_gu': 'અ', 'name_latin': 'A'}, 5: {'name_gu': 'બ', 'name_latin': 'B'}}
    rows = [{'taluka_gu': 'શ', 'tp_no': 11, 'village_gu': 'ભુનીદ્રા', 'dp_no': 21, 'seat': 'શ:11', 'tp_join': 'override'},
            {'taluka_gu': 'શ', 'tp_no': 11, 'village_gu': 'ગાંગડીયા', 'dp_no': 21, 'seat': 'શ:11', 'tp_join': 'override'},
            {'taluka_gu': 'શ', 'tp_no': 4, 'village_gu': 'સંભાલી', 'dp_no': 2, 'seat': 'શ:4', 'tp_join': 'override'}]
    rc.override_rows(rows, got, dps, OVERRIDES)
    assert (rows[0]['dp_no'], rows[0]['seat'], rows[0]['dp_name_latin']) == (5, 'શ:14', 'B')
    assert rows[0]['override_note'] == 'Bhunidra is main TP 13' and rows[1]['dp_no'] == 21
    assert rows[2]['override_note'] == 'A2 TP 4 + 12 = main TP 4/5'


def test_join_overrides_file_is_read_per_district(tmp_path):
    p = tmp_path / 'o.csv'
    p.write_text('district,taluka_gu,annex_tp,village_gu,dp_no,main_tp,note\npanchamahal,શ,4,,2,4/5,n\n'
                 'kheda,ક,1,,1,1,m\n', encoding='utf-8')
    assert [o['note'] for o in rc.load_join_overrides(p, 'panchamahal')] == ['n']
    assert rc.load_join_overrides(tmp_path / 'missing.csv', 'kheda') == []


def test_census_figures_are_masked_in_emitted_text_but_codes_pages_and_seats_stay():
    s = ('main table p7 prints TP 7 Chhapri 11141 with named village Chhapri 5580 (= its Census figure): short; '
         'Census population 0; LGD 524137 has Census code 802618; Census 2011 counted it under Valad; DP 6 is 3 short')
    got = rc.scrub_census(s)
    assert '11141' not in got and '5580' not in got and 'Census population 0' not in got
    assert all(x in got for x in ('p7', 'TP 7', '524137', '802618', 'Census 2011 counted', 'DP 6 is 3 short'))
    assert rc.scrub_census('TP 9 printed 7788 = Kalai 3191 + Pali 2241 (Census 2011) exactly').count('#') == 3
    assert rc.scrub_census('pop 1234 here') == 'pop # here'


def test_no_csv_written_carries_a_census_figure(tmp_path):
    rows = [{'id': 'a', 'evidence': 'TP 3 printed 7727 = 6433 + 1294 (Census) exactly', 'n': 5}]
    rc.write_csv(tmp_path / 'v.csv', rows, ['id', 'evidence', 'n'])
    text = (tmp_path / 'v.csv').read_text()
    assert not any(x in text for x in ('7727', '6433', '1294')) and rc.census_leaks(text) == []
    assert rc.census_leaks('named village 5580 (= its Census figure)') == ['5580']


def test_listed_rows_do_not_block_readiness_and_are_counted():
    rows = [{'status': 'confirmed', 'resolved_by': ''}, {'status': 'listed_no_geometry', 'resolved_by': 'third_look'}]
    res = {'rows': rows, 'bb': {'dps': {1: {}}, 'annex1_rows': 1, 'annex': {('t', 1): 'x'}, 'joins': {('t', 1): {}}},
           'checks': {'population_tp': {}, 'population_dp': {}, 'tp_join': {}, 'village_once_dp': {'shared_unsplit': {}},
                      'unassigned': {'rural_unassigned': [], 'rural_unassigned_not_a_review_candidate': 0},
                      'dp_count': {'ok': True}, 'tp_in_one_dp': {'ok': True},
                      'pass3': {'used': False, 'checked': 0, 'villages_with_seat': 0}}}
    got = rc.summary_row('x', res, [{'geometry': 1, 'properties': {'parts': 1, 'marked': False, 'dp_no': 1}}])
    assert got['listed_no_geometry'] == 1 and got['review'] == 0 and got['ready'] is True


def test_seat_features_draw_swaps_mark_overlaps_and_name_what_is_not_drawn():
    from shapely.geometry import box
    polys = {'1': box(0, 0, 1, 1), '2': box(1, 0, 2, 1), '3': box(2, 0, 3, 1), '4': box(3, 0, 4, 1)}

    def r(i, dp, code, **kw):
        return {'id': i, 'dp_no': dp, 'final_code': code, 'status': 'confirmed', 'village_latin': i, 'no_polygon': False,
                'geometry_from': '', **kw}
    rows = [r('a', 1, '1'), r('b', 1, '2', part=True), r('c', 2, '2', part=True), r('d', 2, '3', geometry_from='4'),
            r('e', 2, '9', no_polygon=True, shared_ok=True), r('f', 1, '9'),
            r('h', 2, '', status='listed_no_geometry')]
    dps = {n: {'name_gu': '', 'name_latin': '', 'taluka_gu': '', 'taluka_latin': '', 'reservation': '', 'total': 1}
           for n in (1, 2)}
    got = rc.seat_geometry({'rows': rows, 'bb': {'dps': dps}, 'lgd': {}}, polys, set())
    feats = {f['properties']['dp_no']: f for f in got}
    assert feats[1]['properties']['shares_a_village'] and feats[2]['properties']['shares_a_village']
    assert feats[2]['properties']['listed_without_geometry'] == 'h'
    assert feats[2]['properties']['villages_listed_no_geometry'] == 1
    assert feats[2]['properties']['villages_drawn'] == 2          # Kheda-style swap: drawn with 4's polygon
    from shapely.geometry import shape
    assert round(shape(feats[2]['geometry']).bounds[2], 6) == 4


def test_a_hamlet_kept_undrawn_in_another_seat_is_no_overlap():
    from shapely.geometry import box
    polys = {'1': box(0, 0, 1, 1), '2': box(1, 0, 2, 1)}
    rows = [{'id': 'a', 'dp_no': 1, 'final_code': '1', 'status': 'confirmed', 'village_latin': 'a'},
            {'id': 'b', 'dp_no': 2, 'final_code': '2', 'status': 'confirmed', 'village_latin': 'b'},
            {'id': 'c', 'dp_no': 2, 'final_code': '1', 'status': 'probable', 'village_latin': 'c', 'no_polygon': True,
             'shared_ok': True}]
    dps = {n: {'name_gu': '', 'name_latin': '', 'taluka_gu': '', 'taluka_latin': '', 'reservation': '', 'total': 1}
           for n in (1, 2)}
    feats = rc.seat_geometry({'rows': rows, 'bb': {'dps': dps}, 'lgd': {}}, polys, set())
    assert not any(f['properties']['shares_a_village'] for f in feats)


def test_json_output_keeps_its_numbers_and_masks_census_figures_only_in_text():
    import json
    obj = {'census_source': 'Census 2011 PCA', 'printed': 36049, 'off': [['DP 3', 28506, 6.3]],
           'note': ['TP 7 printed 11141 = its Census figure']}
    got = json.loads(rc.scrub_json(obj))
    assert got['printed'] == 36049 and got['off'] == [['DP 3', 28506, 6.3]]
    assert '11141' not in got['note'][0] and got['census_source'] == 'Census 2011 PCA'


def test_a_line_break_ends_a_census_clause():
    text = 'Census figures are never written\n25 districts, 40 DP seats, 1234 rows'
    assert rc.scrub_census(text) == text


def test_seat_population_summary_comes_from_the_evidence_check():
    # a village shared with another seat (a hamlet logged on it) makes a seat 'shared': not compared, never 'off'
    found = {'population_seats': {'dp': {'exact': 3, 'close': 1, 'off': 1, 'shared': 2, 'unresolved': 1}},
             'population_off': [{'level': 'dp', 'seat': 4, 'printed': 100, 'diff_band': 'Census sum below printed by 2-5%'},
                                {'level': 'tp', 'seat': 'x:1', 'printed': 5, 'diff_band': 'Census sum above printed by 5-10%'}]}
    got = rc.pop_summary(found, 'dp')
    assert got['compared'] == 5 and got['within'] == 4
    # the difference is a band, never a figure: with the printed figure it would give the Census total away
    assert got['off'] == [['DP 4', 100, 'Census sum below printed by 2-5%']]
    assert got['off_fields'] == ['seat', 'printed', 'census_diff_band']
    assert got['skipped'] == {'shared': 2, 'unresolved': 1}


def test_a_precise_percentage_beside_the_census_is_a_leak_and_is_masked():
    s = 'printed total equals the Census 2011 sum of its villages within 0.16%'
    assert rc.census_leaks(s) == ['0.16%']
    assert '0.16' not in rc.scrub_census(s)
    assert rc.census_leaks('Census sum within 0.5% (the tolerance)') == []
    assert rc.census_leaks('wards 9-12, 25% of seats') == []


def test_strict_scrub_masks_every_figure_in_a_note_but_pages_seats_wards_codes_and_years():
    s = ('LGD Dethli 524138 a stray touching TP 16; TP 16 printed 7590 = 7292 + Dethli 298 exactly; main table p120, '
         'page 7, DP 24, wards 101-104, No. 2, Census 2011, order 2026')
    got = rc.scrub_census(s, strict=True)
    assert not any(x in got for x in ('7590', '7292', ' 298'))
    assert all(x in got for x in ('524138', 'TP 16', 'p120', 'page 7', 'DP 24', 'wards 101-104', 'Census 2011',
                                  'order 2026'))


def test_csv_text_cells_are_scrubbed_strictly_and_number_cells_kept(tmp_path):
    rows = [{'id': 'a', 'evidence': 'printed 7202 = 5960 + 1242 exactly', 'population_2011_printed': 36049}]
    rc.write_csv(tmp_path / 'v.csv', rows, ['id', 'evidence', 'population_2011_printed'])
    text = (tmp_path / 'v.csv').read_text()
    assert '5960' not in text and '1242' not in text and '36049' in text


SPLIT_DP = """#ANNEX1_ROWS 2
1|આહવા-૧|આહવા|અનુસૂચિત જાતિ|આહવા:1:આહવા-૧;આહવા:3:આહવા-૩|100
2|આહવા-૨|આહવા|અનુસૂચિત આદિજાતિ|આહવા:3:આહવા-૩|200
"""


def _split_pass2(p2: Path) -> Path:
    p2.mkdir(parents=True)
    (p2 / 'raw_dp.txt').write_text(SPLIT_DP, encoding='utf-8')
    (p2 / 'dp_seats.csv').write_text('dp_no,dp_name_latin,reservation_en,taluka_latin\n1,Ahva-1,SC,Ahwa\n'
                                     '2,Ahva-2,ST,Ahwa\n', encoding='utf-8')
    (p2 / 'tp_villages.csv').write_text(
        'taluka_gu,taluka_latin,tp_no,tp_name_gu,village_order_no,village_gu,village_latin,part,ward_range\n'
        'આહવા,Ahwa,1,આહવા-૧,1,આહવા,Ahwa,false,\n'
        'આહવા,Ahwa,3,આહવા-૩,1,યુનિટ-૯,Unit-9,false,\n'
        'આહવા,Ahwa,3,આહવા-૩,2,ભવાડી,Bhavadi,false,\n', encoding='utf-8')
    return p2


def test_a_tp_seat_split_between_dp_seats_sends_each_listed_village_to_its_own_dp_seat(tmp_path):
    # Dang: the DP order splits Ahwa TP 3 between DP 1 and DP 2 by population; splits.csv names each village's seat
    p2 = _split_pass2(tmp_path / 'dang')
    plain = rc.backbone(p2)
    splits = [{'district': 'dang', 'row_id': 'Ahwa:3:1', 'dp_no': '1'},
              {'district': 'dang', 'row_id': 'Ahwa:3:2', 'dp_no': '2'}]
    got = rc.backbone(p2, splits=splits)
    by_id = {r['id']: r for r in got['rows']}
    assert (by_id['Ahwa:3:1']['dp_no'], by_id['Ahwa:3:1']['dp_name_latin'], by_id['Ahwa:3:1']['tp_join']) == \
        (1, 'Ahva-1', 'split')
    assert (by_id['Ahwa:3:2']['dp_no'], by_id['Ahwa:3:2']['tp_join']) == (2, 'split')
    assert by_id['Ahwa:1:1'] == next(r for r in plain['rows'] if r['id'] == 'Ahwa:1:1')
    assert {k: v for k, v in got.items() if k != 'rows'} == {k: v for k, v in plain.items() if k != 'rows'}


def test_splits_file_is_read_per_district_and_is_an_input_of_the_digest(tmp_path):
    ctx = {'data': tmp_path}
    assert all('splits' not in p.name for p in rc.inputs_of('dang', ctx))
    assert tmp_path / 'splits.csv' in rc.inputs_of('dang', {**ctx, 'splits': tmp_path / 'splits.csv'})
    (tmp_path / 'splits.csv').write_text('district,row_id,dp_no,page,evidence\ndang,Ahwa:3:1,1,p,e\n'
                                         'jamnagar,X:1:1,2,p,e\n')
    assert [s['row_id'] for s in rc.load_splits(tmp_path / 'splits.csv', 'dang')] == ['Ahwa:3:1']
    assert rc.load_splits(None, 'dang') == [] and rc.load_splits(tmp_path / 'missing.csv', 'dang') == []
