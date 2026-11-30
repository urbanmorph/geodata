"""set_supported_by: credit an organisation as "Supported by X" on a current layer for a term, or clear it."""
import pytest

import set_supported_by as s


def cat():
    return {'layers': [{'id': 'wards', 'licence': 'CC0-1.0', 'provenance': 'curated'},
                       {'id': 'nc', 'licence': 'CC-BY-NC-4.0', 'provenance': 'curated'},
                       {'id': 'mixed', 'licence': 'CC0-1.0 / CC-BY-NC-4.0', 'provenance': 'curated'},
                       {'id': 'c_x', 'licence': 'CC0-1.0', 'provenance': 'community'}]}


def test_support_is_set_with_its_term_and_optional_link_and_logo():
    c = s.set_support(cat(), 'wards', 'Janaagraha', '2027-11-30', url='https://www.janaagraha.org')
    assert c['layers'][0]['supported_by'] == {'name': 'Janaagraha', 'until': '2027-11-30',
                                              'url': 'https://www.janaagraha.org'}


@pytest.mark.parametrize('layer, kw', [
    ('nope', {}), ('nc', {}), ('mixed', {}), ('c_x', {}),
    ('wards', {'until': '30/11/2027'}), ('wards', {'url': 'http://plain.example'}),
    ('wards', {'logo': 'https://them.example/logo.png'}), ('wards', {'logo': '/requesters/missing-logo.svg'})])
def test_support_is_refused_for_a_missing_closed_or_community_layer_or_bad_fields(layer, kw):
    args = {'until': '2027-11-30', **kw}
    with pytest.raises(ValueError):
        s.set_support(cat(), layer, 'A', **args)


def test_a_layer_supported_by_someone_else_is_not_overwritten_unless_asked():
    c = s.set_support(cat(), 'wards', 'A', '2027-11-30')
    with pytest.raises(ValueError):
        s.set_support(c, 'wards', 'B', '2028-01-01')
    assert s.set_support(c, 'wards', 'A', '2028-11-30')['layers'][0]['supported_by']['until'] == '2028-11-30'  # renewal
    assert s.set_support(c, 'wards', 'B', '2028-01-01', replace=True)['layers'][0]['supported_by']['name'] == 'B'


def test_support_is_cleared():
    c = s.clear_support(s.set_support(cat(), 'wards', 'A', '2027-11-30'), 'wards')
    assert 'supported_by' not in c['layers'][0]
