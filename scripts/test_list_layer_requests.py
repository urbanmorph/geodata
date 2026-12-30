"""The owner's list of layer requests.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_list_layer_requests.py -q
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import list_layer_requests as lr  # noqa: E402


def test_each_request_shows_its_reference_status_email_credit_and_what():
    rows = [{'id': 'req_abcdefghij', 'created_at': '2026-11-28T09:00:00Z', 'status': 'new', 'email': 'a@b.in',
             'credit_name': '', 'what': 'Anganwadi centres', 'place': 'Pune', 'source': '', 'query': 'anganwadi'}]
    out = lr.table(rows)
    assert 'req_abcdefghij' in out and '[new]' in out and 'a@b.in' in out and '(anonymous)' in out
    assert 'what: Anganwadi centres' in out and 'place: Pune' in out and 'source:' not in out


def test_no_requests_says_so():
    assert lr.table([]) == 'No requests.'


def test_a_support_request_shows_its_layers_and_what_to_ask_for():
    rows = [{'id': 'req_klmnopqrst', 'created_at': '2026-12-04T09:00:00Z', 'status': 'new', 'kind': 'support',
             'email': 'team@example.org', 'credit_name': 'Org A', 'what': '', 'place': '', 'source': '', 'query': '',
             'support_layer': 'wards_bengaluru lgd_states'}]
    out = lr.table(rows)
    assert '[new] support' in out and 'credit: Org A' in out
    assert 'layers: wards_bengaluru, lgd_states (Rs 2,000 for a year)' in out


def test_a_grant_shows_the_organisation_and_what_it_would_fund():
    rows = [{'id': 'req_uvwxyzabcd', 'created_at': '2026-12-04T09:00:00Z', 'status': 'new', 'kind': 'grant',
             'email': 'grants@example.org', 'credit_name': 'Example Foundation', 'what': 'Ward layers for 10 cities',
             'place': '', 'source': '', 'query': '', 'support_layer': ''}]
    out = lr.table(rows)
    assert '[new] grant' in out and 'organisation: Example Foundation' in out and 'what: Ward layers' in out


def test_answered_is_a_status():
    assert 'answered' in lr.STATUSES


def test_a_problem_report_shows_the_layer_the_pin_and_how_it_came():
    rows = [{'id': 'req_problem001', 'created_at': '2026-12-05T09:00:00Z', 'status': 'new', 'kind': 'problem',
             'email': '', 'credit_name': '', 'what': 'Ward 59 boundary cuts through the old city', 'place': '',
             'source': '', 'query': '', 'support_layer': '', 'layer_id': 'wards_patna', 'lat': 25.61, 'lng': 85.14,
             'channel': 'mcp'}]
    out = lr.table(rows)
    assert '[new] problem' in out and '(no email)' in out and '(anonymous)' not in out
    assert 'layer: wards_patna  via mcp' in out
    assert 'point: 25.61,85.14  https://bharatlas.com/view/wards_patna?at=25.61,85.14' in out
    assert 'what: Ward 59 boundary' in out


def test_a_problem_without_a_pin_shows_no_point():
    rows = [{'id': 'req_problem002', 'created_at': '2026-12-05T09:00:00Z', 'status': 'new', 'kind': 'problem',
             'email': 'person@example.org', 'credit_name': '', 'what': 'Out of date', 'place': '', 'source': '',
             'query': '', 'support_layer': '', 'layer_id': 'lgd_villages', 'lat': None, 'lng': None, 'channel': 'web'}]
    out = lr.table(rows)
    assert 'layer: lgd_villages  via web' in out and 'point:' not in out


def test_a_new_request_shows_what_it_will_be_used_for():
    rows = [{'id': 'req_u', 'created_at': '2026-12-17T10:00', 'status': 'new', 'kind': 'new', 'email': 'a@b.in',
             'credit_name': '', 'what': 'Check dams', 'place': '', 'source': '', 'query': '',
             'use_for': 'A donor impact report'}]
    assert 'use: A donor impact report' in lr.table(rows)


def test_a_request_from_the_challenge_page_says_so():
    row = {'id': 'req_abcdefghij', 'created_at': '2026-12-30T09:00:00Z', 'status': 'new', 'email': 'a@b.in',
           'credit_name': 'Org A', 'what': 'Wells', 'place': '', 'source': '', 'query': ''}
    assert 'came from: the challenge page' in lr.table([{**row, 'came_from': 'challenge'}])
    assert 'came from' not in lr.table([{**row, 'came_from': None}])
    assert 'came from' not in lr.table([row])
