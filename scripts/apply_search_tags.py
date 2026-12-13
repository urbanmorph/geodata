#!/usr/bin/env python3
"""Merge the search tags in scripts/search_tags.json into catalog.json.

search_tags.json holds the words people type for each layer that its title
does not already hold (from the December 2026 search review, and whatever
later reviews add). A bake that rewrites a layer's entry can drop them; this
puts them back, and web/tests/search-tags.test.ts fails until it is run.
A layer whose bake script sets TAGS keeps all its tags there instead, so a
re-bake writes them (test_apply_search_tags.py keeps the two apart).

    python3 scripts/apply_search_tags.py          # patch catalog.json in place
    python3 scripts/apply_search_tags.py --check  # exit 1 if any tag is missing

Idempotent: a second run changes nothing.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from pipeline import patch_json  # noqa: E402

CATALOG = ROOT / 'catalog.json'
TAGS = ROOT / 'scripts' / 'search_tags.json'


def apply_tags(layers, tags):
    """Add each layer's search tags it lacks, in order. Returns layers changed."""
    changed = 0
    for layer in layers:
        want = tags.get(layer['id'])
        if not want:
            continue
        have = layer.get('tags') or []
        add = [t for t in want if t not in have]
        if add:
            layer['tags'] = have + add
            changed += 1
    return changed


def missing_tags(layers, tags):
    """{layer id: [search tags its catalog entry lacks]}."""
    out = {}
    for layer in layers:
        lost = [t for t in tags.get(layer['id'], []) if t not in (layer.get('tags') or [])]
        if lost:
            out[layer['id']] = lost
    return out


def main(argv):
    catalog = json.loads(CATALOG.read_text())
    tags = json.loads(TAGS.read_text())
    if '--check' in argv:
        lost = missing_tags(catalog['layers'], tags)
        for lid, t in lost.items():
            print(f'{lid}: missing {", ".join(t)}')
        return 1 if lost else 0
    changed = apply_tags(catalog['layers'], tags)
    if changed:
        # atomic and locked, so a bake patching catalog.json at the same time keeps its change
        def patch(cat: dict) -> dict:
            apply_tags(cat['layers'], tags)
            return cat
        patch_json(CATALOG, patch)
    print(f'search tags: {changed} layer(s) updated', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
