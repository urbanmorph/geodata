"""Drawing DP seats from village polygons: which villages a seat is drawn from, and the SVG preview.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_draw.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import draw  # noqa: E402


def row(dp, code, method='exact', part=False):
    return {'dp_no': dp, 'lgd_code': code, 'method': method, 'part': part}


def test_a_seat_is_drawn_from_its_confident_villages_and_flags_a_shared_one():
    rows = [row(1, '10'), row(1, '11', 'weak'), row(1, '12', 'duplicate'), row(1, '13', 'other_taluka'),
            row(1, '', 'unmatched'), row(2, '20', 'close'), row(2, '10', 'close', part=True), row(3, '30', 'alias')]
    seats = draw.seat_villages(rows)
    assert seats[1] == {'codes': ['10', '11'], 'listed': 5, 'shares_a_village': True}
    assert seats[2] == {'codes': ['20', '10'], 'listed': 2, 'shares_a_village': True}
    assert seats[3] == {'codes': ['30'], 'listed': 1, 'shares_a_village': False}


def test_the_svg_draws_each_seat_with_its_number():
    feats = [{'type': 'Feature', 'properties': {'dp_no': 1},
              'geometry': {'type': 'Polygon', 'coordinates': [[[70, 21], [70.1, 21], [70.1, 21.1], [70, 21]]]}},
             {'type': 'Feature', 'properties': {'dp_no': 2},
              'geometry': {'type': 'MultiPolygon',
                           'coordinates': [[[[70.2, 21], [70.3, 21], [70.3, 21.1], [70.2, 21]]]]}}]
    svg = draw.svg(feats, title='Test', label_points={1: (70.05, 21.03), 2: (70.25, 21.03)})
    assert svg.startswith('<svg') and svg.count('<path') == 2
    assert '>1</text>' in svg and '>2</text>' in svg and 'Test' in svg


def test_colours_differ_for_neighbouring_numbers():
    assert draw.colour(1) != draw.colour(2)


def test_marked_seats_get_a_red_outline():
    feats = [{'type': 'Feature', 'properties': {'dp_no': n},
              'geometry': {'type': 'Polygon', 'coordinates': [[[70 + n, 21], [70.1 + n, 21], [70.1 + n, 21.1],
                                                               [70 + n, 21]]]}} for n in (1, 2)]
    svg = draw.svg(feats, marked={2})
    assert svg.count('stroke="#d62728"') == 1
