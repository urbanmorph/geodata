"""location_fix: check a published point against the state its row names, and use a corrected point only when
a fix lands inside that state. Synthetic state boxes stand in for the LGD polygons.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_location_fix.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parent))
import location_fix as lf  # noqa: E402

STATES = [('PUNJAB', box(74, 29.5, 77, 32.5)), ('DELHI', box(76.8, 28.4, 77.4, 28.9)),
          ('WEST BENGAL', box(86, 21.5, 89.9, 27)), ('ANDHRA PRADESH', box(77, 13, 84, 16)),
          ('TELANGANA', box(77, 16, 81, 19.9)), ('ODISHA', box(81.5, 17.8, 87.5, 22.5)),
          ('DADRA,NAGAR HAVELI,DAMAN & DIU', box(72.8, 20.0, 73.2, 20.5)), ('CHANDIGARH', box(76.7, 30.65, 76.85, 30.8))]
DISTRICTS = [('WEST BENGAL', 'Bankura', box(86, 22.5, 87.8, 23.5)), ('WEST BENGAL', 'South 24 Parganas',
                                                                     box(88, 21.5, 89, 22.5))]


@pytest.fixture(scope='module')
def places():
    return lf.Places(STATES, DISTRICTS)


@pytest.mark.parametrize('text,want', [
    ('22.35295278', (22.35295278, False)), (' 88.1 ', (88.1, False)),
    ('23 54.711', (23 + 54.711 / 60, True)), ('74 41 25', (74 + 41 / 60 + 25 / 3600, True)),
    ('23°54\'42"', (23 + 54 / 60 + 42 / 3600, True)),
    ('-', (None, False)), ('_', (None, False)), ('#VALUE!', (None, False)), ('', (None, False)), (None, (None, False)),
])
def test_coordinates_in_each_published_form(text, want):
    got = lf.parse_coord(text)
    assert (pytest.approx(got[0]) if want[0] is not None else got[0]) == want[0] and got[1] == want[1]


@pytest.mark.parametrize('name,key', [
    ('West Bengal', {'west bengal'}), ('WEST BENGAL', {'west bengal'}), ('Orissa', {'odisha'}),
    ('Chandigarh Ut', {'chandigarh'}), ('Dadra & Nagar Haveli', {'dadra nagar haveli daman and diu'}),
    ('Daman and Diu', {'dadra nagar haveli daman and diu'}), ('Andhra Pradesh', {'andhra pradesh'}),
])
def test_state_names_are_matched_after_normalising(name, key):
    assert lf.state_keys(name) == key


def test_a_point_in_its_own_state_is_ok_and_keeps_its_place(places):
    r = lf.check('22.35295278', '88.11016389', 'West Bengal', 'South 24 Parganas', places)
    assert (r.status, r.lon, r.lat, r.district_match) == ('ok', 88.11016389, 22.35295278, True)


def test_a_point_just_off_its_state_s_coast_is_ok_coast(places):
    r = lf.check('21.47', '88.5', 'West Bengal', '', places)        # about 3 km south of the box, in no state
    assert (r.status, r.lon, r.lat) == ('ok_coast', 88.5, 21.47)


def test_swapped_coordinates_are_fixed_when_the_swap_lands_in_the_stated_state(places):
    r = lf.check('87.56966667', '22.88888333', 'West Bengal', 'Bankura', places)
    assert (r.status, r.lon, r.lat, r.district_match) == ('fixed_swap', 87.56966667, 22.88888333, True)


def test_a_latitude_missing_its_tens_is_fixed_by_ten(places):
    r = lf.check('3.0966', '75.5', 'Punjab', '', places)
    assert (r.status, r.lon, r.lat) == ('fixed_x10', 75.5, pytest.approx(30.966))


def test_a_single_digit_typo_in_the_latitude_is_fixed(places):
    r = lf.check('38.58805556', '77.29808889', 'Delhi', 'EAST', places)
    assert (r.status, r.lon, r.lat) == ('fixed_typo', 77.29808889, pytest.approx(28.58805556))


def test_degrees_minutes_text_is_read(places):
    r = lf.check('23 54.711', '87 44.477', 'West Bengal', 'Bankura', places)
    assert r.status == 'fixed_dms' and r.lat == pytest.approx(23.91185) and r.lon == pytest.approx(87.741283, 1e-5)


def test_a_point_in_another_state_stays_where_published(places):
    """CPCB stations labelled Andhra Pradesh in what is now Telangana: as published, outside_state."""
    r = lf.check('17.4', '78.5', 'Andhra Pradesh', '', places)
    assert (r.status, r.lon, r.lat) == ('outside_state', 78.5, 17.4)


def test_a_fix_that_lands_elsewhere_is_not_taken(places):
    r = lf.check('10', '60', 'West Bengal', '', places)
    assert (r.status, r.lon, r.lat) == ('outside_india', 60.0, 10.0)


@pytest.mark.parametrize('lat,lon', [('-', '-'), ('24011335', '87.5'), ('#VALUE!', '77.1'), ('1 2 3 4', '88')])
def test_rows_without_usable_coordinates_get_no_point(places, lat, lon):
    r = lf.check(lat, lon, 'West Bengal', '', places)
    assert (r.status, r.lon, r.lat) == ('no_point', None, None)


def test_merged_and_renamed_states_are_checked_against_today_s_polygons(places):
    assert lf.check('20.2', '73.0', 'Daman & Diu', '', places).status == 'ok'
    assert lf.check('20.2', '85.0', 'Orissa', '', places).status == 'ok'
    assert lf.check('30.7', '76.78', 'Chandigarh Ut', '', places).status == 'ok'


def test_an_unknown_state_name_stops_rather_than_guessing(places):
    with pytest.raises(lf.UnknownState, match='Atlantis'):
        lf.check('22', '88', 'Atlantis', '', places)


def test_the_summary_counts_every_value_and_the_district_matches_of_fixes(places):
    rs = [lf.check('22.35', '88.11', 'West Bengal', 'South 24 Parganas', places),
          lf.check('87.57', '22.89', 'West Bengal', 'Bankura', places),
          lf.check('87.57', '22.89', 'West Bengal', 'Nadia', places),
          lf.check('-', '-', 'West Bengal', '', places)]
    s = lf.summary(rs)
    assert s['counts'] == {**{v: 0 for v in lf.VALUES}, 'ok': 1, 'fixed_swap': 2, 'no_point': 1}
    assert s['fixed'] == 2 and s['fixed_in_stated_district'] == 1


def test_the_note_names_each_count_and_says_the_published_columns_stay():
    s = {'counts': {**{v: 0 for v in lf.VALUES}, 'ok': 10, 'fixed_swap': 2}, 'fixed': 2,
         'fixed_in_stated_district': 1}
    text = lf.note(s, 'Latitude', 'Longitude')
    assert 'ok 10' in text and 'fixed_swap 2' in text and 'outside_state' not in text
    assert 'Latitude and Longitude columns keep the published values' in text and '—' not in text


def test_records_get_their_check_and_point_and_keep_their_published_text(places):
    recs = [{'Latitude': '87.57', 'Longitude': '22.89', 'State': 'West Bengal', 'District': 'Bankura'},
            {'Latitude': '17.4', 'Longitude': '78.5', 'State': 'Andhra Pradesh', 'District': ''}]
    s = lf.locate_records(recs, places, 'Latitude', 'Longitude', 'State', 'District')
    assert [(r['location_check'], r['__x'], r['__y'], r['Latitude']) for r in recs] == [
        ('fixed_swap', 87.57, 22.89, '87.57'), ('outside_state', 78.5, 17.4, '17.4')]
    assert s['outside_state_pairs'] == {'Andhra Pradesh -> telangana': 1} and s['fixed'] == 1


@pytest.mark.parametrize('lat,lon', [('88.39397378', '88.39397378'), ('45.1', '88.0'), ('22.5', '55.0'),
                                     ('22.5', '101.0'), ('-41', '88')])
def test_a_point_far_outside_india_that_no_fix_places_gets_no_point(places, lat, lon):
    """Owner, 12 Dec: |lat| > 40 or lon outside 60-100 is no place in or near India: no geometry."""
    r = lf.check(lat, lon, 'West Bengal', '', places)
    assert (r.status, r.lon, r.lat) == ('no_point', None, None)


def test_a_point_off_the_coast_but_near_india_stays_outside_india(places):
    assert lf.check('10', '70', 'West Bengal', '', places).status == 'outside_india'
