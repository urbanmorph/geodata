"""NWDP water-quality layers (CWC rivers, CPCB surface, Tamil Nadu and West Bengal groundwater): the pull
(licence checked, each CSV fetched once), reading the CSVs as published, one point per station with each
parameter's latest published value, the per-sample table, and the catalog entries.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_nwdp_water_quality.py -q
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_nwdp_water_quality as w  # noqa: E402
import pipeline  # noqa: E402

CWC = 'cwc_river_water_quality'


def package(name, licence='other-open', files=('swq_chemical_parameter_manual_cwc_ap_2021_2025.csv',)):
    return {'name': name, 'id': f'id-{name}', 'license_id': licence, 'license_title': 'Other (Open)',
            'license_url': None, 'organization': {'title': 'CWC'}, 'title': name, 'metadata_modified': '2026-12-01',
            'resources': [{'id': f'r-{f}', 'name': f, 'url': f'https://nwdp/{name}/download/{f}',
                           'last_modified': '2026-11-01', 'size': 10} for f in files]}


# ── pull ─────────────────────────────────────────────────────────────────────

def test_only_the_layer_s_own_files_are_taken():
    """The CPCB chemical dataset also carries a CWC biological file (a copy of rows in CWC's own dataset)."""
    p = package('x', files=('swq_chemical_parameter_manual_cpcb_ap_2021_2025.csv',
                            'swq_manual_chemical_parameters_cpcb_ap_1961_2020.csv',
                            'swq_chemical_parameter_manual_cpcb_ap_2026_2030.csv',
                            'swq_manual_biological_parameters_cwc_ml_2021_2025.csv'))
    got = w.chosen_resources(p, w.LAYERS['cpcb_surface_water_quality']['files'])
    assert [r['url'].rsplit('/', 1)[-1] for r in got] == ['swq_chemical_parameter_manual_cpcb_ap_2021_2025.csv']


def test_a_licence_other_than_the_reviewed_one_stops_the_pull(tmp_path):
    def get_json(url):
        return {'result': package(url.rsplit('=', 1)[-1], licence='other-closed')}
    with pytest.raises(w.LicenceDiffers, match='other-closed'):
        w.pull([CWC], tmp_path, get_json, lambda url, dest: None)


def test_the_pull_fetches_each_file_once_and_records_its_checksums(tmp_path):
    fetched = []

    def get_json(url):
        return {'result': package(url.rsplit('=', 1)[-1])}

    def download(url, dest):
        fetched.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'a,b\n1,2\n')
    first = w.pull([CWC], tmp_path, get_json, download, now='2026-12-12T00:00:00+00:00')[CWC]
    assert len(fetched) == 3                          # chemical, physical, biological
    res = first['parts']['chemical']['resources'][0]
    assert len(res['md5']) == 32 and len(res['sha256']) == 64
    assert res['bytes'] == 8 and first['parts']['chemical']['licence']['license_id'] == 'other-open'
    again = w.pull([CWC], tmp_path, get_json, download, now='2026-12-13T00:00:00+00:00')[CWC]
    assert len(fetched) == 3 and again == first       # nothing fetched, nothing re-dated


def test_a_new_portal_date_alone_does_not_re_date_the_pull(tmp_path):
    state = {'mod': '2026-12-01'}

    def get_json(url):
        return {'result': {**package(url.rsplit('=', 1)[-1]), 'metadata_modified': state['mod']}}

    def download(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'x')
    first = w.pull([CWC], tmp_path, get_json, download, now='2026-12-12T00:00:00+00:00')[CWC]
    state['mod'] = '2026-12-13'
    again = w.pull([CWC], tmp_path, get_json, download, now='2026-12-14T00:00:00+00:00')[CWC]
    assert again['pulled_at'] == first['pulled_at']
    assert again['parts']['chemical']['metadata_modified'] == '2026-12-13'


def test_the_pull_records_the_fingerprint_the_weekly_check_reads(tmp_path):
    import check_updates

    def get_json(url):
        return {'result': package(url.rsplit('=', 1)[-1])}

    def download(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'x')
    got = w.pull([CWC], tmp_path, get_json, download, now='2026-12-12T00:00:00+00:00')[CWC]
    name = w.LAYERS[CWC]['packages']['chemical']
    want = check_updates.fingerprint({'method': 'ckan', 'url': 'x'}, get_json('=' + name))[0]
    assert got['parts']['chemical']['fingerprint'] == want


def test_the_entry_records_the_first_dataset_s_file_fingerprint():
    e = w.catalog_entry(CWC, summary(CWC), {}, 'https://r2')
    assert e['source_check']['fingerprint'] == 'resources=1 content=chemical'


def test_the_state_layers_credit_the_departments_by_name():
    assert w.SPECS['tn_groundwater_quality'].attribution['name'] == (
        'State Ground and Surface Water Resources Data Centre (SG&SWRDC), Water Resources Department, Tamil Nadu, '
        'via NWIC National Water Data Portal')
    assert w.SPECS['wb_groundwater_quality'].attribution['name'] == (
        'State Water Investigation Directorate (SWID), Water Resources Investigation and Development Department, '
        'West Bengal, via NWIC National Water Data Portal')


def test_each_raw_file_has_a_mirror_key_under_its_layer_s_source_prefix(tmp_path):
    rec = {'parts': {'chemical': {'package': 'pkg', 'resources': [
        {'file': 'a_2021_2025.csv', 'bytes': 3, 'md5': '0123456789abcdef0123456789abcdef', 'url': 'u'}]}}}
    (tmp_path / CWC).mkdir()
    (tmp_path / CWC / 'pull.json').write_text(json.dumps(rec))
    got = w.mirror_list([CWC], tmp_path)
    assert got == [{'layer': CWC, 'path': str(tmp_path / 'pkg' / 'a_2021_2025.csv'), 'bytes': 3,
                    'md5': '0123456789abcdef0123456789abcdef', 'url': 'u', 'part': 'chemical',
                    'key': 'water/cwc-river-water-quality/source/chemical/a_2021_2025.01234567.csv'}]


def test_a_file_changed_upstream_is_fetched_again(tmp_path):
    state = {'lm': '2026-11-01'}

    def get_json(url):
        p = package(url.rsplit('=', 1)[-1])
        for r in p['resources']:
            r['last_modified'] = state['lm']
        return {'result': p}
    fetched = []

    def download(url, dest):
        fetched.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'x')
    w.pull([CWC], tmp_path, get_json, download)
    state['lm'] = '2026-12-01'
    w.pull([CWC], tmp_path, get_json, download)
    assert len(fetched) == 6


# ── reading the CSVs ─────────────────────────────────────────────────────────

def test_column_names_lose_only_line_breaks_and_repeated_spaces():
    assert w.clean_name('EC \n(µ S-cm at 25 ° C)') == 'EC (µ S-cm at 25 ° C)'
    assert w.clean_name('Total\nAlkalinity\n(mg/L)') == 'Total Alkalinity (mg/L)'
    assert w.clean_name('Fluoride (mg/L)') == 'Fluoride (mg/L)'


def test_a_csv_is_read_as_published_without_its_byte_order_mark(tmp_path):
    f = tmp_path / 'a.csv'
    f.write_bytes('﻿SlNo,Station,"TDS\n(mg/L)"\r\n1,Alladupalli,""\r\n2,X,407.6\r\n'.encode())
    header, rows = w.read_csv(f)
    assert header == ['SlNo', 'Station', 'TDS (mg/L)']
    assert rows == [{'SlNo': '1', 'Station': 'Alladupalli', 'TDS (mg/L)': ''},
                    {'SlNo': '2', 'Station': 'X', 'TDS (mg/L)': '407.6'}]


@pytest.mark.parametrize('text,want', [
    ('02-01-2021 08:00', datetime(2021, 1, 2, 8, 0)),
    ('07-01-2015', datetime(2015, 1, 7)),
    ('08-Jan-21', datetime(2021, 1, 8)),
    ('April,2024', datetime(2024, 4, 1)),
    ('Nov,2024', datetime(2024, 11, 1)),
    ('', None),
    ('sometime', None),
])
def test_sample_times_in_each_published_form(text, want):
    assert w.sample_time(text) == want


@pytest.mark.parametrize('value,has', [('0', True), ('BDL', True), ('7.2', True), ('', False), ('  ', False),
                                       ('NA', False), ('-', False), ('_', False), (None, False)])
def test_what_counts_as_a_value(value, has):
    assert w.has_value(value) is has


# ── stations ─────────────────────────────────────────────────────────────────

ST = ['Station', 'Latitude', 'Longitude']


def sample(t, part='chemical', **kw):
    return {'dataset': part, 'source_file': f'{part}.csv', 'Station': 'Paradih', 'Latitude': '22.1',
            'Longitude': '85.615', 'Data Acquisition Time': t, **kw}


def test_a_station_is_one_point_even_when_its_coordinates_are_written_differently():
    rows = [sample('02-01-2021 08:00', F='0.2'),
            sample('02-01-2021 08:00', 'biological', Longitude='85.61500000', BOD='1.1')]
    got = w.stations(rows, ST, 'Data Acquisition Time', ['F', 'BOD'])
    assert len(got) == 1
    assert got[0]['samples'] == 1 and got[0]['F'] == '0.2' and got[0]['BOD'] == '1.1'


def test_the_values_are_those_of_the_last_sample_only():
    """Every dataset part's row at the station's last sample time; a blank there stays blank (owner, 12 Dec)."""
    rows = [sample('01-03-2022 08:00', F='0.9', pH='7.1'),
            sample('01-01-2023 08:00', F='', pH='7.5'),                        # fluoride not measured last time
            sample('01-01-2023 08:00', 'biological', BOD='2.3'),
            sample('01-06-2021 08:00', F='0.4', pH='8.0')]
    s = w.stations(rows, ST, 'Data Acquisition Time', ['F', 'pH', 'BOD'])[0]
    assert (s['F'], s['pH'], s['BOD']) == (None, '7.5', '2.3')
    assert (s['first_sample'], s['last_sample'], s['samples']) == ('2021-06-01T08:00:00', '2023-01-01T08:00:00', 3)


def test_a_station_s_text_comes_from_its_latest_sample_and_repeated_samples_count_once():
    rows = [sample('01-01-2021 08:00', F='1'), sample('01-01-2021 08:00', F='1'),  # one file published twice
            sample('01-01-2022 08:00', F='2', Longitude='85.6150')]
    s = w.stations(rows, ST, 'Data Acquisition Time', ['F'])[0]
    assert s['samples'] == 2 and s['Longitude'] == '85.6150' and s['F'] == '2'


def test_stations_with_one_name_at_two_places_stay_two():
    rows = [sample('01-01-2021 08:00'), sample('01-01-2021 08:00', Latitude='13.05')]
    assert len(w.stations(rows, ST, 'Data Acquisition Time', [])) == 2


def test_a_station_without_numeric_coordinates_keeps_its_text_key():
    rows = [sample('01-01-2021 08:00', Latitude='23 54.711', Longitude='-'),
            sample('01-02-2021 08:00', Latitude='23 54.711', Longitude='-')]
    assert len(w.stations(rows, ST, 'Data Acquisition Time', [])) == 1


# ── tables ───────────────────────────────────────────────────────────────────

def test_the_table_takes_its_point_from_the_checked_location_and_keeps_numbers_as_numbers(tmp_path):
    recs = [{'Station': 'A', 'Latitude': '14.71722222', 'Longitude': '78.66861111', 'F': '0.2', 'As': 'BDL',
             '__x': 78.66861111, '__y': 14.71722222},
            {'Station': 'B', 'Latitude': '-', 'Longitude': '-', 'F': '', 'As': '3', '__x': None, '__y': None},
            {'Station': 'C', 'Latitude': '87.5', 'Longitude': '22.9', 'F': '1', 'As': '', '__x': 87.5, '__y': 22.9}]
    out = tmp_path / 's.parquet'
    con = pipeline.make_con()
    assert w.write_table(con, recs, ['Station', 'Latitude', 'Longitude', 'F', 'As'], out, point=True) == 3
    cols = {r[0]: r[1] for r in con.execute(f"DESCRIBE SELECT * FROM '{out}'").fetchall()}
    assert cols['F'] == 'DOUBLE' and cols['As'] == 'VARCHAR' and cols['Station'] == 'VARCHAR'
    assert '__x' not in cols
    rows = con.execute(f"SELECT Station, Latitude, ST_X(geometry), ST_Y(geometry) FROM '{out}' ORDER BY 1").fetchall()
    assert rows == [('A', '14.71722222', 78.66861111, 14.71722222), ('B', '-', None, None),
                    ('C', '87.5', 87.5, 22.9)]                     # published latitude kept, point swapped


def test_the_layers_are_built_from_published_csvs(tmp_path):
    """End to end on two tiny files: stations parquet (flat bbox, Hilbert-sorted) and the samples parquet."""
    raw = tmp_path / 'raw'
    head = ('SlNo,Station,Agency,State LGD Code,State,District LGD Code,District,Tehsil,Block,Village,River,Basin,'
            'Tributary,Subtributary,SubSubtributary,Local River,Latitude,Longitude,Data Acquisition Time,')
    st = '{n},Alladupalli,CWC,28,Andhra Pradesh,504,CUDDAPAH,CHAPADU,-,-,Pennar,Pennar,Kunderu,-,-,Kunderu,'
    files = {
        'chemical': (head + 'Fluoride (mg/L),Potential of Hydrogen (pH)\n'
                     + st.format(n=1) + '14.71722222,78.66861111,02-01-2021 08:00,0.17,8.09\n'
                     + st.format(n=2) + '14.71722222,78.66861111,01-02-2022 08:00,"",8.4\n'),
        'biological': (head + 'Biochemical Oxygen Demand (mg/L),Chemical Oxygen Demand (mg/L)\n'
                       + st.format(n=1) + '14.71722222,78.66861111,02-01-2021 08:00,0.59,""\n'),
    }
    parts = {}
    for part, body in files.items():
        d = raw / f'pkg-{part}'
        d.mkdir(parents=True)
        (d / f'{part}.csv').write_text(body)
        parts[part] = {'package': f'pkg-{part}', 'resources': [{'file': f'{part}.csv'}]}
    out = tmp_path / 'out'
    from shapely.geometry import box
    import location_fix
    places = location_fix.Places([('ANDHRA PRADESH', box(77, 13, 84, 16))])
    got = w.build_tables(CWC, {'parts': parts}, raw, out / 'stations.parquet', out / 'samples.parquet', places)
    assert got['stations'] == 1 and got['samples'] == 3
    assert got['location']['counts']['ok'] == 1
    assert got['empty_columns'] == ['Chemical Oxygen Demand (mg/L)']      # published, but never filled
    con = pipeline.make_con()
    s = con.execute(f"""SELECT "Fluoride (mg/L)", "Potential of Hydrogen (pH)", "Biochemical Oxygen Demand (mg/L)",
                               samples, last_sample, location_check, xmin, ymin
                        FROM '{out / 'stations.parquet'}'""").fetchall()
    assert s == [(None, 8.4, None, 2, '2022-02-01T08:00:00', 'ok', 78.66861111, 14.71722222)]
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{out / 'samples.parquet'}'").fetchall()]
    assert cols[:3] == ['dataset', 'source_file', 'SlNo'] and 'sampled_at' in cols
    assert 'Biochemical Oxygen Demand (mg/L)' in cols


# ── register ─────────────────────────────────────────────────────────────────

def summary(lid):
    spec = w.SPECS[lid]
    names = {f: f'{spec.basename}.0123abcd.{e}' for f, e in spec.exts.items()}
    sizes = {f: 100 for f in spec.exts}
    if w.LAYERS[lid].get('samples', True):
        names['samples'], sizes['samples'] = f'{w.samples_basename(lid)}.89abcdef.parquet', 50
    parts = {p: {'package': n, 'licence': {'license_id': w.LAYERS[lid]['licence_id']}, 'resources': [],
                 'fingerprint': f'resources=1 content={p}'} for p, n in w.LAYERS[lid]['packages'].items()}
    import location_fix
    loc = {'counts': {**{v: 0 for v in location_fix.VALUES}, 'ok': 840, 'fixed_typo': 1, 'outside_india': 1},
           'fixed': 1, 'fixed_in_stated_district': 1, 'outside_state_pairs': {}}
    return {'rows': 842, 'counts': {'stations': 842, 'samples': 275176, 'first_year': 2021, 'last_year': 2025,
                                    'states': 29, 'location': loc},
            'names': names, 'sizes': sizes, 'pull': {'parts': parts, 'pulled_at': '2026-12-12T00:00:00+00:00'}}


@pytest.mark.parametrize('lid', list(w.LAYERS))
def test_each_entry_is_honest_about_its_licence_years_and_credit(lid):
    e = w.catalog_entry(lid, summary(lid), {}, 'https://r2')
    assert e['id'] == lid and e['category'] == 'water' and e['provenance'] == 'curated'
    assert e['fetched_at'] == '2026-12-12T00:00:00+00:00' and e['tags']
    assert e['attribution']['primary']['name'].endswith('via NWIC National Water Data Portal')
    assert 'location_check' in w.TILE_FIELDS[lid] and 'fixed_typo 1' in e['notes']
    assert 'keep the published values' in e['notes']
    nc = w.LAYERS[lid]['licence_id'] == 'other-nc'
    assert e['licence'] == ('NWDP Other (Non-Commercial)' if nc else 'CC-BY-4.0')
    assert bool(e.get('non_commercial')) is nc
    for text in (e['notes'], w.SPECS[lid].description):
        assert '—' not in text and 'catalog' not in text.lower()
    if w.LAYERS[lid].get('samples', True):
        assert 'https://r2/' + w.SPECS[lid].r2_prefix + '/' + summary(lid)['names']['samples'] in e['notes']


def test_registering_twice_changes_nothing(tmp_path):
    cat, man, sm = tmp_path / 'catalog.json', tmp_path / 'manifest.json', tmp_path / 'summary.json'
    cat.write_text(json.dumps({'layers': [], 'level_meta': {}, 'level_order': [], 'attribution': {}}))
    man.write_text('[]')
    sm.write_text(json.dumps(summary(CWC)))
    w.register(CWC, cat, man, sm, 'https://r2')
    once = cat.read_text(), man.read_text()
    w.register(CWC, cat, man, sm, 'https://r2')
    assert (cat.read_text(), man.read_text()) == once
    assert [x['id'] for x in json.loads(once[0])['layers']] == [CWC]


@pytest.mark.parametrize('lid', list(w.LAYERS))
def test_populate_scripts_agree_with_the_bake(lid):
    import populate_refresh
    import populate_source_check
    e = w.catalog_entry(lid, summary(lid), {}, 'https://r2')
    assert populate_refresh.infer(e)[0]['class'] == e['refresh']['class']
    assert populate_source_check.merge(e['source_check'], populate_source_check.infer(e, None)) == e['source_check']
