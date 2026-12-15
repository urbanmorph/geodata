"""Tests for constituency_corrections.py."""
from __future__ import annotations

import constituency_corrections as c


def ac(**kw):
    return {'st_name': 'ANDHRA PRADESH', 'st_code': '28', 'State_LGD': 28, 'ac_no': 1, 'ac_name': 'Sirpur',
            'pc_no': 1, 'pc_id': 2801, 'AC_ID': '28001', **kw}


def test_placeholders_are_not_seats_and_old_spellings_are_noted():
    assert c.base_row(ac(ac_no=0, ac_name=' '))['is_seat'] is False
    r = c.base_row(ac(st_name='ORISSA'))
    assert r['st_name'] == 'ODISHA' and 'ORISSA' in r['note'] and r['is_seat'] is True


def test_undivided_andhra_seats_go_to_telangana_and_today_s_andhra_numbers():
    tg = c.correct_assembly_row(ac(ac_no=119, ac_name='Bhadrachalam (ST)', pc_no=17))
    assert (tg['st_name'], tg['st_code'], tg['State_LGD'], tg['ac_no'], tg['AC_ID'], tg['pc_id']) == (
        'TELANGANA', '36', 36, 119, '36119', 3617)
    ap = c.correct_assembly_row(ac(ac_no=294, ac_name='Kuppam', pc_no=42))
    assert (ap['st_name'], ap['ac_no'], ap['AC_ID'], ap['pc_no'], ap['pc_id']) == (
        'ANDHRA PRADESH', 175, '28175', 25, 2825)
    assert '294' in ap['note']
    first = c.correct_assembly_row(ac(ac_no=120, ac_name='Ichchapuram', pc_no=19))
    assert (first['ac_no'], first['pc_no']) == (1, 2)


def test_andhra_placeholders_stay_put():
    r = c.correct_assembly_row(ac(ac_no=0, ac_name=' '))
    assert r['st_name'] == 'ANDHRA PRADESH' and r['ac_no'] == 0


def test_andhra_lok_sabha_seats_renumbered_from_18_to_1():
    r = c.correct_parliament_row({'st_name': 'ANDHRA PRADESH', 'st_code': '37', 'pc_no': 18, 'pc_name': 'ARAKU (ST)',
                                  'pc_id': 3718})
    assert (r['pc_no'], r['pc_id']) == (1, 3701)
    tg = c.correct_parliament_row({'st_name': 'TELANGANA', 'st_code': '36', 'pc_no': 1, 'pc_name': 'ADILABAD(ST)',
                                   'pc_id': 3601})
    assert (tg['pc_no'], tg['note']) == (1, '')


def test_tamil_nadu_70_is_gingee_and_gujarat_city_shapes_say_what_they_cover():
    tn = c.correct_assembly_row(ac(st_name='TAMIL NADU', st_code='33', ac_no=70, ac_name='Vandavasi (SC)'))
    assert tn['ac_name'] == 'Gingee' and 'Vandavasi' in tn['note']
    gj = c.correct_assembly_row(ac(st_name='GUJARAT', st_code='24', ac_no=44, ac_name='Ellisbridge'))
    assert gj['ac_name'] == 'Ellisbridge' and '45 to 56' in gj['note']


def test_dadra_and_daman_seats_belong_to_the_merged_union_territory():
    dd = c.correct_parliament_row({'st_name': 'DAMAN & DIU', 'st_code': '39', 'pc_no': 1, 'pc_name': 'DAMAN & DIU',
                                   'pc_id': 2501})
    dnh = c.correct_parliament_row({'st_name': 'DADRA & NAGAR HAVELI', 'st_code': '39', 'pc_no': 1,
                                    'pc_name': 'DADRA & NAGAR HAVELI', 'pc_id': 2601})
    assert {dd['st_name'], dnh['st_name']} == {c.DNH_DD}
    assert (dd['pc_no'], dnh['pc_no']) == (1, 2)
