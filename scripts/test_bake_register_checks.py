"""The bakes that patch one existing catalog entry (bake_lgd_districts, bake_lgd_status, bake_wards_delhi,
bake_location_check) register through pipeline.upsert_as_built, so they run the checks every registration runs:
the licence terms as reviewed (LICENCE_GATE) and a supported layer open (refuse_unopen_support). Fed the current
catalog entry, a re-run writes catalog.json back byte for byte.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_register_checks.py -q
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_lgd_districts  # noqa: E402
import bake_lgd_status  # noqa: E402
import bake_location_check  # noqa: E402
import bake_wards_delhi  # noqa: E402
import pipeline  # noqa: E402

CATALOG = HERE.parent / 'catalog.json'
MANIFEST = HERE / 'external-ingested.json'


def _setup_lgd_districts(mp, tmp, as_is):
    mp.setattr(bake_lgd_districts, 'OUT', tmp)
    mp.setattr(bake_lgd_districts, 'catalog_entry', lambda prev, s, fetched_at: as_is(prev))
    (tmp / 'summary.json').write_text('{"fetched_at": "x"}')
    return 'lgd_districts', bake_lgd_districts.register


def _setup_lgd_status(mp, tmp, as_is):
    mp.setattr(bake_lgd_status, 'work', lambda layer: tmp)
    mp.setattr(bake_lgd_status, 'catalog_entry', lambda prev, cfg, s: as_is(prev))
    (tmp / 'out').mkdir()
    (tmp / 'out' / 'summary.json').write_text('{}')
    return 'lgd_blocks', lambda: bake_lgd_status.register('lgd_blocks')


def _setup_wards_delhi(mp, tmp, as_is):
    mp.setattr(bake_wards_delhi, 'WORK', tmp)
    mp.setattr(bake_wards_delhi, 'catalog_entry', lambda prev, s: as_is(prev))
    (tmp / 'out').mkdir()
    (tmp / 'out' / 'summary.json').write_text('{}')
    return 'wards_delhi', bake_wards_delhi.register


def _setup_location_check(mp, tmp, as_is):
    lid = 'nhp_hospitals'
    manifest = tmp / 'manifest.json'
    shutil.copy(MANIFEST, manifest)
    mp.setattr(bake_location_check, 'MANIFEST', manifest)
    mp.setattr(bake_location_check, 'work', lambda layer: tmp)
    mp.setattr(bake_location_check, 'catalog_entry', lambda prev, cfg, s: as_is(prev))
    row = next(r for r in json.loads(MANIFEST.read_text()) if r['id'] == lid)
    s = {'names': {f: row[f'{f}_file'] for f in ('parquet', 'pmtiles')},
         'sizes': {f: row[f'{f}_bytes'] for f in ('parquet', 'pmtiles')}, 'rows': row['features']}
    (tmp / 'out').mkdir()
    (tmp / 'out' / 'summary.json').write_text(json.dumps(s))
    return lid, lambda: bake_location_check.register(lid)


BAKES = {'bake_lgd_districts': (bake_lgd_districts, _setup_lgd_districts),
         'bake_lgd_status': (bake_lgd_status, _setup_lgd_status),
         'bake_wards_delhi': (bake_wards_delhi, _setup_wards_delhi),
         'bake_location_check': (bake_location_check, _setup_location_check)}


def _bake(name, mp, tmp, catalog_text, as_is=dict):
    mod, setup = BAKES[name]
    cat = tmp / 'catalog.json'
    cat.write_text(catalog_text)
    mp.setattr(mod, 'CATALOG', cat)
    work = tmp / 'work'
    work.mkdir()
    lid, register = setup(mp, work, as_is)
    return cat, lid, register


@pytest.mark.parametrize('name', BAKES)
def test_register_fed_the_current_entry_writes_the_catalog_back_unchanged(name, monkeypatch, tmp_path):
    gated = []
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', gated.append)  # the real gate reads the terms online
    before = CATALOG.read_text()
    cat, lid, register = _bake(name, monkeypatch, tmp_path, before)
    register()
    assert cat.read_text() == before
    assert gated == [lid]


@pytest.mark.parametrize('name', BAKES)
def test_register_refuses_a_supported_layer_that_is_non_commercial(name, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    catalog = json.loads(CATALOG.read_text())
    cat, lid, register = _bake(name, monkeypatch, tmp_path, json.dumps(catalog),
                               as_is=lambda prev: {**prev, 'licence': 'CC-BY-NC-4.0',
                                                   'supported_by': [{'name': 'Org A', 'until': '2027-12-31'}]})
    with pytest.raises(pipeline.SupportedLayerNotOpen):
        register()
    assert json.loads(cat.read_text()) == catalog


@pytest.mark.parametrize('name', BAKES)
def test_register_stops_when_the_licence_terms_changed(name, monkeypatch, tmp_path):
    def changed(layer_id):
        raise RuntimeError(f'{layer_id}: terms changed')
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', changed)
    before = CATALOG.read_text()
    cat, lid, register = _bake(name, monkeypatch, tmp_path, before)
    with pytest.raises(RuntimeError, match=lid):
        register()
    assert cat.read_text() == before
