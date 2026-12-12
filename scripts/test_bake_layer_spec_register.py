"""The single-layer bakes that register through pipeline.LayerSpec write the catalog back byte for byte.

Each bake's register step runs against the current catalog.json with its own catalog_entry swapped for the entry
already there (the entry is the bake's own work, unchanged by the move to LayerSpec). What is left is what the
spec decides: the level, its level_meta, the attribution, the category and the as-built rule. catalog.json must
come back byte for byte, and the manifest row must match the one in external-ingested.json (its notes fed in as
they are; source_version and source_commit come from the pull record, which this test does not have).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_layer_spec_register.py -q
"""
from __future__ import annotations

import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402

CATALOG = HERE.parent / 'catalog.json'
MANIFEST = HERE / 'external-ingested.json'
WBC1 = {'points': {'india': 1, 'outside': 0, 'zero': 0, 'null': 0, 'invalid': 0}, 'text_coords': 0, 'states': 1,
        'missing': [], 'partial': {}, 'fetched_at': '2026-11-15T00:00:00+00:00'}
PULL = {'sha': 'a' * 40, 'sha256': 'b' * 64, 'commit': 'c' * 40, 'version': '1', 'pulled_at': '2026-12-01T00:00:00'}
# bake -> summary fields its register step reads besides rows/sizes/names
BAKES = {
    'bake_airports': {'pull': PULL},
    'bake_atal_bhujal_wells': {'pull': PULL},
    'bake_cgwb_gw_quality_2023': {'pull': {**PULL, 'md5': 'd' * 32}, 'points': {'none': 9, 'outside_india': 38}},
    'bake_gem_active_faults': {'pull': PULL},
    'bake_glhymps_permeability': {'pull': PULL},
    'bake_subsidence_megacities': {'pull': PULL},
    'bake_wris_groundwater': {'pull': PULL},
    'bake_mgnrega_districts': {'unmatched': []},
    'bake_state_finance': {'unmatched': []},
    'bake_cityfinance_ulbs': {},
    'bake_cityfinance_balance_sheet': {},
    'bake_mi6_wells': {'wells': 1},
    'bake_wbc1_water_bodies': WBC1,
    'bake_chennai_property_tax': {},
    'bake_ir_stations_merged': {},
}
FROM_PULL = ('source_version', 'source_commit')


def _summary(entry: dict, row: dict, extra: dict) -> dict:
    """A bake summary that names the files the catalog entry already points at."""
    fmts = [f for f in ('parquet', 'pmtiles', 'geojson', 'kml', 'shapefile') if isinstance(entry.get(f), dict)]
    names = {f: entry[f]['url'].rsplit('/', 1)[-1] for f in fmts}
    sizes = {f: entry[f]['bytes'] for f in fmts}
    if 'readings_file' in row:
        names['readings'], sizes['readings'] = row['readings_file'], row['readings_bytes']
    return {'rows': row['features'], 'names': names, 'sizes': sizes, **extra}


@pytest.mark.parametrize('name', BAKES)
def test_register_writes_the_current_catalog_back_byte_for_byte(name, monkeypatch, tmp_path):
    mod = importlib.import_module(name)
    before = CATALOG.read_text()
    catalog = json.loads(before)
    entry = pipeline.prev_layer(catalog, mod.LAYER_ID)
    row = next(r for r in json.loads(MANIFEST.read_text()) if r['id'] == mod.LAYER_ID)
    cat, man, summ = tmp_path / 'catalog.json', tmp_path / 'manifest.json', tmp_path / 'summary.json'
    cat.write_text(before)
    shutil.copy(MANIFEST, man)
    summ.write_text(json.dumps(_summary(entry, row, BAKES[name])))

    gated = []
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', gated.append)  # the real gate reads the terms online
    monkeypatch.setattr(mod, 'catalog_entry', lambda *a, **k: dict(entry))
    monkeypatch.setattr(mod, 'notes', lambda *a, **k: row['notes'])
    kw = {'fetched_at': entry['fetched_at']} if name == 'bake_ir_stations_merged' else {}

    mod.register(cat, man, summ, r2_public=pipeline.R2_PUBLIC, **kw)

    assert cat.read_text() == before
    assert gated == [mod.LAYER_ID]
    got = next(r for r in json.loads(man.read_text()) if r['id'] == mod.LAYER_ID)
    assert list(got) == list(row)
    assert {k: v for k, v in got.items() if k not in FROM_PULL} == {k: v for k, v in row.items() if k not in FROM_PULL}
