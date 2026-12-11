"""apply_search_tags merges scripts/search_tags.json into catalog layers' tags."""
from apply_search_tags import apply_tags, missing_tags


def test_adds_tags_once_and_keeps_existing_ones():
    layers = [{'id': 'a', 'tags': ['old']}, {'id': 'b'}]
    changed = apply_tags(layers, {'a': ['new', 'old'], 'b': ['x']})
    assert layers[0]['tags'] == ['old', 'new']
    assert layers[1]['tags'] == ['x']
    assert changed == 2
    # A second run changes nothing.
    assert apply_tags(layers, {'a': ['new', 'old'], 'b': ['x']}) == 0


def test_ignores_ids_not_in_the_catalog():
    layers = [{'id': 'a'}]
    assert apply_tags(layers, {'gone': ['x']}) == 0
    assert 'tags' not in layers[0]


def test_missing_tags_names_what_a_rebake_dropped():
    layers = [{'id': 'a', 'tags': ['kept']}]
    assert missing_tags(layers, {'a': ['kept', 'lost']}) == {'a': ['lost']}
    assert missing_tags(layers, {'a': ['kept']}) == {}
