"""location_check on a point layer: whether each point lies in India and in the state its own row names, or
on a coordinate many rows share (geocoded to a town or locality, not the building). Added beside the source
columns, which stay exactly as published.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_location_check.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_location_check as b  # noqa: E402
from pipeline import make_con  # noqa: E402

LGD = ['ANDAMAN & NICOBAR', 'ANDHRA PRADESH', 'DADRA,NAGAR HAVELI,DAMAN & DIU', 'DELHI', 'HARYANA',
       'JAMMU & KASHMIR', 'LADAKH', 'ODISHA', 'PUDUCHERRY', 'TELANGANA', 'UTTARAKHAND']


# ── state names ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize('name, want', [
    ('Haryana', {'haryana'}),
    ('  HARYANA ', {'haryana'}),
    ('Andaman and Nicobar Islands', {'andaman and nicobar'}),
    ('Dadra and Nagar Haveli', {'dadra nagar haveli daman and diu'}),
    ('Daman and Diu', {'dadra nagar haveli daman and diu'}),
    ('Dadra & Nagar Haveli and Daman & Diu', {'dadra nagar haveli daman and diu'}),
    ('Jammu and Kashmir', {'jammu and kashmir', 'ladakh'}),
    ('Andhra Pradesh', {'andhra pradesh', 'telangana'}),
    ('Orissa', {'odisha'}),
    ('Pondicherry', {'puducherry'}),
    ('Uttaranchal', {'uttarakhand'}),
    ('NCT of Delhi', {'delhi'}),
])
def test_source_state_names_match_lgd_names(name, want):
    assert b.lgd_states_for(name, LGD) == want


@pytest.mark.parametrize('name', ['Atlantis', '', None, '0'])
def test_a_name_that_matches_no_lgd_state_is_unmatched(name):
    assert b.lgd_states_for(name, LGD) is None


def test_lgd_names_normalise_like_source_names():
    assert b.norm('DADRA,NAGAR HAVELI,DAMAN & DIU') == 'dadra nagar haveli daman and diu'
    assert b.norm('Jammu & Kashmir') == b.norm('jammu and kashmir')


# ── classification and precedence ────────────────────────────────────────────

def check(in_india=True, point_states=('haryana',), row_states=frozenset({'haryana'}), stack=1):
    return b.classify(in_india, set(point_states), row_states, stack)


def test_inside_india_and_its_own_state_is_ok():
    assert check() == 'ok'


def test_inside_india_in_another_state_is_outside_state():
    assert check(point_states=('delhi',)) == 'outside_state'


def test_any_of_the_matched_states_will_do():
    assert check(point_states=('ladakh',), row_states={'jammu and kashmir', 'ladakh'}) == 'ok'


def test_outside_india_wins_over_everything():
    assert check(in_india=False, point_states=(), stack=50) == 'outside_india'


def test_outside_state_wins_over_city_centre():
    assert check(point_states=('delhi',), stack=b.CITY_CENTRE_MIN) == 'outside_state'


def test_a_stack_at_the_threshold_is_city_centre():
    assert check(stack=b.CITY_CENTRE_MIN) == 'city_centre'


def test_a_stack_below_the_threshold_is_ok():
    assert check(stack=b.CITY_CENTRE_MIN - 1) == 'ok'


def test_the_city_centre_threshold_is_five():
    assert b.CITY_CENTRE_MIN == 5


def test_an_unmatched_state_name_is_never_outside_state():
    assert check(point_states=('delhi',), row_states=None) == 'state_unknown'


def test_an_unmatched_state_name_still_gets_city_centre_and_outside_india():
    assert check(row_states=None, stack=9) == 'city_centre'
    assert check(in_india=False, point_states=(), row_states=None) == 'outside_india'


def test_inside_the_outline_but_in_no_state_polygon_is_outside_state():
    assert check(point_states=()) == 'outside_state'


def test_every_value_is_documented():
    values = {check(), check(point_states=('delhi',)), check(in_india=False), check(stack=9),
              check(row_states=None)}
    assert values == set(b.VALUES)


# ── the bake on a small layer ────────────────────────────────────────────────

@pytest.fixture
def con():
    return make_con()


def square(x0, y0, x1, y1):
    return f"ST_GeomFromText('POLYGON(({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))')"


def write_inputs(con, tmp_path, points):
    """Two states side by side (Haryana west of 77, Delhi east), India their union; `points` are
    (State, lon, lat) rows of a layer with a Name column."""
    src, states, india = (tmp_path / n for n in ('src.parquet', 'states.parquet', 'india.parquet'))
    con.execute(f"COPY (SELECT * FROM (VALUES ('HARYANA', {square(76, 28, 77, 29)}), ('DELHI', {square(77, 28, 78, 29)}))"
                f" t(STNAME, geometry)) TO '{states}' (FORMAT PARQUET)")
    con.execute(f"COPY (SELECT 'India' AS name, {square(76, 28, 78, 29)} AS geometry) TO '{india}' (FORMAT PARQUET)")
    vals = ', '.join(f"('h{i}', '{s}', ST_Point({x}, {y}))" for i, (s, x, y) in enumerate(points))
    con.execute(f"COPY (SELECT * FROM (VALUES {vals}) t(Name, State, geometry)) TO '{src}' (FORMAT PARQUET)")
    return src, states, india


def run_bake(con, tmp_path, points):
    src, states, india = write_inputs(con, tmp_path, points)
    out = tmp_path / 'out.parquet'
    s = b.add_location_check(con, src, states, india, out)
    cur = con.execute(f"SELECT * EXCLUDE (geometry) FROM '{out}' ORDER BY Name")
    cols = [c[0] for c in cur.description]
    return s, cols, {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def test_the_bake_adds_one_column_and_keeps_every_row_and_column(con, tmp_path):
    s, cols, rows = run_bake(con, tmp_path, [('Haryana', 76.5, 28.5), ('Delhi', 76.5, 28.6)])
    assert cols == ['Name', 'State', 'location_check']
    assert len(rows) == 2 and s['rows'] == 2


def test_the_bake_classifies_each_row(con, tmp_path):
    pts = [('Haryana', 76.5, 28.5), ('Delhi', 76.5, 28.6), ('Haryana', 10, 10), ('Atlantis', 77.5, 28.5)]
    pts += [('Delhi', 77.2, 28.6)] * b.CITY_CENTRE_MIN
    s, _, rows = run_bake(con, tmp_path, pts)
    got = {k: r['location_check'] for k, r in rows.items()}
    assert got['h0'] == 'ok' and got['h1'] == 'outside_state' and got['h2'] == 'outside_india'
    assert got['h3'] == 'state_unknown'
    assert {got[f'h{i}'] for i in range(4, 4 + b.CITY_CENTRE_MIN)} == {'city_centre'}
    assert s['counts'] == {'ok': 1, 'outside_state': 1, 'outside_india': 1, 'city_centre': 5, 'state_unknown': 1}
    assert s['unmatched_states'] == {'Atlantis': 1}


def test_the_geometry_stays_as_published(con, tmp_path):
    src, states, india = write_inputs(con, tmp_path, [('Haryana', 76.123456789, 28.5)])
    out = tmp_path / 'out.parquet'
    b.add_location_check(con, src, states, india, out)
    assert con.execute(f"SELECT ST_X(geometry), ST_Y(geometry) FROM '{out}'").fetchone() == (76.123456789, 28.5)


def test_a_rerun_on_its_own_output_replaces_the_column_not_duplicates_it(con, tmp_path):
    src, states, india = write_inputs(con, tmp_path, [('Haryana', 76.5, 28.5)])
    once, twice = tmp_path / 'once.parquet', tmp_path / 'twice.parquet'
    b.add_location_check(con, src, states, india, once)
    b.add_location_check(con, once, states, india, twice)
    cols = [c[0] for c in con.execute(f"DESCRIBE SELECT * FROM '{twice}'").fetchall()]
    assert cols == ['Name', 'State', 'geometry', 'location_check']


# ── the note ─────────────────────────────────────────────────────────────────

SUMMARY = {'rows': 10843, 'counts': {'ok': 8000, 'outside_state': 500, 'outside_india': 231,
                                     'city_centre': 2112, 'state_unknown': 0},
           'unmatched_states': {}}


def test_the_note_gives_each_value_with_its_count_and_says_nothing_was_moved():
    n = b.note(SUMMARY)
    for want in ('location_check', 'ok (8,000)', 'outside_state (500)', 'outside_india (231)',
                 'city_centre (2,112)', 'not moved'):
        assert want in n
    assert 'state_unknown' not in n


def test_the_note_names_state_unknown_only_when_some_rows_have_it():
    s = {**SUMMARY, 'counts': {**SUMMARY['counts'], 'state_unknown': 3}}
    assert 'state_unknown (3)' in b.note(s)


def test_user_copy_has_no_em_dash_and_no_catalog():
    text = b.note(SUMMARY) + b.DESCRIPTION
    assert '—' not in text and 'catalog' not in text.lower()


def test_notes_replace_the_location_check_paragraph_on_a_rerun():
    once = b.notes('Compiled by ramSeraph. Licence: GODL-India.', SUMMARY)
    assert once.startswith('Compiled by ramSeraph. Licence: GODL-India. Each of the 10,843 rows')
    assert b.notes(once, SUMMARY) == once
