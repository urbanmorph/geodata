"""The Gujarat DP seats release bake: the upstream report's evidence and the release's Census check.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_gujarat_dp_seats.py -q
"""
from __future__ import annotations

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
