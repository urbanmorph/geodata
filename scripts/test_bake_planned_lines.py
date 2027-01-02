"""planned_transmission_lines: how a report's table row and a line's new columns are read.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_planned_lines.py -q"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_planned_lines as b  # noqa: E402
import ists_lines as il  # noqa: E402
import pipeline  # noqa: E402
import survey_layers as sl  # noqa: E402


def test_only_completed_means_finished():
    row = ['1', 'A - B 400 kV D/c line', 'TL', '400', 'Sep-26', 'Commissioning of line is matching with C', 'X Ltd', 'WR']
    assert b.ctuil_status(1, row, 'CTUIL status TBCB WR 2026-11')['status'] == il.BUILDING
    row[5] = 'Completed'
    assert b.ctuil_status(1, row, 'CTUIL status TBCB WR 2026-11')['status'] == il.COMMISSIONED


def test_a_scheme_row_is_not_a_line():
    assert b.cea_building(1, ['3', 'Scheme with a line'] + [''] * 15, 'CEA') is None
    assert b.cea_building(1, ['', 'A - B 400 kV D/c line', 'X', '1,020'] + [''] * 13, 'CEA')['ckm'] == 1020


def test_a_line_in_the_reports_takes_their_status():
    r = il.official_row(name='A - B 765 kV D/c line', status=il.COMMISSIONED, source='CEA', ckm=20.0, agency='X',
                        report='CEA bid lines finished 2026-11', due_first='2026-01', due_now=None, finished='2026-02')
    c = b.compared({'gid': 1, 'map_status': 'Under Bidding', 'km': 10.04}, {'row': r, 'check': il.NAME_AND_LENGTH})
    assert (c['status_now'], c['status_from']) == (il.COMMISSIONED, 'CEA, November 2026')
    assert (c['finished'], c['due']) == ('2026-02', None)


def test_a_line_not_in_them_keeps_the_maps_and_says_so():
    c = b.compared({'gid': 1, 'map_status': 'Under Construction', 'km': 1}, None)
    assert (c['status_now'], c['status_from'], c['official_id']) == (il.BUILDING, b.MAP_ONLY, None)


def test_the_reviewed_files_agree_with_each_other():
    rows = b.official_rows()
    for gid, hand in b.reviewed().items():
        assert hand['why'], gid
        for part in hand['official_name'].split(b.PARTS):
            assert any(r['name'].startswith(part) for r in rows), gid
    assert all(b.report_name(r['report']) for r in rows)


def test_a_charged_line_is_finished_even_in_the_report_of_lines_being_built():
    def status(length, remark):
        return b.cea_building(1, ['', 'A - B 400 kV D/c line', 'X', length] + [''] * 12 + [remark], 'CEA')['status']
    for said in ('TL Charged on 08.08.2026', 'Line charged on 26.03.2026', 'Charged on 31.03.2025', 'TL Completed',
                 'Deemed COD declared w.e.f 19-11-2024', 'First Circuit Charged: 11-Oct-26 & Second Circuit Charged: 12-Oct-26'):
        assert status('', said) == il.COMMISSIONED, said
    for said in ('Check Survey completed.', 'Physically completed. Line charging is expected', 'Land registration completed', ''):
        assert status('', said) == il.BUILDING, said
    assert status('20', 'TL Completed') == il.BUILDING


def test_a_bay_is_not_a_line():
    assert b.line_name('Ext. at Maheshwaram (PG) SS, 2no. 765kV Line bays') is None
    assert b.line_name('Extension of Essar-Lakadia 400 kV D/C line up to Jam Khambhaliya PS')
    assert b.line_name('PPSac.hora PS - Rajgarh(PG) 400 kV D/c line').startswith('Pachora PS')


def test_only_the_newest_month_of_a_report_is_read():
    old, new, other = (Path(f'{n}.pdf') for n in ('CEA x 2026-10', 'CEA x 2026-11', 'CTUIL y 2026-07'))
    assert b.newest([new, old, other]) == [new, other]


def _straight(tmp_path, ckm, status=il.BUILDING, drawn=()):
    f = tmp_path / 'straight.csv'
    f.write_text('name,kv,from_station,to_station,official_name\nParli New – Bidar,765,Parli New,Bidar,P - B 765 kV D/c line\n')
    row = il.official_row(name='P - B 765 kV D/c line', status=status, source='CEA', ckm=ckm, agency='X',
                          report='CEA bid lines being built 2026-11', due_first=None, due_now='2027-10', finished=None)
    return b.straight_lines(pipeline.make_con(), [row], {row['key']} if drawn else set(), f)


def test_a_line_with_no_route_is_drawn_from_end_to_end_and_says_so(tmp_path):
    r, = _straight(tmp_path, 240.0)
    assert r['wkt'].startswith('LINESTRING (76.3588 18.6083') and r['voltage'] == '765 kV'
    assert (r['route'], r['shown_as'], r['status_now'], r['route_km']) == (il.STRAIGHT, b.NO_ROUTE, il.BUILDING, None)


def test_a_line_that_is_finished_or_has_a_route_is_not_drawn_straight(tmp_path):
    assert _straight(tmp_path, 240.0, il.COMMISSIONED) == [] and _straight(tmp_path, 240.0, drawn=True) == []


def test_a_length_that_does_not_fit_the_two_ends_stops_the_bake(tmp_path):
    with pytest.raises(SystemExit, match='end to end'):
        _straight(tmp_path, 500.0)


def test_every_straight_line_has_both_its_ends():
    at = {r['station']: r for r in sl.read_csv(b.STATIONS)}
    assert all(r['source'] and r['url'].startswith('https://') for r in at.values())
    used = {r[k] for r in sl.read_csv(b.STRAIGHT) for k in ('from_station', 'to_station')}
    assert used == set(at)


def _building(remark, towers=('', '', '', '')):
    row = ['', 'A - B 765 kV D/c line', 'X', '140', '', '', 'Mar-25', 'Mar-28', 'Mar - 28', *towers, '', '', '', remark]
    return b.cea_building(1, row, 'CEA bid lines being built 2026-11')


def test_a_stopped_project_is_not_under_construction():
    assert _building('Engineering work in progress. Work on hold. It stands deferred indefinitely')['status'] == il.STOPPED
    assert _building('b) Stringing on hold (9 kms) : Churu (4 kms)')['status'] == il.BUILDING
    assert _building('4 km due to non-finalization of termination point')['status'] == il.BUILDING
    row = ['', 'A - B 400 kV D/c line', 'TL', '400', '31-Dec-2026', 'TSA has been Terminated', 'X Ltd', 'NER']
    got = b.ctuil_status(1, row, 'CTUIL')
    assert (got['status'], got['due_first']) == (il.STOPPED, '2026-12')
    row[5] = 'On Hold'
    assert b.ctuil_status(1, row, 'CTUIL')['status'] == il.STOPPED


def test_a_bid_on_hold_stays_on_hold_over_the_page():
    def scheme(no, scope, remark=''):
        return [no, scope, '', '', '', '', remark]
    rows = b.with_remarks([(10, scheme('4', '• A - B 765 kV D/c line', 'Bidding- On Hold')),
                           (11, scheme('Sr. No.', '', 'Remarks')),
                           (11, scheme('', '• C - D 765 kV D/c line')), (11, scheme('5', '• E - F 765 kV D/c line'))])
    assert [x['status'] for p, r in rows for x in b.bidding(p, r, 'CTUIL')] == [il.STOPPED, il.STOPPED, il.BIDDING]


def test_tower_progress_is_read():
    got = _building('', ('336', '329.00', '241', '26.00'))
    assert [got[c] for c in b.PROGRESS] == [336, 329, 241, 26.0]
    assert [_building('')[c] for c in b.PROGRESS] == [None] * 4


def test_a_line_listed_in_two_parts_is_their_sum():
    rows = [il.official_row(name=n, status=il.BUILDING, source='CEA', ckm=c, agency='X', report='CEA x 2026-11')
            for n, c in (('Panchkula - Point PW 400 kV D/c', 180.0), ('Point PW - Wangtoo 400 kV D/c', 170.0))]
    hand = {132: {'gid': '132', 'official_name': 'Panchkula - Point || Point PW - W', 'why': 'x'}}
    m = b.find({'gid': 132, 'name': 'Wangtoo - Panchkula 400 kV D/c', 'km': 174.6}, rows, hand)
    assert m['row']['ckm'] == 350 and m['check'] == il.NAME_AND_LENGTH and m['also'] == [rows[1]['key']]


def test_a_dropped_scheme_stays_stopped_after_it_leaves_the_calendar():
    def row(name, status):
        return {'name': name, 'status': status}
    now = [row('Halvad - Vataman 765 kV D/c line', il.BIDDING)]
    old = [row('Halvad – Vataman 765 kV D/C line', il.STOPPED), row('Halvad – Kandla 765 kV D/c line', il.STOPPED),
           row('Karur - Pugalur 400 kV line', il.BIDDING)]
    assert b.still_stopped(now, old) == [old[1]]
