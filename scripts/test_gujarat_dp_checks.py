"""Internal consistency checks of one district's pass-1 reading.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_checks.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import checks  # noqa: E402


def test_every_tp_seat_in_exactly_one_dp_seat():
    annex2 = {('A', 1), ('A', 2), ('A', 3), ('B', 1)}
    dp = {1: [('A', 1), ('A', 2)], 2: [('A', 2), ('B', 1), ('B', 9)]}
    r = checks.tp_in_one_dp(annex2, dp)
    assert not r['ok']
    assert r['in_no_dp'] == ['A-3'] and r['in_two_or_more'] == ['A-2'] and r['not_in_annex2'] == ['B-9']
    assert checks.tp_in_one_dp({('A', 1)}, {1: [('A', 1)]})['ok']


def test_dp_count_matches_annexure1():
    assert checks.dp_count(18, 18, 18)['ok']
    r = checks.dp_count(17, 18, 18)
    assert not r['ok'] and r['found'] == 17 and r['annexure1'] == 18


def test_tp_numbering_runs_one_to_n_per_taluka():
    r = checks.tp_numbering({'A': [1, 2, 3], 'B': [1, 3, 3]})
    assert not r['ok']
    assert r['problems'] == {'B': {'missing': [2], 'repeated': [3]}}
    assert checks.tp_numbering({'A': [2, 1]})['ok']


def test_a_village_in_two_seats_is_flagged_unless_the_order_splits_it():
    rows = [{'lgd_code': '1', 'seat': 'A-1', 'part': False}, {'lgd_code': '1', 'seat': 'A-2', 'part': False},
            {'lgd_code': '2', 'seat': 'A-1', 'part': True}, {'lgd_code': '2', 'seat': 'A-3', 'part': True},
            {'lgd_code': '', 'seat': 'A-3', 'part': False}, {'lgd_code': '', 'seat': 'A-4', 'part': False}]
    r = checks.village_once(rows)
    assert not r['ok'] and r['shared_unsplit'] == {'1': ['A-1', 'A-2']}
    assert r['split'] == {'2': ['A-1', 'A-3']}


def test_population_compares_printed_and_census_totals_only_where_every_village_is_whole():
    tps = [{'seat': 'A-1', 'printed': 1000, 'villages': [('1', False), ('2', False)]},
           {'seat': 'A-2', 'printed': 500, 'villages': [('3', True)]},
           {'seat': 'A-3', 'printed': 800, 'villages': [('4', False), ('', False)]}]
    pop = {'1': 600, '2': 395, '3': 9999, '4': 800}
    r = checks.population(tps, pop, tolerance=0.02)
    assert r['compared'] == 1 and r['within'] == 1
    assert r['skipped'] == {'split_village': 1, 'unmatched_or_no_census': 1}


def test_unassigned_rural_villages_and_towns_are_listed():
    lgd = [{'code': '1', 'name': 'A', 'category': 'Rural'}, {'code': '2', 'name': 'B', 'category': 'Rural'},
           {'code': '3', 'name': 'T', 'category': 'Urban'}, {'code': '4', 'name': 'U', 'category': 'Unmapped'}]
    r = checks.unassigned(lgd, {'1', '3'})
    assert r['rural_unassigned'] == [('2', 'B')]
    assert r['urban_assigned'] == [('3', 'T')]
    assert r['urban_unassigned'] == []
    assert r['other_unassigned'] == [('4', 'U', 'Unmapped')]


def test_population_counts_a_village_once_per_seat():
    # a hamlet logged on its village repeats the village's code in the seat: it must not be counted twice
    tps = [{'seat': 'DP 1', 'printed': 1000, 'villages': [('1', False), ('2', False), ('2', False)]}]
    r = checks.population(tps, {'1': 600, '2': 400})
    assert r['compared'] == 1 and r['within'] == 1 and r['off'] == []
