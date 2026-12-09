"""Census 2011 audit of the Gujarat DP files that are, or might be, published.

The Census 2011 village populations (PCA) carry no stated licence: they are used to check printed figures and are
never written out, nor a difference precise enough to work one out from the order's printed figure (a band is
written instead). audit_root() scans a data root's reconciled/ files (CSV, JSON, GeoJSON, Markdown) for:
  - a column or key that names the Census (or a difference) and holds a number;
  - a figure in a clause that names the Census (reconcile.census_leaks), or a precise percentage there.
Review records (review_log.csv, recheck_log.csv, <d>_third_look.csv, <d>_fragments.csv) are the reviewers' own
working notes: internal, never part of a release, and not audited. The release builder reads only listed columns
(release_leaks checks its rows)."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from .evidence import diff_band  # noqa: F401  (the band written instead of a figure)
from .reconcile import census_leaks

NUMBER_KEY = re.compile(r'(?<!no_)census(?!_source|_diff_band|2011_code)|diff_pct|^c11$', re.I)
INTERNAL = re.compile(r'^(review_log|recheck_log|.*_third_look|.*_fragments|progress.*)\.(csv|json)$')


def _numeric(v) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    if isinstance(v, list):
        return any(_numeric(x) for x in v) or any(isinstance(x, str) and NUMBER_KEY.search(x) for x in v)
    return isinstance(v, str) and bool(re.fullmatch(r'-?\d+(\.\d+)?', v.strip()))


def _text(path: Path, where: str, text: str) -> list[tuple[str, str]]:
    got = census_leaks(text)
    return [(str(path), f'Census figure in text: {where}: {got}')] if got else []


def _json(path: Path, obj, where: str = '') -> list[tuple[str, str]]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if NUMBER_KEY.search(k) and _numeric(v) or k == 'off_fields' and _numeric(v):
                out.append((str(path), f'Census number key {k}: {where}'))
            out += _json(path, v, f'{where}.{k}')
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += _json(path, v, f'{where}[{i}]')
    elif isinstance(obj, str):
        out += _text(path, where, obj)
    return out


def audit_file(path: Path) -> list[tuple[str, str]]:
    out = []
    if path.suffix == '.csv':
        with open(path, encoding='utf-8', newline='') as f:
            rows = list(csv.DictReader(f))
            fields = rows[0].keys() if rows else []
        for c in fields:
            if NUMBER_KEY.search(c) and any(_numeric(r.get(c)) for r in rows):
                out.append((str(path), f'Census number column {c}'))
        for i, r in enumerate(rows):
            for c, v in r.items():
                if isinstance(v, str):
                    out += _text(path, f'row {i + 2} {c}', v)
    elif path.suffix in ('.json', '.geojson'):
        out += _json(path, json.loads(path.read_text(encoding='utf-8')))
    elif path.suffix == '.md':
        out += _text(path, 'text', path.read_text(encoding='utf-8'))
    return out


def audit_root(root: Path) -> list[tuple[str, str]]:
    """Every leak in root/reconciled/ (and its district folders): [(file, what)]."""
    out = []
    for p in sorted((root / 'reconciled').rglob('*')):
        if p.is_file() and p.suffix in ('.csv', '.json', '.geojson', '.md') and not INTERNAL.match(p.name) \
                and 'crops' not in p.parts[-2]:
            out += audit_file(p)
    return out


def release_leaks(rows: list[dict], columns: list[str]) -> list[str]:
    """Columns a release row carries beyond its listed ones (a release writes only what it lists)."""
    return sorted({k for r in rows for k in r} - set(columns))
