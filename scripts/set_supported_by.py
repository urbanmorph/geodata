#!/usr/bin/env python3
"""
Credit an organisation as "Supported by X" on a current layer for a term, or clear the credit.

A supporter pays to keep a layer refreshed and fixed (owner, 2026-11-30). The layer stays open to everyone and
keeps its source credits. The credit shows while the term lasts (until is its last day, an Indian date) and
drops off by itself after: at once on the map's About panel; on /layers at the next deploy; in the API within
two days (its answers are cached a day, then served stale for up to a day). To end it everywhere at once, clear
it here and deploy. Only an open, curated layer can be supported: never a non-commercial one (paid
credit needs sources that allow any use) and never a community layer (it belongs to its author). Patches
catalog.json in place; a rebuild of the layer keeps the support (pipeline.upsert_layer).

Usage:
    python3 scripts/set_supported_by.py <layer_id> --name "Org" --until 2027-11-30 [--url https://...]
                                        [--logo /requesters/org.svg] [--line "..."] [--replace]
    python3 scripts/set_supported_by.py <layer_id> --clear
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
PUBLIC = ROOT / 'web' / 'public'
LOGO = re.compile(r'^/requesters/[a-z0-9-]+\.svg$')


def _layer(catalog: dict, layer_id: str) -> dict:
    hit = [lyr for lyr in catalog.get('layers', []) if lyr['id'] == layer_id]
    if not hit:
        raise ValueError(f'{layer_id}: no such layer')
    return hit[0]


def set_support(catalog: dict, layer_id: str, name: str, until: str, url: str = '', logo: str = '',
                line: str = '', replace: bool = False) -> dict:
    """The catalog with layer_id supported by name until the given date (a renewal by the same supporter
    just moves the date; another supporter needs replace=True)."""
    layer = _layer(catalog, layer_id)
    if layer.get('provenance') == 'community':
        raise ValueError(f'{layer_id}: a community layer belongs to its author and cannot be supported')
    if pipeline.is_non_commercial(layer):
        raise ValueError(f'{layer_id}: non-commercial; only a layer whose sources allow any use can be supported')
    if not name.strip():
        raise ValueError('a supporter needs a name')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', until):
        raise ValueError(f'until must be YYYY-MM-DD, not {until!r}')
    if url and not re.fullmatch(r'https://[^\s"<>]+', url):
        raise ValueError(f'the link must be https: {url!r}')
    if logo and not (LOGO.match(logo) and (PUBLIC / logo.lstrip('/')).exists()):
        raise ValueError(f'the logo must be an SVG in web/public/requesters/: {logo!r}')
    held = (layer.get('supported_by') or {}).get('name')
    if held and held != name.strip() and not replace:
        raise ValueError(f'{layer_id}: already supported by {held}; pass replace to change the supporter')
    layer['supported_by'] = {'name': name.strip(), 'until': until,
                             **{k: v for k, v in (('line', line.strip()), ('url', url), ('logo', logo)) if v}}
    return catalog


def clear_support(catalog: dict, layer_id: str) -> dict:
    _layer(catalog, layer_id).pop('supported_by', None)
    return catalog


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('layer_id')
    ap.add_argument('--name', default='')
    ap.add_argument('--until', default='')
    ap.add_argument('--url', default='')
    ap.add_argument('--logo', default='')
    ap.add_argument('--line', default='')
    ap.add_argument('--replace', action='store_true')
    ap.add_argument('--clear', action='store_true')
    a = ap.parse_args(argv)
    catalog = json.loads(CATALOG.read_text())
    if a.clear:
        clear_support(catalog, a.layer_id)
    else:
        set_support(catalog, a.layer_id, a.name, a.until, a.url, a.logo, a.line, a.replace)
    pipeline.write_json(CATALOG, catalog)
    pipeline.log(f"{a.layer_id}: {_layer(catalog, a.layer_id).get('supported_by') or 'support cleared'}")


if __name__ == '__main__':
    main(sys.argv[1:])
