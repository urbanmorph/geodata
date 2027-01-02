"""Tests for ists_lines: which row of the official reports a line on the map is."""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ists_lines as il  # noqa: E402


def official(name, status='Under construction', ckm=None, source='CEA', **kw):
    return il.official_row(name=name, status=status, ckm=ckm, source=source, **kw)


def test_a_station_keeps_its_number_however_it_is_written():
    assert il.stations('Bikaner-III - Neemrana-II 765 kV D/c line') == [('bikaner', 3), ('neemrana', 2)]
    assert il.stations('765 kV D/C Bikaner III to Neemrana II TL') == [('bikaner', 3), ('neemrana', 2)]
    assert il.stations('Ananthapuram- II  - Cuddapah 765 kV D/c line') == [('ananthapuram', 2), ('cuddapah', None)]
    assert il.stations('Siot - Samba line along with 80 MVAr reactor at Siot end') == [('siot', None), ('samba', None)]
    assert il.stations('KPS2 (GIS) - Halvad 765 kV D/c line') == [('khavda', 2), ('halvad', None)]


def test_numbers_and_ends_must_agree():
    a = il.stations('Fatehgarh-III – Beawar 765 kV D/c line')
    assert il.likeness(a, il.stations('765 kV D/C Fatehgarh-3 to Beawar Trans. Line')) == 1
    assert il.likeness(a, il.stations('Fatehgarh-II – Beawar 765 kV D/c line')) < il.SURE
    assert il.likeness(il.stations('Solapur - Kolhapur'), il.stations('Solapur PS – Solapur (PG)')) < il.SURE
    assert il.likeness([], a) == 0


def test_voltage_and_loops():
    assert il.voltage('LILO of 400 kV line at 765/400 kV S/s') == 765
    assert il.voltage('Kandla') is None
    assert il.is_loop('LILO of one circuit of Jhangi') and il.is_loop('Loop Out of 400 kV') and not il.is_loop('Jhangi line')


def test_length_agrees_counts_circuits():
    assert il.length_agrees(100, 200, 'A - B 765 kV D/c line')          # two circuits on one route
    assert il.length_agrees(100, 104, 'A - B 765 kV S/c line')
    assert not il.length_agrees(100, 100, 'A - B 765 kV D/c line')
    assert il.length_agrees(100, 400, 'LILO of both circuits of A - B D/c line at C')
    assert il.length_agrees(None, 200, 'x') is None and il.length_agrees(100, None, 'x') is None


def test_a_finished_line_is_taken_as_finished():
    rows = [official('Ramgarh PS- Bhadla-III PS 765kV D/C line', 'Commissioned', 372)]
    m = il.match('Ramgarh - Bhadla - III 765 kV D/C line', 765, 179.4, 'Under Bidding', rows)
    assert m['row'] is rows[0] and m['check'] == il.NAME_AND_LENGTH


def test_an_old_line_between_the_same_ends_is_not_the_planned_one():
    rows = [official('Jalandhar – Samba 400 kV D/C line', 'Commissioned', 270),
            official('400 kV Samba- Jalandhar D/C line', 'Under construction', 277)]
    assert il.match('400 kV Samba- Jalandhar D/C line', 400, 148, 'Under Bidding', rows)['row'] is rows[1]
    assert il.match('400 kV D/C Jalandhar-Samba', 400, 134, 'Commissioned', rows)['row'] is rows[0]


def test_another_voltage_is_another_line():
    rows = [official('Sikar-II –Narela 765 kV D/C line')]
    assert il.match('Sikar-II - Narela 400 kV D/c line', 400, 10, 'Under Bidding', rows) is None


def drawn(gid, line, stage, km=10.0, now='Under construction'):
    return dict(gid=gid, official_id=line, map_status=stage, route_km=km, status_now=now)


def routes(*rows):
    il.mark_earlier_routes(rows)
    return [r['route'] for r in rows]


def test_two_routes_of_one_line():
    assert routes(drawn(1, 'a', 'Under Bidding'), drawn(2, 'a', 'Under Construction'), drawn(3, 'b', 'Under Bidding'),
                  drawn(4, None, 'Under Bidding')) == [il.EARLIER, il.LATEST, il.LATEST, il.LATEST]


def test_two_parts_of_one_loop_are_both_kept():
    assert set(routes(drawn(1, 'a', 'Under Construction'), drawn(2, 'a', 'Under Construction'))) == {il.LATEST}


def test_a_part_does_not_replace_the_whole():
    assert routes(drawn(1, 'a', 'Under Bidding', 258), drawn(2, 'a', 'Under Construction', 120)) == [il.LATEST, il.LATEST]


def test_an_old_line_does_not_replace_the_new_one():
    assert routes(drawn(1, 'a', 'Under Bidding'), drawn(2, 'a', 'Commissioned', now='Commissioned')) == [il.LATEST, il.LATEST]


def test_a_line_one_report_says_is_done_is_done():
    cea = official('Xeldem - Mapusa 400 kV D/c line', report='CEA bid lines being built 2026-11')
    ctuil = official(cea['name'], 'Commissioned', source='CTUIL', report='CTUIL status TBCB WR 2026-11')
    assert il.settle([cea, ctuil]) == [ctuil]
    open_ = official(cea['name'], ckm=277, report=cea['report'])
    assert il.settle([open_, ctuil]) == [open_, ctuil]
    old = official(cea['name'], 'Commissioned', 270, report='CEA bid lines finished 2026-11')
    assert il.settle([cea, old]) == [cea, old]


def test_month():
    assert il.month('Sep - 27') == '2027-09' and il.month('Dec-25') == '2025-12' and il.month('Jan-2014') == '2014-01'
    assert il.month('22-Jul-2028') == '2028-07'
    assert il.month('Completed') is None and il.month('') is None


def test_a_second_line_is_not_the_first():
    first, second = official('Bikaner-III - Neemrana-II 765 kV D/c line', ckm=688), official(
        'Bikaner-III - Neemrana-II 765 kV D/C line (2nd)', ckm=692)
    assert first['key'] != second['key']
    assert il.match('Bikaner III PS - Neemrana II line (2nd Circuit)', 765, 341, 'Under Construction',
                    [first, second])['row'] is second
    assert il.match('765 kV D/C Bikaner III to Neemrana II TL', 765, 338, 'Under Construction',
                    [first, second])['row'] is first


def test_one_line_in_two_reports_has_one_key():
    assert official('KPS2 (GIS) - Halvad 765 kV D/c line')['key'] == official('Halvad – KPS2 765kV D/C line')['key']


def test_a_stopped_line_is_not_still_being_built():
    cea = official('Navinal - Bhuj 765 kV D/c line', ckm=140, report='CEA bid lines being built 2026-11')
    held = official(cea['name'], il.STOPPED, source='CTUIL', report='CTUIL status TBCB WR 2026-11')
    assert il.settle([cea, held]) == [held]
    old_bid = official(cea['name'], il.STOPPED, source='CTUIL', report='CTUIL bidding calendar 2026-07')
    assert il.settle([cea, old_bid]) == [cea]
