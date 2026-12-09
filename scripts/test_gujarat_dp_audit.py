"""Census 2011 audit of the Gujarat DP files that are, or might be, published: no Census figure and no difference
precise enough to work one out from a printed figure.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_audit.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import audit  # noqa: E402


def _tree(root: Path) -> Path:
    d = root / 'reconciled' / 'dang'
    d.mkdir(parents=True)
    return d


def test_a_clean_tree_passes(tmp_path):
    d = _tree(tmp_path)
    (d / 'villages.csv').write_text('id,evidence\nA:1:1,population: DP seat 3 closes exactly\n')
    (d / 'checks.json').write_text(json.dumps({'census_source': 'Census 2011 PCA, no licence stated',
                                               'skipped': {'no_census': 2},    # a count of seats, not a figure
                                               'population_dp': {'off': [['DP 4', 100, 'Census sum above printed '
                                                                                       'by 2-5%']],
                                                                 'off_fields': ['seat', 'printed', 'census_diff_band']}}))
    (d / 'village_pop_check.csv').write_text('id,printed,census_diff_band\nA:1:1,500,Census below printed by 25-50%\n')
    (tmp_path / 'reconciled' / 'readiness.csv').write_text('district,status,notes\ndang,ready,"Census #; p7, TP 3"\n')
    assert audit.audit_root(tmp_path) == []


def test_every_leak_kind_is_found_in_csv_json_and_notes(tmp_path):
    d = _tree(tmp_path)
    (d / 'village_pop_check.csv').write_text('id,printed,census_diff_pct\nA:1:1,500,-44.4\n')
    (d / 'seat_checks.csv').write_text('kind,note\nx,Census population 4321\n')
    (d / 'checks.json').write_text(json.dumps({'population_off': [{'seat': 'x', 'printed': 9, 'diff_pct': -3.1}],
                                               'off_fields': ['seat', 'printed', 'census_diff_pct'],
                                               'census_sum': 1234}))
    (d / 'review.csv').write_text('id,pop_note\nA:1:1,printed total equals the Census 2011 sum within 0.37%\n')
    (tmp_path / 'reconciled' / 'readiness.csv').write_text('district,status,notes\ndang,ready,Census 2011 says 5580\n')
    (tmp_path / 'reconciled' / 'layer_notes.md').write_text('Census population 2468 here\n')
    got = {(Path(f).name, why.split(':')[0]) for f, why in audit.audit_root(tmp_path)}
    assert ('village_pop_check.csv', 'Census number column census_diff_pct') in got
    assert ('seat_checks.csv', 'Census figure in text') in got
    assert ('checks.json', 'Census number key diff_pct') in got
    assert ('checks.json', 'Census number key census_sum') in got
    assert ('checks.json', 'Census number key off_fields') in got
    assert ('review.csv', 'Census figure in text') in got
    assert ('readiness.csv', 'Census figure in text') in got
    assert ('layer_notes.md', 'Census figure in text') in got


def test_review_records_are_internal_and_not_audited(tmp_path):
    _tree(tmp_path)
    for name in ('review_log.csv', 'recheck_log.csv', 'dang_third_look.csv', 'dang_fragments.csv'):
        (tmp_path / 'reconciled' / name).write_text('note\nCensus population 4321\n')
    assert audit.audit_root(tmp_path) == []


def test_a_difference_is_written_as_a_band_never_as_a_figure():
    assert audit.diff_band(-0.3) == 'Census sum below printed by under 0.5%'
    assert audit.diff_band(3.1) == 'Census sum above printed by 2-5%'
    assert audit.diff_band(-44.4) == 'Census sum below printed by 25-50%'
    assert audit.diff_band(250.0) == 'Census sum above printed by over 50%'
    assert audit.diff_band(0.0) == 'equal'


def test_release_rows_carry_only_their_listed_columns():
    ok = [{'dp_no': 1, 'villages': '1 A'}]
    assert audit.release_leaks(ok, ['dp_no', 'villages']) == []
    bad = [{'dp_no': 1, 'population_2011_printed': 3, 'evidence': 'x'}]
    assert sorted(audit.release_leaks(bad, ['dp_no'])) == ['evidence', 'population_2011_printed']
