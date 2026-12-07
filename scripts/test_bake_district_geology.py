"""Tests for scripts/bake_district_geology.py."""
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_district_geology as bdg  # noqa: E402
import geology_classes as gc  # noqa: E402
import pipeline  # noqa: E402


def test_pct_text_rounds_and_marks_slivers():
    assert bdg.pct_text(54.4, 100) == '54%'
    assert bdg.pct_text(0.4, 100) == '<1%'
    assert bdg.pct_text(1, 0) == '<1%'


def test_top_text_merges_names_ranks_and_marks_more():
    items = [('GRANITE', 30.0), ('GNEISS', 50.0), (' GRANITE ', 10.0), (None, 5.0), ('SCHIST', 5.0)]
    assert bdg.top_text(items, 2, 'not named') == 'GNEISS 50%, GRANITE 40%, ...'
    assert bdg.top_text(items, 9, 'not named') == 'GNEISS 50%, GRANITE 40%, SCHIST 5%, not named 5%'
    assert bdg.top_text([], 3, '') is None


def square(x0, x1, y0=20.0, y1=21.0):
    return f"ST_GeomFromText('POLYGON(({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))')"


def bbox(x0, x1, y0=20.0, y1=21.0):
    return f"{{'xmin': {x0}, 'ymin': {y0}, 'xmax': {x1}, 'ymax': {y1}}}"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """One district (77-78E, 20-21N): 1:50k granite on its west half (a second, overlapping sheet maps its west
    quarter again), 1:50k UNMAPPED on the next quarter, nothing at 1:50k on the east quarter; the 1:2M map's
    BHANDER Gp. and a pediplain landform over all of it."""
    work, raw = tmp_path / 'work', tmp_path / 'raw'
    work.mkdir()
    raw.mkdir()
    con = duckdb.connect()
    con.execute('INSTALL spatial; LOAD spatial')
    con.execute(f"""COPY (SELECT * FROM (VALUES
        (1, 'GRANITE\r\n', 'ARCHAEAN', 'PENINSULAR GNEISSIC COMPLEX', NULL::VARCHAR, {square(77, 77.5)}, {bbox(77, 77.5)}),
        (2, 'UNMAPPED', NULL, NULL, NULL, {square(77.5, 77.75)}, {bbox(77.5, 77.75)}),
        (3, 'GRANITE', 'ARCHAEAN', 'PENINSULAR GNEISSIC COMPLEX', NULL, {square(77, 77.25)}, {bbox(77, 77.25)}))
        t(gid, lithologic, age, group_name, supergroup, geometry, bbox))
        TO '{work / 'lith50k.one_copy.parquet'}' (FORMAT PARQUET)""")
    con.execute(f"""COPY (SELECT 'BHANDER Gp.' AS index_, 'NEOPROTEROZOIC' AS age, NULL::VARCHAR AS group_,
        'VINDHYAN' AS supergroup, {square(76, 79)} AS geometry, {bbox(76, 79)} AS bbox)
        TO '{raw / 'NGDR_Geology_2M.parquet'}' (FORMAT PARQUET)""")
    con.execute(f"""COPY (SELECT 'Pediment Pediplain Complex' AS legend_sho, {square(76, 79)} AS geometry,
        {bbox(76, 79)} AS bbox) TO '{raw / 'NGDR_Geomorphology_250k.parquet'}' (FORMAT PARQUET)""")
    con.execute(f"""COPY (SELECT 7 AS OBJECTID, 501 AS dist_lgd, 'Testpur' AS dtname, 27 AS state_lgd,
        'Teststate' AS stname, {square(77, 78)} AS geometry) TO '{work / 'lgd_districts.parquet'}' (FORMAT PARQUET)""")
    lookup = tmp_path / 'lookup.csv'
    gc.write_lookup([('1:50k', 'GRANITE'), ('1:50k', 'UNMAPPED'),
                     ('1:2M', 'BHANDER Gp.', 'clastic', 'overlay: 90% of its area on the 1:50,000 map')], lookup)
    monkeypatch.setattr(gc, 'LOOKUP', lookup)
    monkeypatch.setattr(bdg, 'WORK', work)
    monkeypatch.setattr(bdg, 'RAW', raw)
    return pipeline.make_con(database=work / 'overlay.duckdb')


def rows_by_class(db):
    bdg.overlay(db)
    return {r[4]: dict(zip(bdg.COLUMNS, r)) for r in bdg.feature_rows(db)}


def test_one_feature_per_class_with_1to2m_fill_where_1to50k_has_no_rock(world):
    rows = rows_by_class(world)
    assert set(rows) == {'granite', 'clastic'}
    g, c = rows['granite'], rows['clastic']
    assert (g['scale'], c['scale']) == ('1:50,000', '1:2,000,000')
    assert g['share_pct'] == pytest.approx(50, abs=0.5) and c['share_pct'] == pytest.approx(50, abs=0.5)
    assert g['share_pct'] + c['share_pct'] == pytest.approx(100, abs=0.01)
    assert (g['rock'], g['cover_type']) == ('Granite and related rocks', 'bedrock')
    assert g['ages'] == 'Archaean 100%' and c['ages'] == 'Neoproterozoic 100%'
    assert g['main_units'] == 'GRANITE 100%' and c['main_units'] == 'BHANDER Gp. 100%'
    assert g['rock_groups'] == 'PENINSULAR GNEISSIC COMPLEX 100%' and c['rock_groups'] == 'VINDHYAN 100%'
    for r in rows.values():
        assert (r['dist_lgd'], r['dtname'], r['state_lgd'], r['stname']) == (501, 'Testpur', 27, 'Teststate')
        assert r['mapped_50k_pct'] == pytest.approx(50, abs=0.5)
        assert r['fill_2m_pct'] == pytest.approx(50, abs=0.5)
        assert r['landforms'] == 'Pediment Pediplain Complex 100%'
        assert r['rock_landforms'] == 'Pediment Pediplain Complex 100%'
        assert r['vs_india'] == pytest.approx(1.0)   # the only district is all of "India" here
        assert r['district_km2'] == pytest.approx(r['area_km2'] * 100 / r['share_pct'], rel=1e-3)


def test_a_second_bake_reuses_every_overlay_step(world):
    first = rows_by_class(world)
    world.execute("DELETE FROM shapes WHERE cls = 'clastic'")   # were the step rerun, clastic would come back
    second = rows_by_class(world)
    assert set(first) == {'granite', 'clastic'} and set(second) == {'granite'}


def test_a_wording_missing_from_the_lookup_stops_the_bake(world, tmp_path):
    gc.write_lookup([('1:50k', 'GRANITE'), ('1:2M', 'BHANDER Gp.')], gc.LOOKUP)
    with pytest.raises(SystemExit, match='UNMAPPED'):
        bdg.overlay(world)


def test_catalog_text_is_plain_and_within_limits():
    s = {'rows': 9000, 'districts': 786, 'fill_districts': 40, 'names': {f: f'x.{f}' for f in bdg.EXT},
         'sizes': {f: 1 for f in bdg.EXT}, 'fetched_at': '2026-12-07T00:00:00+00:00'}
    e = bdg.catalog_entry(s)
    meta = bdg.level_meta()
    text = e['notes'] + ''.join(str(v) for v in meta.values())
    assert '—' not in text
    assert len(meta['seo_description']) <= 158
    assert e['licence'] == 'CC0-1.0' and e['requested_by'] == {'name': 'Ashwin Mahesh'}
    assert set(bdg.EXT) <= set(e)
    assert 'at the surface' in e['notes'] and 'not GSI' in e['notes']
    assert 'Filter & export' not in e['notes']
    held = bdg.catalog_entry({**s, 'held_back': ['geojson', 'kml']})['notes']
    assert 'No whole-layer GeoJSON or KML' in held and 'Filter & export' in held


def test_formats_over_the_publishing_limit_are_left_out_of_the_summary():
    files = {'sizes': {'parquet': 3 * 10**8, 'geojson': 1_067_000_000, 'kml': 895_000_000, 'pmtiles': 10**8},
             'names': {'parquet': 'a.parquet', 'geojson': 'a.geojson', 'kml': 'a.kml', 'pmtiles': 'a.pmtiles'}}
    out = bdg.published(files)
    assert set(out['names']) == set(out['sizes']) == {'parquet', 'pmtiles'}
    assert out['held_back'] == ['geojson', 'kml']


def test_vs_india_is_the_district_share_over_the_national_share():
    assert bdg.vs_india(30.0, {'basalt': 0.15}, 'basalt') == 2.0
    assert bdg.vs_india(30.0, {'basalt': 0.0}, 'basalt') is None
    assert bdg.vs_india(30.0, {'water': 0.01}, 'water') is None
    assert bdg.vs_india(30.0, {'not_mapped': 0.01}, 'not_mapped') is None
    assert bdg.vs_india(1.0, {'ice': 0.001}, 'ice') == 10.0


def test_every_tile_field_is_a_column():
    assert set(bdg.TILE_FIELDS) <= set(bdg.COLUMNS)
