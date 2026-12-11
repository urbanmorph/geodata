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


def _bake_tags():
    """{layer id: TAGS} from every bake_*.py that sets TAGS (read, not imported)."""
    import ast
    from pathlib import Path
    out = {}
    for f in sorted(Path(__file__).parent.glob('bake_*.py')):
        consts = {n.targets[0].id: n.value for n in ast.parse(f.read_text()).body
                  if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
        if 'TAGS' not in consts:
            continue
        tags = ast.literal_eval(consts['TAGS'])
        out.update(tags if isinstance(tags, dict) else {ast.literal_eval(consts['LAYER_ID']): tags})
    return out


def test_a_layer_keeps_its_tags_in_one_place():
    # A bake's TAGS is the source for its layers, so a re-bake keeps them;
    # search_tags.json is for layers whose bake has none.
    import json
    from apply_search_tags import TAGS
    both = sorted(set(_bake_tags()) & set(json.loads(TAGS.read_text())))
    assert both == []
