"""The pipeline reads the lists it shares with the site from shared/ (audit
2026-12-12, Tier 3): the themes (shared/themes.json) and the KML name keys and
output (shared/kml_cases.json, the same cases web/tests/kml-parity.test.ts runs).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_shared_lists.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_extracts as be  # noqa: E402
import build_catalog as bc  # noqa: E402

SHARED = Path(__file__).resolve().parent.parent / 'shared'


def test_build_catalog_themes_are_the_shared_list():
    themes = json.loads((SHARED / 'themes.json').read_text())
    assert list(bc.CATEGORIES.items()) == list(themes.items())


def test_kml_name_keys_are_the_shared_list():
    assert list(be.NAME_KEYS) == json.loads((SHARED / 'kml_name_keys.json').read_text())


def test_kml_placemarks_match_the_shared_cases():
    cases = json.loads((SHARED / 'kml_cases.json').read_text())['cases']
    assert cases
    for case in cases:
        assert be.feature_to_placemark(case['feature']) == case['kml'], case['why']
