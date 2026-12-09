"""The Gujarat DP seats release bake: the upstream report's evidence, the release's Census check and the entry's
village table.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_gujarat_dp_seats.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_gujarat_dp_seats as bake  # noqa: E402


def test_report_evidence_drops_the_review_bookkeeping_and_census_figures():
    text = ("supersedes: fix 1 (swapped LGD polygons, owner-approved rule): corrected, drawn with the partner code's "
            "polygon. Evidence: (a) names agree; TP 3 printed 7727 = 6433 + 1294 (Census) exactly; 7.4 km apart. "
            "Pair listed in upstream_swaps.csv for reporting to the source")
    got = bake.plain_evidence(text)
    assert got.startswith('(a) names agree') and 'upstream_swaps' not in got and 'fix 1' not in got
    assert not any(x in got for x in ('7727', '6433', '1294')) and '|' not in bake.plain_evidence('a | b')


def test_release_check_flags_a_census_column_and_an_unlisted_one(tmp_path):
    p = tmp_path / 'v.csv'
    p.write_text('id,census_diff_pct\na,3.1\n')
    got = bake.census_check([p], [{'dp_no': 1, 'population_2011_printed': 5}], [])
    assert any('census_diff_pct' in why for _, why in got)
    assert ('release', 'column not listed: population_2011_printed') in got
    clean = tmp_path / 'c.csv'
    clean.write_text('district,dp_no\nDang,1\n')
    assert bake.census_check([clean], [{'dp_no': 1}], []) == []


STAGED = {'entry': {'id': 'gujarat_dp_seats_2026', 'rows': 3},
          'level_meta': {'label': 'Gujarat District Panchayat seats'},
          'village_table': {'village_csv': {'url': 'https://data.bharatlas.com/e/V.1.csv', 'bytes': 10},
                            'village_parquet': {'url': 'https://data.bharatlas.com/e/V.2.parquet', 'bytes': 5}}}


def test_the_village_table_rides_on_the_entry_as_a_table_with_its_files():
    got = bake.with_tables(STAGED, 12)
    assert got['id'] == 'gujarat_dp_seats_2026' and got['rows'] == 3
    assert got['tables'] == [{
        'id': 'villages', 'title': 'Villages and their seats',
        'description': ('Each village the orders list, with its LGD code, Taluka Panchayat seat and District '
                        'Panchayat seat'),
        'rows': 12, 'csv': {'url': 'https://data.bharatlas.com/e/V.1.csv', 'bytes': 10},
        'parquet': {'url': 'https://data.bharatlas.com/e/V.2.parquet', 'bytes': 5}}]
    assert 'tables' not in STAGED['entry']   # the staged entry is not changed in place
    assert bake.with_tables({**STAGED, 'entry': got}, 12) == got   # idempotent


def test_register_writes_the_entry_with_its_table(tmp_path, monkeypatch):
    (tmp_path / 'catalog_entry.json').write_text(json.dumps(STAGED))
    (tmp_path / 'summary.json').write_text(json.dumps({'village_rows': 12}))
    (tmp_path / 'catalog.json').write_text(json.dumps({'layers': []}))
    seen = []
    monkeypatch.setattr(bake, 'OUT', tmp_path)
    monkeypatch.setattr(bake, 'CATALOG', tmp_path / 'catalog.json')
    monkeypatch.setattr(bake.pipeline, 'upsert_layer', lambda cat, entry, meta: seen.append(entry))
    bake.register()
    assert seen[0]['tables'][0]['id'] == 'villages' and seen[0]['tables'][0]['rows'] == 12
