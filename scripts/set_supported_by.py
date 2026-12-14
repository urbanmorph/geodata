#!/usr/bin/env python3
"""
Add a supporter to one or more current layers for a year, or remove one.

Each Rs 1,000 supports one layer for a year, and any number of people can support the same layer (owner,
2026-12-04). A supporter is credited "Supported by <name>" (with a link if they like; no logo) until their
year ends: until is its last day, an Indian date, by default a year from today. The credit drops off by itself
after: at once on the map's About panel; on /layers at the next deploy; in the API within two days (its answers
are cached a day, then served stale for up to a day). To end it everywhere at once, remove it here and deploy.
Only an open, curated layer can be supported: never a non-commercial one (a supported layer is
open to everyone for any use) and never a community layer (it belongs to its author). Patches catalog.json
in place; a rebuild of the layer keeps its supporters (pipeline.upsert_layer).

Usage:
    python3 scripts/set_supported_by.py <layer_id> [<layer_id> ...] --name "Org" [--url https://...] [--until 2027-12-03]
    python3 scripts/set_supported_by.py <layer_id> [<layer_id> ...] --name "Org" --remove

A renewal is the same command again: the supporter's date moves, nobody else's.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
IST = timezone(timedelta(hours=5, minutes=30))


def _layer(catalog: dict, layer_id: str) -> dict:
    hit = [lyr for lyr in catalog.get('layers', []) if lyr['id'] == layer_id]
    if not hit:
        raise ValueError(f'{layer_id}: no such layer')
    return hit[0]


def a_year_from(day: str) -> str:
    """The last day of a year of support that starts on day (YYYY-MM-DD)."""
    d = date.fromisoformat(day)
    try:
        nxt = d.replace(year=d.year + 1)
    except ValueError:                      # 29 Feb: next year's 1 March
        nxt = date(d.year + 1, 3, 1)
    return (nxt - timedelta(days=1)).isoformat()


def _supportable(catalog: dict, layer_id: str) -> dict:
    layer = _layer(catalog, layer_id)
    if layer.get('provenance') == 'community':
        raise ValueError(f'{layer_id}: a community layer belongs to its author and cannot be supported')
    if pipeline.is_non_commercial(layer):
        raise ValueError(f'{layer_id}: non-commercial; only a layer whose sources allow any use can be supported')
    return layer


def add_supporter(catalog: dict, layer_ids: list[str], name: str, until: str, url: str = '') -> dict:
    """The catalog with name supporting each layer until the given date. A supporter already on a layer just
    gets the new date (and link). Every layer and field is checked before any is changed."""
    name = name.strip()
    if not layer_ids:
        raise ValueError('name at least one layer')
    if not name:
        raise ValueError('a supporter needs a name')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', until):
        raise ValueError(f'until must be YYYY-MM-DD, not {until!r}')
    if url and not re.fullmatch(r'https://[^\s"<>]+', url):
        raise ValueError(f'the link must be https: {url!r}')
    layers = [_supportable(catalog, lid) for lid in layer_ids]
    entry = {'name': name, 'until': until, **({'url': url} if url else {})}
    for layer in layers:
        held = layer.get('supported_by') or []
        names = [s.get('name') for s in held]
        layer['supported_by'] = ([*held[:names.index(name)], entry, *held[names.index(name) + 1:]] if name in names
                                 else [*held, entry])
    return catalog


def remove_supporter(catalog: dict, layer_ids: list[str], name: str) -> dict:
    name = name.strip()
    for lid in layer_ids:
        layer = _layer(catalog, lid)
        rest = [s for s in layer.get('supported_by') or [] if s.get('name') != name]
        if len(rest) == len(layer.get('supported_by') or []):
            raise ValueError(f'{lid}: {name!r} does not support it')
        if rest:
            layer['supported_by'] = rest
        else:
            layer.pop('supported_by', None)
    return catalog


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('layer_ids', nargs='+')
    ap.add_argument('--name', required=True)
    ap.add_argument('--url', default='')
    ap.add_argument('--until', default='')
    ap.add_argument('--remove', action='store_true')
    a = ap.parse_args(argv)
    until = a.until or a_year_from(datetime.now(IST).date().isoformat())

    def patch(catalog: dict) -> dict:
        if a.remove:
            remove_supporter(catalog, a.layer_ids, a.name)
        else:
            add_supporter(catalog, a.layer_ids, a.name, until, a.url)
        return catalog

    catalog = pipeline.patch_json(CATALOG, patch)
    for lid in a.layer_ids:
        pipeline.log(f"{lid}: {_layer(catalog, lid).get('supported_by') or 'no supporters'}")


if __name__ == '__main__':
    main(sys.argv[1:])
