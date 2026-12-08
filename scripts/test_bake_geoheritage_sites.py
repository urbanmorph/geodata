"""Tests for bake_geoheritage_sites: the reviewed site list, its check against the official list, and the bake."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_geoheritage_sites as gh  # noqa: E402
import pipeline  # noqa: E402


def test_the_reviewed_list_reads_and_is_whole():
    sites = gh.read_sites(gh.SITES)
    assert len(sites) == len({s['site_id'] for s in sites})
    assert {s['precision'] for s in sites} <= set(gh.PRECISION)
    assert {s['status'] for s in sites} <= set(gh.STATUS)
    assert {s['source'] for s in sites} <= set(gh.SOURCE_TEXT)
    monuments = [s for s in sites if s['status'] == 'National Geological Monument']
    assert len(monuments) == 35          # Wikipedia's count, 2026: the 32 of 2016 and three since
    assert all(6 <= s['lat'] <= 37 and 68 <= s['lon'] <= 98 for s in sites)


def test_read_sites_refuses_an_unknown_precision(tmp_path):
    text = gh.SITES.read_text().splitlines()
    bad = tmp_path / 'sites.csv'
    bad.write_text('\n'.join([text[0], text[1].replace(',site,', ',roughly,')]) + '\n')
    with pytest.raises(ValueError, match='precision'):
        gh.read_sites(bad)


def record(sno, state, text):
    return {'s_no_': sno, 'state': state, 'geological_heritage_site__national_geological_monument': text}


def test_every_official_row_has_a_site():
    sites = [{'site_id': 'a', 'datagov_sno': 1}, {'site_id': 'b', 'datagov_sno': 2}]
    gh.check_official(sites, [record(1, 'X', 'Site A'), record(2, 'Y', 'NA')])   # an NA row may be filled in


def test_a_new_official_row_stops_the_bake():
    sites = [{'site_id': 'a', 'datagov_sno': 1}]
    with pytest.raises(SystemExit, match='3'):
        gh.check_official(sites, [record(1, 'X', 'Site A'), record(3, 'Z', 'Site C')])


def test_the_saved_official_list_matches_the_reviewed_list():
    raw = gh.RAW / 'datagov_2016.json'
    if not raw.exists():
        pytest.skip('official list not fetched')
    gh.check_official(gh.read_sites(gh.SITES), json.loads(raw.read_text())['records'])


def test_pressure_text():
    assert gh.pressure_text(None, 0, [], [], False) == 'none mapped within 5 km'
    text = gh.pressure_text(1.24, 2, ['Zinc (Zawar)'], ['Block X'], True)
    assert text == ('mine or adit 1.2 km away (2 within 5 km); GSI deposit within 5 km: Zinc (Zawar); '
                    'coal block within 5 km: Block X; inside recorded forest')


def test_catalog_entry_credits_the_sources():
    s = {'rows': 37, 'monuments': 35, 'names': {'parquet': 'G.abc.parquet'}, 'sizes': {'parquet': 10},
         'fetched_at': '2026-12-07T00:00:00+00:00', 'held_back': []}
    entry = gh.catalog_entry(s)
    assert entry['licence'] == 'CC-BY-4.0'
    assert entry['id'] == 'geoheritage_sites' and entry['rows'] == 37
    assert 'Geological Survey of India' in entry['attribution']['primary']['name']
    assert 'Wikidata' in entry['notes'] and 'OpenStreetMap' in entry['notes']
    # where the points come from and how near they are, counted from the reviewed list
    sites = gh.read_sites(gh.SITES)
    on_site = sum(x['precision'] == 'site' for x in sites)
    assert f'{on_site} of the {len(sites)} points are the site itself' in entry['notes']
    assert 'Local Government Directory' in entry['notes'] and 'Mandro' in entry['notes'] and 'Karai' in entry['notes']
    assert 'Siwalik Fossil Park, Maradihalli and Varkala are placed' not in entry['notes']
    assert '—' not in entry['notes'] and '—' not in json.dumps(gh.level_meta())


def test_bake_joins_district_rock_landform_and_pressure(tmp_path, monkeypatch):
    """A synthetic site on a granite district with a mine 1 km east and a coal block 3 km north."""
    con = pipeline.make_con()

    def write(name, sql):
        path = tmp_path / f'{name}.parquet'
        con.execute(f"COPY ({sql}) TO '{path}' (FORMAT PARQUET)")
        return path

    box = "ST_GeomFromText('POLYGON((77 12, 78 12, 78 13, 77 13, 77 12))')"
    files = {
        'districts': write('d', f"SELECT 1 AS OBJECTID, 572 AS dist_lgd, 'Testpur' AS dtname, 29 AS state_lgd, "
                                f"'KARNATAKA' AS stname, {box} AS geometry"),
        'lith': write('l', f"SELECT 'GRANITE' AS lithologic, 'ARCHAEAN' AS age, 'Dharwar' AS group_name, "
                           f"NULL::VARCHAR AS supergroup, NULL::VARCHAR AS formation, {box} AS geometry, "
                           "{'xmin': 77.0, 'ymin': 12.0, 'xmax': 78.0, 'ymax': 13.0} AS bbox"),
        'landforms': write('g', f"SELECT 'Pediplain' AS legend_sho, {box} AS geometry, "
                                "{'xmin': 77.0, 'ymin': 12.0, 'xmax': 78.0, 'ymax': 13.0} AS bbox"),
        'district_geology': write('dg', "SELECT 572 AS dist_lgd, 'granite' AS rock_class, '1:50,000' AS scale, "
                                        "88.5::DOUBLE AS share_pct, 12.3::DOUBLE AS vs_india"),
        'mines': write('m', "SELECT 'mineshaft' AS man_made, 'Old shaft' AS name, NULL::VARCHAR AS historic, "
                            "NULL::VARCHAR AS natural, "
                            "ST_Point(77.5092, 12.5) AS geometry"),
        'deposits': write('dep', "SELECT 'Gold' AS mineral_or, 'Testpur' AS locality, "
                                 "ST_Point(77.52, 12.51) AS geometry"),
        'coal': write('c', "SELECT 'North Block' AS block_name, "
                           "ST_GeomFromText('POLYGON((77.49 12.527, 77.51 12.527, 77.51 12.54, 77.49 12.54, "
                           "77.49 12.527))') AS geometry"),
        'forest': write('f', "SELECT ST_GeomFromText('POLYGON((70 30, 71 30, 71 31, 70 31, 70 30))') AS geometry"),
    }
    monkeypatch.setattr(gh, 'INPUTS', files)
    monkeypatch.setattr(gh, 'lookup_class', lambda text: 'granite')
    site = {'site_id': 'test', 'name': 'Test rock', 'what': 'A rock', 'status': 'National Geological Monument',
            'declared': 1975, 'datagov_sno': 1, 'unesco_tentative': False, 'state': 'Karnataka', 'place': 'Testpur',
            'district_named': 'Testpur', 'wikidata': 'Q1', 'location_from': 'Q1', 'lat': 12.5, 'lon': 77.5,
            'precision': 'site', 'source': 'mines_2016'}
    rows = gh.site_rows(pipeline.make_con(), [site])
    (row,) = rows
    assert row['dtname'] == 'Testpur' and row['dist_lgd'] == 572
    assert row['rock'] == 'Granite and related rocks' and row['rock_class'] == 'granite'
    assert row['gsi_rock'] == 'GRANITE' and row['rocks_1km'] == 'GRANITE 100%'
    assert row['rock_share_pct'] == 88.5 and row['rock_vs_india'] == 12.3
    assert row['landform'] == 'Pediplain'
    assert row['nearest_mine_km'] == pytest.approx(1.0, abs=0.05) and row['mines_5km'] == 1
    assert row['deposits_5km'] == 'Gold (Testpur)'
    assert row['coal_blocks_5km'] == 'North Block'
    assert row['in_recorded_forest'] is False
    assert row['source_url'] == gh.SOURCE_URL['mines_2016']


def test_tile_fields_are_columns():
    assert set(gh.TILE_FIELDS) <= set(gh.COLUMNS)
