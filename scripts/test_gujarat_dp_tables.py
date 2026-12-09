"""Reading the three tables of an order from OCR'd page records: which table is which, and their rows.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_tables.py -q
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import tables  # noqa: E402

DIG = re.compile(r'[૦-૯0-9]')


def T(rows: list[list], above: str = '', width: int = 1400, x0: int = 200) -> dict:
    """A table record like ocr.read_page makes. Each row lists its cells' texts, one per column; None continues
    the cell above (a merged cell), and a ('text', n) pair spans n columns."""
    ncols = max(sum(c[1] if isinstance(c, tuple) else 1 for c in r) for r in rows)
    cols = [x0 + i * width // ncols for i in range(ncols + 1)]
    cells, open_ = [], {}
    for r, row in enumerate(rows):
        c = 0
        for v in row:
            span = v[1] if isinstance(v, tuple) else 1
            text = v[0] if isinstance(v, tuple) else v
            if text is None:
                open_[c]['r1'] = r
            else:
                cell = {'r0': r, 'r1': r, 'c0': c, 'c1': c + span - 1, 'text': text,
                        'digits': ''.join(DIG.findall(text))}
                cells.append(cell)
                open_[c] = cell
            c += span
    return {'rows': [100 + 50 * i for i in range(len(rows) + 1)], 'cols': cols, 'above': above, 'cells': cells}


def P(page: int, *tabs: dict, text: str = '') -> dict:
    return {'page': page, 'text': text, 'tables': list(tabs)}


A2_HEAD = ['અ.નં.', 'તાલુકા પંચાયત મતદાર મંડળનું નામ', ('તાલુકા પંચાયત મતદાર મંડળમાં સમાવિષ્ટ ગામનું નામ', 2)]
MAIN_HEAD = ['જિલ્લા પંચાયત મતદાર મંડળનો ક્રમાંક', '', 'તાલુકા પંચાયત', 'ગામની વસ્તી', 'વસ્તી', 'જાતિ', '',
             'આદિજાતિ', '', 'ખાસ', 'ખાસ']
A1_HEAD = ['અ.નં.', 'જિલ્લા પંચાયતનું નામ', 'સામાન્‍ય ક્રમાંક', 'મતદાર મંડળનું નામ', 'તાલુકાનું નામ',
           'અનુસૂચિત જાતિ', 'અનુસૂચિત આદિજાતિ', 'ફાળવવામાં આવેલ બેઠકનો પ્રકાર']


def annex2_merged():
    return T([A2_HEAD,
              ['૧', 'અડવાણા', '૧', 'અડવાણા'],
              [None, None, '૨', 'ભેટકડી'],
              ['ધ!', 'બળેજ', '૧', 'બળેજ'],              # seat 2 misread: the sequence wins
              [None, None, '૨', 'મોચા'],
              ['૯', 'માધવપુર-૧', '૧', 'માધવપુર વોર્ડ નં.૧ થી ૭']],     # 3 read as 9
             above='અનુસૂચિ - ર ... તાલુકા પંચાયતઃ પોરબંદર')


def test_annex2_reads_seats_villages_and_the_taluka_label():
    seats, issues = tables.read_annex2([(9, 0, annex2_merged())])
    assert [(s.taluka_label, s.no, s.name) for s in seats] == [
        ('પોરબંદર', 1, 'અડવાણા'), ('પોરબંદર', 2, 'બળેજ'), ('પોરબંદર', 3, 'માધવપુર-૧')]
    assert [v.text for v in seats[0].villages] == ['અડવાણા', 'ભેટકડી']
    assert [v.printed_no for v in seats[0].villages] == [1, 2]
    assert seats[2].villages[0].text == 'માધવપુર વોર્ડ નં.૧ થી ૭'
    assert [i['issue'] for i in issues] == ['Annexure-2 taluka block 1: seat number read 9, expected 3 (used)']


def test_annex2_one_row_per_village_style_starts_a_seat_where_its_number_is_written():
    t = T([A2_HEAD, ['૧', 'અગારા(રે)', '૧', 'અગારા(રે)'], ['', '', '૨', 'હાંડી'], ['', '', '૩', 'ભુતખેડી'],
           ['૨', 'છાપરવાડ', '૧', 'છાપરવાડ'], ['', '', '૨', 'ઝરોલા(રે)']], above='તાલુકા પંચાયત : સીંગવડ')
    seats, _ = tables.read_annex2([(20, 0, t)])
    assert [(s.no, len(s.villages)) for s in seats] == [(1, 3), (2, 2)]


def test_a_seat_carries_on_over_a_page_break_and_a_new_label_starts_a_new_taluka():
    p1 = annex2_merged()
    p2 = T([['', '', '૨', 'મૂળ માધવપુર'], ['૪', 'મંડેર', '૧', 'પાતા']])      # opens mid-seat
    p3 = T([A2_HEAD, ['૧', 'અમરદડ-૧', '૧', 'અમરદડ વોર્ડ નં. ૧ થી ૭']], above='તાલુકા પંચાયતઃ રાણાવાવ')
    seats, _ = tables.read_annex2([(9, 0, p1), (10, 0, p2), (11, 0, p3)])
    assert [(s.taluka_label, s.no) for s in seats] == [('પોરબંદર', 1), ('પોરબંદર', 2), ('પોરબંદર', 3),
                                                       ('પોરબંદર', 4), ('રાણાવાવ', 1)]
    assert [v.text for v in seats[2].villages] == ['માધવપુર વોર્ડ નં.૧ થી ૭', 'મૂળ માધવપુર']
    assert seats[4].block == 1 and seats[0].block == 0


def test_a_taluka_caption_inside_the_table_is_read():
    t = T([[('અનુસૂચિ - ૨', 4)], [('તાલુકા પંચાયતનું નામ : અબડાસા', 4)], A2_HEAD, ['૧', 'બાંડીયા', '૧', 'બાંડીયા']])
    seats, _ = tables.read_annex2([(17, 0, t)])
    assert [(s.taluka_label, s.no, s.name) for s in seats] == [('અબડાસા', 1, 'બાંડીયા')]


def test_main_table_reads_dp_seats_their_tp_seats_and_populations():
    t = T([MAIN_HEAD,
           ['૧', 'અડવાણા, તા. પોરબંદર', '૧-અડવાણા', '૫૭૩૬', '૮૦૭૦', '', '', '', '', '', ''],
           [None, None, 'ર૧-રોજીવાડા', '૨૨૧૫', '૮૮૭૦', '', '', '', '', '', ''],
           [None, None, 'ક્જઞ', '', '૧૬૯૪૦', '', '', '', '', '૧૮', '૧૩'],     # the total row, garbled
           ['ર', 'અમરદડ, તા. રાણાવાવ', '૧-અમરદડ-૧', '૫૮૭૨', '૪૧૧૩', '', '', '', '', '', ''],
           [None, None, 'ર-અમરદડ-૨', None, '૩૯૬૭', '', '', '', '', '', ''],
           [None, None, 'કબલ', '', '૫૦૦', '', '', '', '', '', ''],               # a garbled TP row, no ranks
           [None, None, 'કુલ', '', '૮૦૮૦', '', '', '', '', '', '']])
    dps, _ = tables.read_main([(2, 0, t)])
    assert [(d.no, d.name, d.taluka_label, d.population) for d in dps] == [
        (1, 'અડવાણા', 'પોરબંદર', 16940), (2, 'અમરદડ', 'રાણાવાવ', 8080)]
    assert [(tp.no, tp.name, tp.population) for tp in dps[0].tps] == [(1, 'અડવાણા', 8070), (21, 'રોજીવાડા', 8870)]
    assert [(tp.no, tp.name) for tp in dps[1].tps] == [(1, 'અમરદડ-૧'), (2, 'અમરદડ-૨'), (None, 'કબલ')]


def test_annex1_reads_each_seat_with_its_taluka_and_reservation():
    t = T([A1_HEAD, ['૧', '૨', '૩(૧)', '૩(૨)', '૩(૩)', '૪(૧)', '૪(૨)', '૫'],
           ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી'],
           ['', '', 'દુ', 'દેગામ', 'પોરબંદર', '૧૦', '૧૬', 'સા.શૈ.પછાતવર્ગ સ્ત્રી'],
           ['', '', '૩', 'બખરલા', 'પોરબંદર', '૧૧', '૫', 'અનુસૂચિત જાતિ']])
    rows, _ = tables.read_annex1([(7, 0, t)])
    assert [(r.no, r.name, r.taluka_label, r.reservation) for r in rows] == [
        (1, 'અડવાણા', 'પોરબંદર', 'General (woman)'), (2, 'દેગામ', 'પોરબંદર', 'SEBC (woman)'),
        (3, 'બખરલા', 'પોરબંદર', 'Scheduled Caste')]


def test_classify_finds_each_table_and_stops_at_an_appended_order():
    summary = T([['જિલ્લા પંચાયતનું નામ', 'કુલ બેઠકો'] + [''] * 8])
    main = T([MAIN_HEAD, ['૧', 'અડવાણા, તા. પોરબંદર', '૧-અડવાણા'] + [''] * 8])
    main2 = T([['', '', '૩-બળેજ'] + [''] * 8])
    lists = T([['મતદાર મંડળનો નંબર', 'મતદાર મંડળનું નામ', 'તાલુકાનું નામ', 'ફાળવવાની બેઠકનો પ્રકાર']])
    a1 = T([A1_HEAD, ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી']])
    a2 = annex2_merged()
    a2b = T([['', '', '૨', 'મોચા']])
    appended = T([['જિલ્લાનું નામ', 'તાલુકા પંચાયતનું નામ', 'કુલ બેઠકો'] + [''] * 8])
    recs = [P(1, summary), P(2, main), P(3, main2), P(4, lists), P(7, a1), P(9, a2), P(10, a2b), P(31, appended),
            P(32, T([A2_HEAD]))]
    kinds = tables.classify(recs)
    assert kinds == {'main': [(2, 0), (3, 0)], 'annex1': [(7, 0)], 'annex2': [(9, 0), (10, 0)]}


def test_the_map_on_the_last_page_is_not_a_table_and_garbage_rows_are_dropped():
    a2 = annex2_merged()
    legend = T([['', '', '1-&4પથ08', '1૯૦૯1૦ [ |] પાઇ 2ા0૦ાઢ)થાં ડયા 2400૦02)/40 5૦૭ £]'],
                ['', '', '', '1-&4પથ08 [_ ]2-£2ાતટત']])
    kinds = tables.classify([P(9, a2), P(15, legend)])
    assert kinds['annex2'] == [(9, 0)]
    noisy = T([A2_HEAD, ['૧', 'અડવાણા', '૧', 'અડવાણા'], ['', '', '૨', '2ા0૦ાઢ)થાં 2400૦02)/40 5૦૭ £] 1-&4']])
    seats, _ = tables.read_annex2([(9, 0, noisy)])
    assert [v.text for v in seats[0].villages] == ['અડવાણા']


def test_annex1_without_a_serial_column_reads_from_the_right():
    t = T([A1_HEAD[1:], ['પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી']])
    rows, _ = tables.read_annex1([(11, 0, t)])
    assert [(r.no, r.name, r.taluka_label, r.sc_rank, r.reservation) for r in rows] == [
        (1, 'અડવાણા', 'પોરબંદર', 18, 'General (woman)')]


def test_a_reservation_list_naming_a_seat_with_gam_is_not_annex2():
    lst = T([['મતદાર મંડળનો સામાન્‍ય ક્રમાંક', 'મતદાર મંડળનું નામ', 'તાલુકાનું નામ', 'ફાળવવામાં પ બેઠકનો'],
             ['ક', 'બામણગામ', 'આંકલાવ', 'સામાન્‍ય સ્ત્રી']])
    a1 = T([A1_HEAD, ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી']])
    kinds = tables.classify([P(9, lst), P(13, a1), P(15, annex2_merged()), P(30, T([['']]))])
    assert kinds == {'main': [], 'annex1': [(13, 0)], 'annex2': [(15, 0)]}


def test_a_dp_name_and_its_taluka_on_separate_row_cells_are_one_seat():
    t = T([MAIN_HEAD,
           ['પ', 'ભાદરણ', '૩-ભાદરણ', '૯૨૭૩', '૯૨૭૩', '', '', '', '', '', ''],
           ['', 'તા.બોરસદ', '૪-ભાદરણીયા', '૩૯૦૧', '૬૮૦૩', '', '', '', '', '', ''],
           ['', '', 'કુલ', '', '૧૬૦૭૬', '', '', '', '', '૮', '૬']])
    dps, _ = tables.read_main([(3, 0, t)])
    assert [(d.name, d.taluka_label, [tp.no for tp in d.tps]) for d in dps] == [('ભાદરણ', 'બોરસદ', [3, 4])]


def test_a_taluka_caption_written_with_a_dash_is_read():
    t = T([A2_HEAD, ['૧', 'ભાણમેર', '૧', 'ભાણમેર']], above='તાલુકા પંચાયતનું નામ -ભિલોડા')
    seats, _ = tables.read_annex2([(14, 0, t)])
    assert seats[0].taluka_label == 'ભિલોડા'


def test_a_seat_number_misread_as_1_mid_table_does_not_start_a_taluka():
    t = T([A2_HEAD, ['૧', 'અડવાણા', '૧', 'અડવાણા'], ['૧', 'બળેજ', '૧', 'બળેજ'], ['૩', 'મોચા', '૧', 'મોચા']],
          above='તાલુકા પંચાયતઃ પોરબંદર')
    seats, _ = tables.read_annex2([(9, 0, t)])
    assert [(s.block, s.no) for s in seats] == [(0, 1), (0, 2), (0, 3)]


def test_a_new_table_restarting_at_1_without_a_caption_is_a_new_taluka():
    t1 = T([A2_HEAD, ['૧', 'અડવાણા', '૧', 'અડવાણા'], ['૨', 'બળેજ', '૧', 'બળેજ']], above='તાલુકા પંચાયતઃ પોરબંદર')
    t2 = T([A2_HEAD, ['૧', 'અમરદડ', '૧', 'અમરદડ']])
    seats, issues = tables.read_annex2([(9, 0, t1), (9, 1, t2)])
    assert [(s.block, s.taluka_label, s.no) for s in seats] == [(0, 'પોરબંદર', 1), (0, 'પોરબંદર', 2), (1, None, 1)]


@pytest.mark.parametrize('text, label', [
    ('તાલુકા પંચાયતઃ પોરબંદર', 'પોરબંદર'), ('તાલુકા પંચાયતનું નામ : અબડાસા', 'અબડાસા'),
    ('તાલુકા પંચાયતનું નામ -ભિલોડા', 'ભિલોડા'), ('... ગામોની યાદી તાલુકા પંચાચત : આણંદ', 'આણંદ'),
    ('તાલુકા પચાયત : તારાપુર', 'તારાપુર'), ('| તાલુકા પંચાયત,: પાલનપુર ફી', 'પાલનપુર ફી'),
    ('તાલુકા પંચાયત દાંતા', 'દાંતા'), ('તાલુકા પંચાયત્\u200c : ડીસા', 'ડીસા'),
    ('તાલુકો પંચાયત ગાંધીનગર અ.નં. તાલુકા પંચાયત મતદાર મંડળનું નામ', 'ગાંધીનગર'),
    ('તાલુકો: કલોલ અ.નં. તાલુકા પંચાયત મતદાર મંડળનું નામ', 'કલોલ'),
    ('જિલ્લા પંચાયતની તાલુકા પંચાયતોના મતદાર મંડળો તથા તેમાં સમાવિષ્ટ ગામોની યાદી', None),
    ('અ.નં. તાલુકા પંચાયત મતદાર મંડળનું નામ', None),
    ('અ.નં. તાલુકા પંચાયત મતદ્દાર મંડળનું નામ', None), ('કચ્છ જિલ્લા પંચાયતની તાલુકાવાર તાલુકા પંચાયતોના', None),
    ('તાલુકા પંચાયતના મતદાર', None), ('તાલુકા પ મંડળનું', None),
])
def test_taluka_captions_in_their_many_spellings(text, label):
    assert tables._label(text) == label


def test_a_caption_mid_run_does_not_restart_the_numbering():
    t1 = T([A2_HEAD, ['૧', 'અડવાણા', '૧', 'અડવાણા'], ['૨', 'બળેજ', '૧', 'બળેજ']], above='તાલુકા પંચાયતઃ પોરબંદર')
    t2 = T([A2_HEAD, ['૩', 'મોચા', '૧', 'મોચા']], above='તાલુકા પાત ગદર')
    seats, issues = tables.read_annex2([(9, 0, t1), (10, 0, t2)])
    assert [(s.block, s.no) for s in seats] == [(0, 1), (0, 2), (0, 3)]


def test_a_village_numbered_2_or_more_never_starts_a_seat_even_under_a_stray_rule():
    t = T([A2_HEAD, ['૧', 'ભુવડ', '૧', 'ભુવડ'], ['', '', '૨', 'ચાંદ્રોડા'], ['', '', '૩', 'મથડા'],
           ['', 'ચાંદ્રાણી', '૧', 'ચાંદ્રાણી'], ['', '', '', 'કોટડા']], above='તાલુકા પંચાયતઃ અંજાર')
    for c in t['cells']:          # a stray rule cuts the seat columns into two-row cells
        if c['c0'] < 2 and c['r0'] in (2, 4):
            c['r1'] = c['r0'] + 1
    t['cells'] = [c for c in t['cells'] if not (c['c0'] < 2 and c['r0'] in (3, 5))]
    seats, _ = tables.read_annex2([(22, 0, t)])
    assert [(s.no, [v.text for v in s.villages]) for s in seats] == [
        (1, ['ભુવડ', 'ચાંદ્રોડા', 'મથડા']), (2, ['ચાંદ્રાણી', 'કોટડા'])]


def test_a_stray_rule_mid_annex2_does_not_end_it():
    a1 = T([A1_HEAD, ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી']])
    stray = T([['૨૪', 'તાડવા', '', '', '૧', 'તાડવા', '']])           # 7 columns: two stray rules
    after = T([['', '', '૨', 'ગમાણી']])
    kinds = tables.classify([P(11, a1), P(13, annex2_merged()), P(15, stray), P(16, after), P(31, T([['']]))])
    assert kinds['annex2'] == [(13, 0), (15, 0), (16, 0)]


def test_an_annex1_seat_whose_reservation_is_unreadable_is_kept_and_flagged():
    t = T([A1_HEAD, ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી'],
           ['', '', '૨', 'અમરદડ', 'રાણાવાવ', '૪', '૪', 'ક્ષ્ઞ'],
           ['', '', '૩', 'બખરલા', 'પોરબંદર', '૧૧', '૫', 'સામાન્ય સ્ત્રી']])
    rows, issues = tables.read_annex1([(7, 0, t)])
    assert [(r.no, r.name, r.reservation) for r in rows] == [
        (1, 'અડવાણા', 'General (woman)'), (2, 'અમરદડ', ''), (3, 'બખરલા', 'General (woman)')]
    assert any('reservation' in i['issue'] for i in issues)


def test_annex1_rows_left_on_the_next_page_with_faint_left_rules_continue_it():
    a1 = T([A1_HEAD, ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી']])
    tail = T([['૨', 'અમરદડ', 'રાણાવાવ', '૪', '૪', 'સામાન્ય સ્ત્રી']])
    kinds = tables.classify([P(17, a1), P(18, tail), P(19, annex2_merged()), P(40, T([['']]))])
    assert kinds['annex1'] == [(17, 0), (18, 0)]


def test_annex1_with_its_reservation_column_outside_the_rules_and_a_skipped_row():
    a1 = T([A1_HEAD, ['૧', 'પોરબંદર', '૧', 'અડવાણા', 'પોરબંદર', '૧૮', '૧૩', 'સામાન્ય સ્ત્રી'],
            ['', '', '૨', 'અમરદડ', 'રાણાવાવ', '૪', '૪', 'સામાન્ય સ્ત્રી']])
    tail = T([['', '૪', 'બળેજ', 'પોરબંદર', '૧૬', '૭']])       # the reservation column lies past the rules found
    rows, issues = tables.read_annex1([(17, 0, a1), (18, 0, tail)])
    assert [(r.no, r.name, r.taluka_label, r.sc_rank, r.st_rank, r.reservation) for r in rows] == [
        (1, 'અડવાણા', 'પોરબંદર', 18, 13, 'General (woman)'), (2, 'અમરદડ', 'રાણાવાવ', 4, 4, 'General (woman)'),
        (4, 'બળેજ', 'પોરબંદર', 16, 7, '')]
    assert any('no row read for seat 3' in i['issue'] for i in issues)
