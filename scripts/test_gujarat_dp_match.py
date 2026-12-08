"""Matching the order's Gujarati village names to LGD villages and its taluka names to LGD sub-districts.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_match.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import match  # noqa: E402

LGD = [
    {'code': '1', 'name': 'Advana', 'subdistrict': 'Porbandar', 'category': 'Rural', 'census2011': '514168'},
    {'code': '2', 'name': 'Bhetkadi', 'subdistrict': 'Porbandar', 'category': 'Rural', 'census2011': '514167'},
    {'code': '3', 'name': 'Miyani', 'subdistrict': 'Porbandar', 'category': 'Rural', 'census2011': ''},
    {'code': '4', 'name': 'Tukda Miyani', 'subdistrict': 'Porbandar', 'category': 'Rural', 'census2011': ''},
    {'code': '5', 'name': 'Madhavpur', 'subdistrict': 'Porbandar', 'category': 'Rural', 'census2011': ''},
    {'code': '6', 'name': 'Amardad', 'subdistrict': 'Ranavav', 'category': 'Rural', 'census2011': ''},
    {'code': '7', 'name': 'Sinhjhar Nes', 'subdistrict': 'Ranavav', 'category': 'Rural', 'census2011': ''},
    {'code': '8', 'name': 'Kantela', 'subdistrict': 'Porabandar City', 'category': 'Rural', 'census2011': ''},
    {'code': '9', 'name': 'Advana', 'subdistrict': 'Ranavav', 'category': 'Rural', 'census2011': ''},
]


def test_taluka_names_find_their_lgd_subdistrict():
    m = match.Matcher(LGD)
    assert m.taluka('પોરબંદર')[0] == 'Porbandar'
    assert m.taluka('રાણાવાવ')[0] == 'Ranavav'


def test_a_village_matches_exactly_within_its_taluka():
    m = match.Matcher(LGD)
    r = m.match('અડવાણા', 'Porbandar')
    assert (r.lgd_code, r.method) == ('1', 'close') and r.score > 0.85
    r = m.match('ભેટકડી', 'Porbandar')
    assert r.lgd_code == '2'


def test_ocr_confusing_gha_and_dha_still_matches():
    r = match.Matcher(LGD).match('માઘવપુર', 'Porbandar')
    assert r.lgd_code == '5' and r.score >= 0.95


def test_a_name_printed_with_its_silent_medial_a_matches_closely():
    lgd = LGD + [{'code': '20', 'name': 'Oddar', 'subdistrict': 'Porbandar', 'category': 'Rural', 'census2011': ''}]
    r = match.Matcher(lgd).match('ઓડદર', 'Porbandar')
    assert r.lgd_code == '20' and r.score >= match.CLOSE


def test_a_split_village_keeps_its_ward_range():
    r = match.Matcher(LGD).match('માધવપુર વોર્ડ નં.૧ થી ૭', 'Porbandar')
    assert (r.lgd_code, r.part, r.wards) == ('5', True, '1-7')


def test_a_nes_hamlet_is_matched_district_wide():
    r = match.Matcher(LGD).match('સિંહઝર નેસ', 'Porbandar')
    assert r.lgd_code == '7'


def test_an_alias_wins_and_says_so():
    m = match.Matcher(LGD, aliases={('Porbandar', 'katila'): 'Kantela'})
    r = m.match('કાટીલા', 'Porbandar')
    assert (r.lgd_code, r.method) == ('8', 'alias')


def test_an_alias_also_catches_a_near_spelling_of_its_order_name():
    m = match.Matcher(LGD, aliases={('Ranavav', 'ranakandorana'): 'Amardad'})
    r = m.match('રાણાક્ડોરણા વોર્ડ નં. ૭ થી ૧૨', 'Ranavav')
    assert (r.lgd_code, r.method, r.part) == ('6', 'alias', True)


def test_the_reviewed_alias_table_loads_by_district():
    a = match.load_aliases(district='Porbandar')
    assert a[('Ranavav', 'ranakandorana')] == 'Kandorna-Rana'
    assert match.load_aliases(district='Nowhere') == {}


def test_nothing_alike_is_unmatched():
    r = match.Matcher(LGD).match('ઝઝઝઝઝ', 'Porbandar')
    assert r.method == 'unmatched' and r.lgd_code == ''


def test_assignment_gives_each_village_one_seat_unless_the_order_splits_it():
    m = match.Matcher(LGD)
    rows = [('Porbandar', 'મીયાણી'), ('Porbandar', 'ટુકડા મીયાણી'), ('Porbandar', 'મીયાણી'),
            ('Porbandar', 'માધવપુર વોર્ડ નં.૧ થી ૭'), ('Porbandar', 'માધવપુર વોર્ડ નં.૮ થી ૧૦')]
    got = match.assign(m, rows)
    assert [g.lgd_code for g in got[:2]] == ['3', '4']
    assert (got[2].lgd_code, got[2].method) == ('3', 'duplicate')
    assert [g.lgd_code for g in got[3:]] == ['5', '5']


def test_a_village_found_only_in_another_taluka_says_so():
    r = match.Matcher(LGD).match('અમરદડ', 'Porbandar')
    assert (r.lgd_code, r.method) == ('6', 'other_taluka')


def _v(code, name, sd='Deodar'):
    return {'code': code, 'name': name, 'subdistrict': sd, 'category': 'Rural', 'census2011': ''}


QUAL = [_v('30', 'Kotda'), _v('31', 'Kotda Deodar'), _v('32', 'Kotda Forna'), _v('33', 'Manpura Jalodha'),
        _v('34', 'Manpura Dhunsol'), _v('35', 'Vasna (Vatam)'), _v('36', 'Vasna'), _v('37', 'Khadol (Haldari)'),
        _v('38', 'Undach Vaniya Faliya'), _v('39', 'Undach Luhar Faliya'), _v('40', 'Devpura (Talsari)'),
        _v('41', 'Devpura (Suigam)')]


def test_a_bracketed_abbreviation_matches_the_lgd_qualifier_by_its_first_letters():
    m = match.Matcher(QUAL)
    for printed, code in (('કોટડા (દિ)', '31'), ('કોટડા (ફો)', '32'), ('માનપુરા (જા)', '33'), ('માનપુરા(ધુ)', '34'),
                          ('વાસણા(વા)', '35'), ('ખડોલ (હ)', '37'), ('ઉંડાચ વા. ફ.', '38'), ('ઉંડાચ લુ. ફ.', '39'),
                          ('દેવપુરા ત.', '40'), ('દેવપુરા(સુ)', '41')):
        r = m.match(printed, 'Deodar')
        assert (printed, r.lgd_code, r.method) == (printed, code, 'qualifier')


def test_a_bare_name_still_takes_the_bare_village_and_an_unknown_qualifier_falls_back():
    m = match.Matcher(QUAL)
    assert m.match('કોટડા', 'Deodar').lgd_code == '30'
    r = m.match('વાસણા(પોં)', 'Deodar')            # no LGD Vasna qualifier starts with p: the ordinary match
    assert r.method != 'qualifier' and r.lgd_code == '36'


def test_two_lgd_villages_fitting_one_abbreviation_are_not_picked_between():
    m = match.Matcher(QUAL + [_v('42', 'Kotda Dhima')])
    assert m.match('કોટડા (દિ)', 'Deodar').method != 'qualifier'


def test_ocr_confusing_ya_and_cha_still_matches():
    m = match.Matcher([_v('50', 'Bhachali', 'Vav'), _v('51', 'Kamboya', 'Vav')])
    for printed, code in (('ભાયલી', '50'), ('કંબોચા', '51')):
        r = m.match(printed, 'Vav')
        assert r.lgd_code == code and r.score >= match.CLOSE
