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
    vals = ', '.join(f"('{c}', '{n}', '{d}', '{dn}', 'Delhi')" for c, n, d, dn in rows)
    con.execute(f"COPY (SELECT * FROM (VALUES {vals}) t(subdistrict_code, subdistrict_name, district_code, "
                f"district_name, state_name)) TO '{path}' (FORMAT PARQUET)")


def bake(con, tmp_path, layer_rows, lgd_rows):
    src, lgd, out = tmp_path / 'src.parquet', tmp_path / 'lgd.parquet', tmp_path / 'out.parquet'
    write_layer(con, src, layer_rows)
    write_lgd(con, lgd, lgd_rows)
    con.execute(b.status_sql(SUB, src, {'subdistricts': lgd}, out, '2026-12-06'))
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


# ── blocks, panchayats, villages ─────────────────────────────────────────────

def test_a_text_code_is_read_as_a_number_and_an_empty_one_has_no_code(con, tmp_path):
    gp = b.LAYERS['lgd_panchayats']
    src, out = tmp_path / 'src.parquet', tmp_path / 'out.parquet'
    con.execute(f"COPY (SELECT * FROM (VALUES ('101', 'Rampur', 5, ST_Point(77, 28)), ('', 'Unnamed', 5, "
                f"ST_Point(77, 28)), ('999', 'Gone', 5, ST_Point(77, 28))) t(gp_code, gp_name, dt_lgd, geometry)) "
                f"TO '{src}' (FORMAT PARQUET)")
    lists = {'pri_local_bodies': tmp_path / 'pri.parquet', 'gp_mapping': tmp_path / 'map.parquet'}
    con.execute(f"COPY (SELECT * FROM (VALUES ('101', 'Rampur', 'Gram Panchayat', 'Haryana'), "
                f"('7', 'Samiti', 'Panchayat Samiti', 'Haryana')) t(local_body_code, local_body_name, "
                f"local_body_type_name, state_name)) TO '{lists['pri_local_bodies']}' (FORMAT PARQUET)")
    con.execute(f"COPY (SELECT * FROM (VALUES ('101', '792', 'Hansi'), ('101', '792', 'Hansi')) "
                f"t(local_body_code, district_code, district_name)) TO '{lists['gp_mapping']}' (FORMAT PARQUET)")
    con.execute(b.status_sql(gp, src, lists, out, '2026-12-06'))
    rows = {r[0]: r[1:] for r in con.execute(
        f"SELECT gp_name, lgd_status, lgd_name, dist_lgd_now, dtname_now FROM '{out}'").fetchall()}
    assert rows == {'Rampur': ('current', 'Rampur', 792, 'Hansi'), 'Unnamed': ('no_code', None, None, None),
                    'Gone': ('not_in_lgd', None, None, None)}


def test_only_village_level_panchayats_count_as_the_current_list():
    sql = b.LAYERS['lgd_panchayats']['lgd_sql']
    assert 'gram panchayat' in sql.lower() and 'panchayat samiti' not in sql.lower()


def test_the_notes_name_the_states_with_no_shapes_at_all():
    s = {'rows': 319287, 'current': 224601, 'not_in_lgd': 2383, 'no_code': 53275, 'lgd_missing': 35406,
         'lgd_total': 260007, 'lgd_date': '2026-12-06', 'moved': 100, 'states_not_drawn': ['Ladakh', 'Sikkim']}
    n = b.notes(b.LAYERS['lgd_panchayats'], s)
    assert 'Ladakh and Sikkim' in n and 'gram panchayats' in n.lower() and 'Authoritative' not in n


def test_the_big_layers_keep_their_download_formats_and_credit_ramseraph():
    for layer in ('lgd_panchayats', 'lgd_villages'):
        assert b.LAYERS[layer]['formats'] == ['parquet', 'shapefile']
    assert b.LAYERS['lgd_blocks']['formats'] == ['parquet', 'geojson', 'kml', 'shapefile']
    for layer, cfg in b.LAYERS.items():
        assert 'ramSeraph' in cfg['attribution']['publisher']['name']
        assert 'NIC Bharatmaps' in cfg['attribution']['primary']['name']


def test_a_rebuilt_entry_keeps_formats_it_did_not_bake_and_takes_the_credit():
    cfg = b.LAYERS['lgd_villages']
    prev = {'id': 'lgd_villages', 'pmtiles': {'url': 'old.pmtiles', 'bytes': 1}, 'geojson': None,
            'parquet': {'url': 'old.parquet', 'bytes': 1}, 'licence': 'CC0-1.0', 'notes': 'Authoritative.'}
    s = {'rows': 3, 'current': 1, 'not_in_lgd': 1, 'no_code': 1, 'lgd_missing': 0, 'lgd_total': 1, 'moved': 0,
         'lgd_date': '2026-12-06', 'states_not_drawn': [],
         'names': {'parquet': 'LGD_Villages.abcd1234.parquet', 'shapefile': 'LGD_Villages.abcd1234.shp.zip'},
         'sizes': {'parquet': 5, 'shapefile': 6}}
    e = b.catalog_entry(prev, cfg, s)
    assert e['pmtiles'] == {'url': 'old.pmtiles', 'bytes': 1} and e['geojson'] is None
    assert e['parquet']['url'].endswith('/admin/villages/LGD_Villages.abcd1234.parquet')
    assert e['attribution'] == cfg['attribution'] and e['licence'] == 'CC0-1.0'
