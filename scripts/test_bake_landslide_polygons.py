"""Landslide polygons from ramSeraph's landslides release: NDEM's satellite-mapped landslides (NRSC terms,
non-commercial, requested) and GSI's NGDR landslide polygons (compiler's CC0). The release's sha256 checked,
every column kept as published, the date fields described as far as the data shows, and the catalog entries.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_landslide_polygons.py -q
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_landslide_polygons as b  # noqa: E402
import pipeline  # noqa: E402

BODY = b'parquet bytes'
SHA = hashlib.sha256(BODY).hexdigest()


def release(sha=SHA):
    return {'tag_name': 'landslides', 'assets': [
        {'name': f'{cfg["file"]}.parquet', 'size': len(BODY), 'updated_at': '2026-03-09T01:52:29Z',
         'digest': f'sha256:{sha}', 'browser_download_url': f'{b.BASE}/{cfg["file"]}.parquet'}
        for cfg in b.LAYERS.values()]}


def fake_download(got):
    def download(url, dest):
        got.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(BODY)
    return download


# ── pull: the release asset, its sha256 checked, fetched once ────────────────

def test_the_pull_fetches_each_asset_once_and_checks_its_sha256(tmp_path):
    got = []
    first = b.pull(['ndem_landslides'], tmp_path, lambda url: release(), fake_download(got),
                   now='2026-12-14T10:00:00+00:00')['ndem_landslides']
    assert got == [f'{b.BASE}/NDEM_Landslides.parquet']
    assert first['sha256'] == SHA and first['size'] == len(BODY) and first['updated_at'] == '2026-03-09T01:52:29Z'
    assert first['url'] == f'{b.BASE}/NDEM_Landslides.parquet' and first['pulled_at'] == '2026-12-14T10:00:00+00:00'
    again = b.pull(['ndem_landslides'], tmp_path, lambda url: release(), fake_download(got),
                   now='2026-12-15T10:00:00+00:00')['ndem_landslides']
    assert len(got) == 1 and again == first          # nothing fetched, nothing re-dated


def test_a_file_that_is_not_the_released_one_is_deleted_and_refused(tmp_path):
    with pytest.raises(ValueError, match='sha256'):
        b.pull(['gsi_landslide_polygons'], tmp_path, lambda url: release('0' * 64), fake_download([]))
    assert not list((tmp_path / 'gsi_landslide_polygons').glob('*.parquet'))


def test_a_release_without_the_asset_stops_the_pull(tmp_path):
    with pytest.raises(ValueError, match='NDEM_Landslides.parquet'):
        b.pull(['ndem_landslides'], tmp_path, lambda url: {'tag_name': 'landslides', 'assets': []},
               fake_download([]))


# ── bake: flat bbox, every column as published, the date counts ─────────────

def source(path: Path) -> Path:
    """A ramSeraph-shaped NDEM parquet: geometry, a bbox struct and batches with different date columns."""
    con = pipeline.make_con()
    rows = [  # (year, slideno, event_date, state, wkt)
        ("'2017'", "'TR/GO/79M10/2017/1'", 'NULL', "'Tripura'", 'POLYGON((91 23, 91.01 23, 91.01 23.01, 91 23))'),
        ("'2014'", "'UK/CH/53N07/2014/2'", 'NULL', "'Uttarakhand'", 'POLYGON((79 30, 79.01 30, 79.01 30.01, 79 30))'),
        ('NULL', 'NULL', "DATE '2021-10-16'", 'NULL', 'POLYGON((79.5 30, 79.51 30, 79.51 30.01, 79.5 30))'),
        ('NULL', 'NULL', 'NULL', 'NULL', 'POINT(76 10)'),
    ]
    sel = ' UNION ALL '.join(
        f"SELECT {i} AS id, {y} AS year, {s} AS slideno, {e} AS event_date, {st} AS state, "
        f"ST_GeomFromText('{w}') AS geometry" for i, (y, s, e, st, w) in enumerate(rows))
    con.execute(f"""COPY (SELECT *, {{'xmin': ST_XMin(geometry), 'ymin': ST_YMin(geometry),
                     'xmax': ST_XMax(geometry), 'ymax': ST_YMax(geometry)}} AS bbox FROM ({sel}))
                     TO '{path}' (FORMAT PARQUET)""")
    return path


def test_the_parquet_keeps_every_row_and_column_with_a_flat_bbox(tmp_path):
    out = tmp_path / 'out.parquet'
    rows, cols = b.flat_parquet(source(tmp_path / 'src.parquet'), out)
    assert rows == 4
    assert cols == ['id', 'year', 'slideno', 'event_date', 'state', 'xmin', 'ymin', 'xmax', 'ymax']
    con = pipeline.make_con()
    x, y = con.execute(f"SELECT ST_X(ST_PointN(ST_ExteriorRing(geometry), 1)), ST_Y(ST_PointN(ST_ExteriorRing("
                       f"geometry), 1)) FROM '{out}' WHERE state = 'Uttarakhand'").fetchone()
    assert (x, y) == (79, 30)                         # lon, lat


def test_counts_describe_the_geometry_and_the_date_fields_as_published(tmp_path):
    out = tmp_path / 'out.parquet'
    b.flat_parquet(source(tmp_path / 'src.parquet'), out)
    c = b.layer_counts(pipeline.make_con(), out, 'ndem_landslides', date_columns=('year', 'event_date'))
    assert c['rows'] == 4 and c['geometry'] == {'POLYGON': 3, 'POINT': 1}
    assert c['dates'] == {'year': {'2014': 1, '2017': 1}, 'event_date': {'2021-10-16': 1}}
    assert c['undated'] == 1 and c['state'] == {'Tripura': 1, 'Uttarakhand': 1, None: 2}
    assert c['year_in_slideno'] == {'slideno': 2, 'same_year': 2}
    assert c['long_text'] == []                       # no text column a .dbf field would cut


def test_text_longer_than_a_dbf_field_holds_is_named(tmp_path):
    src = tmp_path / 'long.parquet'
    pipeline.make_con().execute(f"""COPY (SELECT repeat('x', 300) AS wkt, 'short' AS state, 'Mapped as polygon' AS data_type,
        ST_GeomFromText('POINT(77 12)') AS geometry) TO '{src}' (FORMAT PARQUET)""")
    c = b.layer_counts(pipeline.make_con(), src, 'gsi_landslide_polygons', date_columns=())
    assert c['long_text'] == ['wkt']


# ── register ─────────────────────────────────────────────────────────────────

def summary(lid):
    cfg = b.LAYERS[lid]
    names = {f: f'{cfg["file"]}.0123abcd.{e}' for f, e in pipeline.ALL_FORMATS.items()}
    counts = {'rows': 66846, 'geometry': {'MULTIPOLYGON': 66093, 'POINT': 753},
              'dates': {'year': {'2017': 23895, '2014': 17995, '2019': 756, '2012': 473, '2020': 9},
                        'event_date': {'2022-05-13': 5178, '2021-07-21': 4976, '2021-10-16': 356},
                        'occurrence': {'14092012': 473}, 'date_failu': {'06 Aug 2020': 9}},
              'undated': 13208, 'state': {'Uttarakhand': 2054}, 'year_in_slideno': {'slideno': 41890, 'same_year': 41890},
              'long_text': ['descriptio']}
    if lid == 'gsi_landslide_polygons':
        counts = {'rows': 61049, 'geometry': {'MULTIPOLYGON': 61049}, 'dates': {}, 'undated': 61049,
                  'state': {'Uttarakhand': 14624},
                  'data_type': {'Mapped as polygon': 52752, 'Mapped as point buffered to polygon': 8297},
                  'long_text': ['wkt']}
    return {'rows': counts['rows'], 'counts': counts, 'narrowed': True,
            'sizes': {f: 100 for f in names}, 'names': names,
            'pull': {'url': f'{b.BASE}/{cfg["file"]}.parquet', 'size': 1, 'sha256': SHA,
                     'updated_at': '2026-03-09T01:52:29Z', 'path': 'x', 'pulled_at': '2026-12-14T10:00:00+00:00'}}


def test_ndem_is_non_commercial_credits_nrsc_and_names_its_requester():
    import licence_watch
    e = licence_watch.labelled(b.catalog_entry('ndem_landslides', summary('ndem_landslides'), {}, 'https://r2'))
    assert e['licence'] == 'NRSC terms' and e['non_commercial'] is True
    assert e['attribution']['primary'] == {'name': 'NRSC, ISRO/DOS', 'url': 'https://www.nrsc.gov.in/'}
    assert e['requested_by'] == {'name': 'Dhruv Pandey'}
    assert e['category'] == 'environment' and e['provenance'] == 'curated' and e['rows'] == 66846
    assert e['fetched_at'] == '2026-12-14T10:00:00+00:00'
    assert e['parquet'] == {'url': 'https://r2/environment/ndem-landslides/NDEM_Landslides.0123abcd.parquet',
                            'upstream_url': f'{b.BASE}/NDEM_Landslides.parquet', 'bytes': 100}
    assert e['source_check']['method'] == 'github_release'
    assert e['source_check']['fingerprint'] == 'updated_at=2026-03-09T01:52:29Z size=1'


def test_ndem_notes_say_what_the_dates_are_and_never_call_them_event_dates():
    n = b.notes('ndem_landslides', summary('ndem_landslides'))
    for fact in ('2017 (23,895)', '2014 (17,995)', '2021-10-16 (356)', '13,208', '753', 'slideno'):
        assert fact in n, fact
    assert 'not as the date a landslide happened' in n
    assert 'non-commercial' in n and 'Source: NRSC, ISRO/DOS' in n and 'www.nrsc.gov.in' in n
    assert 'one of polygons and one of points' in n and 'descriptio is cut to 254 characters' in n


def test_gsi_is_the_compilers_cc0_has_no_dates_and_shares_the_request():
    import licence_watch
    e = licence_watch.labelled(b.catalog_entry('gsi_landslide_polygons', summary('gsi_landslide_polygons'), {},
                                               'https://r2'))
    assert e['licence'] == 'CC0-1.0' and not e.get('non_commercial')
    # built for the same request as the NDEM polygons (owner, 2026-12-14)
    assert e['requested_by'] == {'name': 'Dhruv Pandey'}
    assert e['attribution']['primary']['name'] == 'Geological Survey of India (NGDR / Bhukosh)'
    n = e['notes']
    assert 'CC0 1.0 from the compiler' in n and 'no date' in n and '8,297' in n
    assert 'wkt is cut to 254 characters' in n and 'one of points' not in n


@pytest.mark.parametrize('lid', list(b.LAYERS))
def test_notes_name_the_other_landslide_layers_as_the_site_does(lid):
    catalog = json.loads((HERE.parent / 'catalog.json').read_text())
    n = b.notes(lid, summary(lid))
    for other in ('gsi_landslide_inventory', 'ndem_landslide_hazard', 'landslide_districts'):
        assert catalog['level_meta'][other]['label'] in n, other
    for text in (n, b.LAYERS[lid]['description'], b.LAYERS[lid]['label']):
        assert '—' not in text and 'catalog' not in text.lower()
    assert b.rebake_tiles.NOTE in n                   # the tiles carry the popup fields only


@pytest.mark.parametrize('lid', list(b.LAYERS))
def test_tags_come_from_search_tags_json(lid):
    tags = json.loads((HERE / 'search_tags.json').read_text())[lid]
    assert {'landslide', 'landslides', 'slope failure', 'भूस्खलन'} <= set(tags)
    assert b.catalog_entry(lid, summary(lid), {}, 'https://r2')['tags'] == tags


def test_a_format_over_its_size_limit_gets_no_block():
    s = summary('gsi_landslide_polygons')
    del s['names']['kml'], s['sizes']['kml']
    e = b.catalog_entry('gsi_landslide_polygons', s, {}, 'https://r2')
    assert e['kml'] is None and e['geojson']['bytes'] == 100


def test_registering_twice_changes_nothing_and_keeps_the_reviewed_labels(tmp_path):
    import licence_watch
    cat, man = tmp_path / 'catalog.json', tmp_path / 'manifest.json'
    cat.write_text(json.dumps({'layers': [], 'level_meta': {}, 'level_order': [], 'attribution': {}}))
    man.write_text('[]')
    for lid in b.LAYERS:
        (tmp_path / f'{lid}.json').write_text(json.dumps(summary(lid)))
    for _ in range(2):
        for lid in b.LAYERS:
            b.register(lid, cat, man, tmp_path / f'{lid}.json', 'https://r2')
        if _ == 0:
            once = cat.read_text(), man.read_text()
    assert (cat.read_text(), man.read_text()) == once
    c = json.loads(once[0])
    assert [x['id'] for x in c['layers']] == list(b.LAYERS) and c['level_order'] == list(b.LAYERS)
    for layer in c['layers']:
        assert licence_watch.labelled(layer) == layer
    assert [r['id'] for r in json.loads(once[1])] == list(b.LAYERS)


@pytest.mark.parametrize('lid', list(b.LAYERS))
def test_populate_scripts_agree_with_the_bake(lid):
    import populate_refresh
    import populate_source_check
    e = b.catalog_entry(lid, summary(lid), {}, 'https://r2')
    assert populate_refresh.infer(e)[0]['class'] == e['refresh']['class']
    assert populate_source_check.merge(e['source_check'], populate_source_check.infer(e, None)) == e['source_check']
