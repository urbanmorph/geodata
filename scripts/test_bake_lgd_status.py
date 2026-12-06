"""LGD status columns on a published LGD layer: each unit's standing in LGD's current list, added beside the
source columns, which stay exactly as published.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_lgd_status.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_lgd_status as b  # noqa: E402
from pipeline import make_con  # noqa: E402

SUB = b.LAYERS['lgd_subdistricts']


@pytest.fixture
def con():
    return make_con()


def write_layer(con, path, rows):
    """A small published layer: subdt_lgd, sdtname, dist_lgd, dtname and a point geometry."""
    vals = ', '.join(f"({c}, '{n}', {d}, '{dn}', ST_Point(77 + {i} / 10, 28))"
                     for i, (c, n, d, dn) in enumerate(rows))
    con.execute(f"COPY (SELECT * FROM (VALUES {vals}) t(subdt_lgd, sdtname, dist_lgd, dtname, geometry)) "
                f"TO '{path}' (FORMAT PARQUET)")


def write_lgd(con, path, rows):
    vals = ', '.join(f"('{c}', '{n}', '{d}', '{dn}')" for c, n, d, dn in rows)
    con.execute(f"COPY (SELECT * FROM (VALUES {vals}) t(subdistrict_code, subdistrict_name, district_code, "
                f"district_name)) TO '{path}' (FORMAT PARQUET)")


def bake(con, tmp_path, layer_rows, lgd_rows):
    src, lgd, out = tmp_path / 'src.parquet', tmp_path / 'lgd.parquet', tmp_path / 'out.parquet'
    write_layer(con, src, layer_rows)
    write_lgd(con, lgd, lgd_rows)
    con.execute(b.status_sql(SUB, src, lgd, out, '2026-12-06'))
    cur = con.execute(f"SELECT * EXCLUDE (geometry) FROM '{out}' ORDER BY subdt_lgd, sdtname")
    cols = [c[0] for c in cur.description]
    return cols, [dict(zip(cols, r)) for r in cur.fetchall()]


def test_source_columns_stay_as_published_and_the_status_columns_follow(con, tmp_path):
    cols, rows = bake(con, tmp_path, [(430, 'Narela', 80, 'NORTH')], [('430', 'Narela', '794', 'Outer North')])
    assert cols == ['subdt_lgd', 'sdtname', 'dist_lgd', 'dtname'] + b.STATUS_COLUMNS
    r = rows[0]
    assert (r['subdt_lgd'], r['sdtname'], r['dist_lgd'], r['dtname']) == (430, 'Narela', 80, 'NORTH')


def test_a_unit_lgd_still_lists_is_current_with_its_current_name_and_district(con, tmp_path):
    _, [r] = bake(con, tmp_path, [(430, 'Narela', 80, 'NORTH')], [('430', 'Narela', '794', 'Outer North')])
    assert r['lgd_status'] == 'current'
    assert (r['lgd_name'], r['dist_lgd_now'], r['dtname_now'], r['lgd_date']) == (
        'Narela', 794, 'Outer North', '2026-12-06')


def test_a_unit_lgd_no_longer_lists_is_marked_and_keeps_no_current_values(con, tmp_path):
    _, [r] = bake(con, tmp_path, [(436, 'Defence Colony', 77, 'SOUTH')], [('430', 'Narela', '794', 'Outer North')])
    assert r['lgd_status'] == 'not_in_lgd'
    assert r['lgd_name'] is None and r['dist_lgd_now'] is None and r['dtname_now'] is None


def test_a_unit_without_an_lgd_code_says_so(con, tmp_path):
    _, rows = bake(con, tmp_path, [(0, 'Unnamed', 5, 'X'), (430, 'Narela', 80, 'NORTH')],
                   [('430', 'Narela', '794', 'Outer North')])
    assert [r['lgd_status'] for r in rows] == ['no_code', 'current']


def test_every_row_is_kept_once(con, tmp_path):
    _, rows = bake(con, tmp_path, [(430, 'A', 80, 'N'), (430, 'B', 80, 'N'), (999, 'C', 1, 'X')],
                   [('430', 'A', '794', 'Outer North')])
    assert len(rows) == 3


def test_the_notes_give_the_edition_the_counts_and_what_the_new_columns_mean():
    s = {'rows': 6471, 'current': 6117, 'not_in_lgd': 243, 'no_code': 111, 'lgd_missing': 995,
         'lgd_total': 7112, 'lgd_date': '2026-12-06', 'moved': 203}
    n = b.notes(SUB, s)
    assert 'December 2023' in n and '2026-12-06' in n and '995' in n and '7,112' in n and '203' in n
    assert 'lgd_status' in n and 'dist_lgd_now' in n
    assert '—' not in n and ' rows' not in n
