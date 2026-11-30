import pytest

import refresh_geoboundaries as rg

SNAP = '1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc'
META = {'boundaryID': 'IND-ADM1-93758946', 'buildDate': 'Nov 06, 2026', 'admUnitCount': '36',
        'boundaryLicense': 'Creative Commons Attribution 2.5 India (CC BY 2.5 IN)',
        'gjDownloadURL': f'https://www.geoboundaries.org/data/snapshots/{SNAP}/gbOpen/IND/ADM1/geoBoundaries-IND-ADM1.geojson'}
R2 = 'https://data.bharatlas.com'


def layer():
    return {'id': 'gb_adm1', 'rows': 36, 'licence': 'CC-BY-2.5-IN', 'fetched_at': '2026-05-19T07:51:25+00:00',
            'geojson': {'url': f'{R2}/geoboundaries/IND_ADM1.geojson', 'upstream_url': 'https://github.com/x', 'bytes': 1},
            'parquet': {'url': f'{R2}/geoboundaries/IND_ADM1.3f41867b.parquet', 'bytes': 2},
            'pmtiles': {'url': f'{R2}/geoboundaries/IND_ADM1.466461ac.pmtiles', 'bytes': 3},
            'kml': {'url': f'{R2}/geoboundaries/IND_ADM1.058f2f5c.kml', 'bytes': 4},
            'shapefile': {'url': f'{R2}/geoboundaries/IND_ADM1.56108ebc.shp.zip', 'bytes': 5},
            'source_check': {'method': 'http', 'url': rg.API.format(adm='ADM1'), 'fingerprint': 'old'}}


def test_each_file_goes_to_a_new_content_versioned_key_beside_the_old_ones():
    assert rg.r2_key('ADM1', 'geojson', 'abcdef0123456789') == 'geoboundaries/IND_ADM1.abcdef01.geojson'
    assert rg.r2_key('ADM3', 'shapefile', 'abcdef0123456789') == 'geoboundaries/IND_ADM3.abcdef01.shp.zip'


def test_the_api_record_must_be_india_at_that_level_under_the_licence_bharatlas_labels():
    rg.check_meta('ADM1', META)
    with pytest.raises(ValueError, match='licence'):
        rg.check_meta('ADM1', {**META, 'boundaryLicense': 'Open Data Commons Open Database License 1.0'})
    rg.check_meta('ADM2', {**META, 'boundaryID': 'IND-ADM2-1', 'boundaryLicense': 'Open Data Commons Open Database License 1.0'})
    with pytest.raises(ValueError, match='ADM2'):
        rg.check_meta('ADM2', META)


def test_the_parquet_keeps_every_feature_and_stays_within_two_percent_of_the_last_version():
    # admUnitCount is not the feature count (ADM3: 6,836 units, 6,820 features), so the GeoJSON decides
    rg.check_rows(layer(), 36, 36)
    with pytest.raises(ValueError, match='features'):
        rg.check_rows(layer(), 36, 35)
    big = {**layer(), 'rows': 6824}
    rg.check_rows(big, 6820, 6820)
    with pytest.raises(ValueError, match='2%'):
        rg.check_rows(big, 6000, 6000)


def test_the_patched_layer_names_the_new_files_the_snapshot_and_a_new_date():
    files = {'geojson': ('geoboundaries/IND_ADM1.aaaaaaaa.geojson', 10),
             'parquet': ('geoboundaries/IND_ADM1.bbbbbbbb.parquet', 20),
             'kml': ('geoboundaries/IND_ADM1.cccccccc.kml', 30),
             'shapefile': ('geoboundaries/IND_ADM1.dddddddd.shp.zip', 40)}
    check = {'fingerprint': 'new', 'checked_at': '2026-11-30T00:00:00Z', 'changed_at': '2026-11-06T00:00:00Z'}
    new = rg.patched_layer(layer(), META, files, 36, check, '2026-11-30T10:00:00+00:00', R2)
    assert new['geojson'] == {'url': f'{R2}/geoboundaries/IND_ADM1.aaaaaaaa.geojson',
                              'upstream_url': META['gjDownloadURL'], 'bytes': 10}
    assert new['parquet'] == {'url': f'{R2}/geoboundaries/IND_ADM1.bbbbbbbb.parquet', 'bytes': 20}
    assert new['shapefile']['url'].endswith('IND_ADM1.dddddddd.shp.zip')
    assert new['pmtiles'] == layer()['pmtiles']       # tiles are rebaked from the new parquet by rebake_tiles.py
    assert new['fetched_at'] == '2026-11-30T10:00:00+00:00'
    assert new['source_check'] == {**layer()['source_check'], **check}


def test_the_source_check_is_the_api_records_boundary_and_build():
    check = rg.source_check('ADM1', META, '2026-11-30T17:00:00Z')
    assert check == {'method': 'geoboundaries', 'url': rg.API.format(adm='ADM1'),
                     'fingerprint': 'boundaryID=IND-ADM1-93758946 buildDate=Nov 06, 2026',
                     'checked_at': '2026-11-30T17:00:00Z', 'changed_at': '2026-11-06T00:00:00Z'}


def test_a_rerun_on_the_same_files_keeps_the_date():
    files = {f: (k, b) for f, k, b in (('geojson', 'geoboundaries/IND_ADM1.aaaaaaaa.geojson', 10),
                                       ('parquet', 'geoboundaries/IND_ADM1.3f41867b.parquet', 2),
                                       ('kml', 'geoboundaries/IND_ADM1.058f2f5c.kml', 4),
                                       ('shapefile', 'geoboundaries/IND_ADM1.56108ebc.shp.zip', 5))}
    new = rg.patched_layer(layer(), META, files, 36, {}, '2026-12-01T00:00:00+00:00', R2)
    assert new['fetched_at'] == layer()['fetched_at']
