"""set_supported_by: add a supporter to one or more current layers for a year, or remove one (owner, 2026-12-04:
each Rs 1,000 supports one layer for a year; any number of supporters per layer; names and links, no logos)."""
import pytest

import set_supported_by as s


def cat():
    return {'layers': [{'id': 'wards', 'licence': 'CC0-1.0', 'provenance': 'curated'},
                       {'id': 'states', 'licence': 'CC0-1.0', 'provenance': 'curated'},
                       {'id': 'nc', 'licence': 'CC-BY-NC-4.0', 'provenance': 'curated'},
                       {'id': 'mixed', 'licence': 'CC0-1.0 / CC-BY-NC-4.0', 'provenance': 'curated'},
                       {'id': 'c_x', 'licence': 'CC0-1.0', 'provenance': 'community'}]}


def sup(c, lid):
    return next(x for x in c['layers'] if x['id'] == lid).get('supported_by')


def test_a_supporter_is_added_to_each_layer_they_picked_with_their_year_and_optional_link():
    c = s.add_supporter(cat(), ['wards', 'states'], 'Org A', '2027-12-03', url='https://a.example')
    assert sup(c, 'wards') == sup(c, 'states') == [{'name': 'Org A', 'until': '2027-12-03', 'url': 'https://a.example'}]


def test_any_number_of_people_can_support_a_layer_and_a_renewal_moves_only_its_own_date():
    c = s.add_supporter(cat(), ['wards'], 'Org A', '2027-12-03')
    c = s.add_supporter(c, ['wards'], 'Org B', '2027-06-30')
    c = s.add_supporter(c, ['wards'], 'Org A', '2028-12-03')
    assert sup(c, 'wards') == [{'name': 'Org A', 'until': '2028-12-03'}, {'name': 'Org B', 'until': '2027-06-30'}]


@pytest.mark.parametrize('layers, kw', [
    (['nope'], {}), (['nc'], {}), (['mixed'], {}), (['c_x'], {}), (['wards', 'nc'], {}), ([], {}),
    (['wards'], {'until': '30/11/2027'}), (['wards'], {'url': 'http://plain.example'}), (['wards'], {'name': ' '})])
def test_support_is_refused_for_a_missing_closed_or_community_layer_or_bad_fields(layers, kw):
    args = {'name': 'A', 'until': '2027-11-30', **kw}
    c = cat()
    with pytest.raises(ValueError):
        s.add_supporter(c, layers, **args)
    assert all('supported_by' not in x for x in c['layers'])   # nothing half-done: every layer is checked first


def test_a_supporter_is_removed_and_the_last_removal_leaves_no_list():
    c = s.add_supporter(s.add_supporter(cat(), ['wards'], 'Org A', '2027-12-03'), ['wards'], 'Org B', '2027-12-03')
    c = s.remove_supporter(c, ['wards'], 'Org A')
    assert sup(c, 'wards') == [{'name': 'Org B', 'until': '2027-12-03'}]
    assert 'supported_by' not in next(x for x in s.remove_supporter(c, ['wards'], 'Org B')['layers'] if x['id'] == 'wards')
    with pytest.raises(ValueError):
        s.remove_supporter(c, ['wards'], 'Nobody')


def test_a_year_from_a_day_ends_the_day_before_the_same_date_next_year():
    assert s.a_year_from('2026-12-04') == '2027-12-03'
    assert s.a_year_from('2028-02-29') == '2029-02-28'
