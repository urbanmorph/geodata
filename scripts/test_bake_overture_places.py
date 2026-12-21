"""Tests for scripts/bake_overture_places.py (pure helpers only; no network).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_overture_places.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_overture_places as b  # noqa: E402

R2 = 'https://pub-0429b8e3b5a946e69ea007df844a6f1c.r2.dev'


# ── which upstream files to fetch ─────────────────────────────────────────

def rg(file, xmin, ymin, xmax, ymax):
    return {'file': file, 'xmin': xmin, 'ymin': ymin, 'xmax': xmax, 'ymax': ymax}


def test_overlapping_files_keeps_only_files_with_a_row_group_touching_india():
    groups = [
        rg('s3://x/part-1.parquet', 70, 10, 80, 20),     # inside India
        rg('s3://x/part-1.parquet', -10, 40, 0, 50),     # Europe, same file
        rg('s3://x/part-2.parquet', -120, 30, -100, 45),  # USA only
        rg('s3://x/part-3.parquet', 95, 30, 110, 40),     # straddles the east edge
    ]
    assert b.overlapping_files(groups) == ['s3://x/part-1.parquet', 's3://x/part-3.parquet']


def test_overlapping_files_ignores_row_groups_without_stats():
    assert b.overlapping_files([rg('s3://x/p.parquet', None, None, None, None)]) == []


# ── R2 layout: versioned keys, never the old immutable paths ──────────────

def test_r2_keys_are_versioned_by_release_and_bake_revision():
    # Re-baking a release must not overwrite keys a client may have cached.
    d = f'pois/overture-places/2026-09-23.1-r{b.BAKE_REVISION}'
    assert b.r2_keys('2026-09-23.1') == {
        'parquet': f'{d}/overture_places_india.parquet',
        'pmtiles': f'{d}/overture_places_india.pmtiles',
        'geojson': f'{d}/overture_places_india.geojson',
        'shapefile': f'{d}/overture_places_india.shp.zip',
    }


OLD_LAYER = {
    'id': 'overture_places_india',
    'category': 'infrastructure',
    'licence': 'CDLA-Permissive-2.0',
    'rows': 2744948,
    'provenance': 'curated',
    'notes': 'old notes',
    'parquet': {'url': f'{R2}/pois/overture-places/overture_places_india.parquet',
                'upstream_url': 'https://github.com/ramSeraph/x.parquet', 'bytes': 1},
    'pmtiles': {'url': f'{R2}/pois/overture-places/overture_places_india.pmtiles',
                'upstream_url': 'https://github.com/ramSeraph/x.pmtiles', 'bytes': 2},
    'geojson': None, 'kml': None, 'shapefile': None,
}
SIZES = {'parquet': 10, 'pmtiles': 20, 'geojson': 30, 'shapefile': 40}


def patched():
    return b.patched_layer(OLD_LAYER, '2026-09-23.1', SIZES, 4_000_000,
                           '2026-10-07T12:00:00+00:00', R2)


def test_patched_layer_points_every_format_at_the_new_release():
    new = patched()
    for fmt, size in SIZES.items():
        assert new[fmt]['url'] == f'{R2}/{b.r2_keys("2026-09-23.1")[fmt]}'
        assert new[fmt]['bytes'] == size
        assert 'ramSeraph' not in new[fmt].get('upstream_url', '')
    assert new['kml'] is None  # KML comes from Filter & export, not a whole-India file


def test_patched_layer_updates_rows_date_and_notes_but_keeps_identity():
    new = patched()
    assert new['rows'] == 4_000_000
    assert new['fetched_at'] == '2026-10-07T12:00:00+00:00'
    assert '2026-09-23.1' in new['notes']
    assert '—' not in new['notes']  # no em-dashes in user copy
    assert 'LGD district' in new['notes']
    assert '`name` is a copy of names.primary' in new['notes']  # the added column is disclosed
    for k in ('id', 'category', 'provenance'):
        assert new[k] == OLD_LAYER[k]
    # Foursquare-sourced records are Apache-2.0; the rest CDLA (AllThePlaces CC0).
    assert new['licence'] == 'CDLA-Permissive-2.0 / Apache-2.0'
    assert 'Foursquare' in new['notes'] and 'Apache-2.0' in new['notes']
    assert OLD_LAYER['rows'] == 2744948  # input not mutated


def test_no_step_deletes_published_keys():
    """A published URL never breaks: old releases stay on R2 (only r2_prune.py prunes, tiles only)."""
    src = Path(b.__file__).read_text()
    assert 'delete_object' not in src and 'delete-stale' not in src
    assert not hasattr(b, 'stale_keys')


# ── tiles: popup fields only (many attributes make tippecanoe drop points) ─

def test_tile_fields_are_the_popup_fields_then_the_filter_panel_columns():
    assert b.TILE_FIELDS == ('id', 'name', 'basic_category', 'confidence', 'operating_status', 'version')


def test_tiles_carry_every_column_the_filter_panel_filters_on():
    # the panel's stats for this layer (low-cardinality columns the map must draw)
    from build_filter_stats import tile_filter_columns
    stats = {'row_count': 4_758_311, 'columns': [
        {'name': 'id', 'type': 'string', 'distinct': 4_758_311, 'nulls': 0},
        {'name': 'operating_status', 'type': 'string', 'distinct': 2, 'nulls': 0},
        {'name': 'basic_category', 'type': 'string', 'distinct': 263, 'nulls': 0},
        {'name': 'version', 'type': 'int', 'distinct': 16, 'nulls': 0}]}
    assert set(tile_filter_columns(stats)) <= set(b.TILE_FIELDS)


def test_tile_args_keep_only_tile_fields_and_read_geojsonseq():
    import bake_formats
    args = bake_formats.pmtiles_args(Path('/w/t.geojsons'), Path('/w/o.pmtiles'), b.LAYER_ID, b.TILE_FIELDS, parallel=True)
    assert [args[i + 1] for i, a in enumerate(args) if a == '-y'] == list(b.TILE_FIELDS)
    assert '-P' in args and args[args.index('-l') + 1] == 'overture_places_india'


def test_tile_properties_use_the_flat_columns():
    for f in b.TILE_FIELDS:
        assert f'{f} := {f}' in b.TILE_PROPS_SQL
    assert b.SHP_FIELDS['name'] == 'name'


# ── shapefile: flat, <=10-char names, documented in columns.txt ───────────

def test_shapefile_names_fit_dbf_limit_and_are_unique():
    names = list(b.SHP_FIELDS)
    assert all(len(n) <= 10 for n in names)
    assert len(set(names)) == len(names)


def test_shapefile_key_lists_every_short_name():
    key = b.shapefile_key()
    for short in b.SHP_FIELDS:
        assert any(line.startswith(short) for line in key)


# ── clip: inside India only ───────────────────────────────────────────────

def test_place_states_sql_joins_districts_once_and_keeps_one_state_per_place():
    sql = b.place_states_sql(['/s/a.parquet', '/s/b.parquet'], '/w/lgd_districts.parquet')
    assert "'/s/a.parquet'" in sql and "'/s/b.parquet'" in sql
    assert "bbox.xmin" in sql  # cheap prefilter before the join
    # 785 indexed district polygons, not one huge India polygon (that OOMed).
    assert "ST_Intersects" in sql and "'/w/lgd_districts.parquet'" in sql
    # A point on a shared district border matches twice: one row per id.
    assert "GROUP BY p.id" in sql and "any_value(d.stname)" in sql
    # Only id + geometry go through the join, never the nested columns.
    assert "p.*" not in sql
    # LGD geometry has no CRS label, Overture is OGC:CRS84 (both lon/lat):
    # relabel, never transform (a transform would swap axes).
    assert "ST_SetCRS(geometry, 'OGC:CRS84')" in sql
    assert 'ST_Transform' not in sql


def test_clip_sql_adds_a_flat_name_after_id():
    # Additive copy of names.primary (owner decision 2026-10-07): name search in
    # the filter panel and cheap select/where in the API; nothing else changes.
    sql = b.clip_sql(['/s/a.parquet'], '/w/place_states.parquet')
    assert 'SELECT p.id, p.names."primary" AS name, p.* EXCLUDE (id,' in sql


def test_clip_sql_semi_joins_the_place_states():
    sql = b.clip_sql(['/s/a.parquet'], '/w/place_states.parquet')
    assert 'SEMI JOIN' in sql and "'/w/place_states.parquet'" in sql
    assert 'ST_Intersects' not in sql  # the spatial join ran once, in place_states_sql


@pytest.mark.parametrize('release', ['2026-09-23.1', '2027-01-21.0'])
def test_upstream_url_names_the_release(release):
    assert release in b.upstream_url(release)


# ── manifest + label: a later build_catalog must not revert to deleted keys ─

OLD_MANIFEST = {
    'id': 'overture_places_india', 'name': 'Places — Overture Maps (Dec 2023)',
    'level': 'overture_places_india', 'category': 'infrastructure', 'source': 'Overture',
    'description': 'old', 'unit': 'places', 'features': 2744948, 'license': 'CDLA-Permissive-2.0',
    'r2_prefix': 'pois/overture-places', 'parquet_file': 'overture_places_india.parquet',
    'parquet_bytes': 1, 'pmtiles_file': 'overture_places_india.pmtiles', 'pmtiles_bytes': 2,
    'source_url': 'https://overturemaps.org/overture-december-2023-release-notes/',
    'source_org': 'Overture Maps Foundation', 'notes': 'old',
}


def test_display_name_uses_release_month_without_em_dash():
    assert b.display_name('2026-09-23.1') == 'Places (Overture Maps, Sep 2026)'


def test_patched_manifest_entry_matches_the_new_r2_layout():
    new = b.patched_manifest_entry(OLD_MANIFEST, '2026-09-23.1', SIZES, 4_000_000)
    assert new['r2_prefix'] == f'pois/overture-places/2026-09-23.1-r{b.BAKE_REVISION}'
    assert f"{new['r2_prefix']}/{new['parquet_file']}" == b.r2_keys('2026-09-23.1')['parquet']
    assert f"{new['r2_prefix']}/{new['pmtiles_file']}" == b.r2_keys('2026-09-23.1')['pmtiles']
    assert (new['parquet_bytes'], new['pmtiles_bytes'], new['features']) == (10, 20, 4_000_000)
    assert new['name'] == 'Places (Overture Maps, Sep 2026)'
    assert '2026-09-23.1' in new['description'] and '2026-09-23.1' in new['notes']
    assert 'december-2023' not in new['source_url']
    assert new['license'] == 'CDLA-Permissive-2.0 / Apache-2.0'
    assert OLD_MANIFEST['features'] == 2744948  # input not mutated


def test_level_meta_label_and_description_follow_the_release():
    meta = b.patched_level_meta({'label': 'old', 'unit': 'places', 'description': 'old'}, '2026-09-23.1')
    assert meta == {'label': 'Places (Overture Maps, Sep 2026)', 'unit': 'places',
                    'description': b.description_for('2026-09-23.1')}


# ── shapefile split per state: a DBF over 2 GB breaks most GIS tools ──────

def test_state_slug_is_filename_safe():
    assert b.state_slug('ANDAMAN & NICOBAR') == 'andaman_nicobar'
    assert b.state_slug('JAMMU & KASHMIR') == 'jammu_kashmir'
    assert b.state_slug('Dadra and Nagar Haveli and Daman and Diu') == 'dadra_and_nagar_haveli_and_daman_and_diu'


def test_check_dbf_sizes_rejects_any_part_over_2gb():
    b.check_dbf_sizes({'goa': 10_000_000, 'maharashtra': 1_900_000_000})
    with pytest.raises(ValueError, match='maharashtra'):
        b.check_dbf_sizes({'goa': 10, 'maharashtra': 2_200_000_000})


def test_shapefile_key_says_files_are_per_state():
    assert any('one shapefile per state' in line.lower() for line in b.shapefile_key())


def test_shapefile_rows_sql_reuses_the_place_states():
    sql = b.shapefile_rows_sql('/w/p.parquet', '/w/place_states.parquet')
    assert 'stname' in sql and "'/w/place_states.parquet'" in sql
    assert 'ST_Intersects' not in sql
    for short in b.SHP_FIELDS:
        assert f'AS "{short}"' in sql


# ── personal data: stripped from every format (owner decision 2026-10-07) ──

def test_clip_sql_drops_personal_contact_columns():
    sql = b.clip_sql(['/s/a.parquet'], '/w/place_states.parquet')
    assert b.PERSONAL_COLUMNS == ('emails', 'phones', 'socials')
    for col in b.PERSONAL_COLUMNS:
        assert col in sql.split('EXCLUDE', 1)[1].split(')', 1)[0]


def test_shapefile_carries_no_personal_fields():
    assert 'phone' not in b.SHP_FIELDS
    assert not any(c in expr for expr in b.SHP_FIELDS.values() for c in b.PERSONAL_COLUMNS)


def test_check_no_personal_columns_fails_loudly():
    b.check_no_personal_columns(['id', 'name', 'websites'])
    with pytest.raises(ValueError, match='phones'):
        b.check_no_personal_columns(['id', 'phones'])


def test_notes_disclose_the_removal():
    assert 'emails, phone numbers and social media links are removed' in b.notes_for('2026-09-23.1')


def test_description_matches_the_published_columns():
    d = b.description_for('2026-09-23.1')
    assert 'phone' not in d.lower() and 'email' not in d.lower()  # stripped columns
    assert 'basic_category' in d


def test_fetched_at_changes_with_the_release_only():
    # Re-running upload for the release already in the catalog must not
    # restamp the card's "Updated" date.
    same = patched()
    assert b.fetched_at_for(same, '2026-09-23.1', 'NOW') == '2026-10-07T12:00:00+00:00'
    assert b.fetched_at_for(OLD_LAYER, '2026-09-23.1', 'NOW') == 'NOW'


def test_upload_never_overwrites_a_published_release_key(tmp_path, monkeypatch):
    # <release>-r<N>/ keys are not content-addressed: a re-run after a code
    # change must refuse rather than put new bytes under a live URL. Each file goes up resumable and retried
    # (r2_upload_retrying): a dropped connection on part 9 of the 650 MB parquet failed the 21 Dec 2026 upload.
    import pipeline
    for fmt, ext in b.FORMATS.items():
        (tmp_path / f'{b.LAYER_ID}.{ext}').write_bytes(fmt.encode())
    (tmp_path / 'summary.json').write_text('{"sizes": {}, "rows": 1}')
    calls = []
    monkeypatch.setattr(pipeline, 'r2_client', lambda: 'S3')
    monkeypatch.setattr(pipeline, 'r2_upload_retrying', lambda s3, local, key, **kw: calls.append((key, kw)))
    monkeypatch.setattr(b, 'CATALOG', tmp_path / 'missing.json')
    with pytest.raises(FileNotFoundError):  # stops at the catalog patch; the uploads are what is checked
        b.upload('2026-11-18.0', tmp_path)
    assert len(calls) == len(b.FORMATS) and all(kw == {'new_only': True} for _, kw in calls)


# ── download: parallel ranges, each cached, resumable ─────────────────────

class _Ranges(__import__('http.server').server.BaseHTTPRequestHandler):
    body = bytes(range(256)) * 400  # 102,400 bytes
    got: list = []

    def do_HEAD(self):  # noqa: N802
        self.send_response(200)
        self.send_header('Content-Length', str(len(self.body)))
        self.end_headers()

    def do_GET(self):  # noqa: N802
        a, b = (int(x) for x in self.headers['Range'].split('=')[1].split('-'))
        type(self).got.append(a)
        chunk = self.body[a:b + 1]
        self.send_response(206)
        self.send_header('Content-Range', f'bytes {a}-{b}/{len(self.body)}')
        self.send_header('Content-Length', str(len(chunk)))
        self.end_headers()
        self.wfile.write(chunk)

    def log_message(self, *a):
        pass


@pytest.fixture
def ranges_url():
    import http.server
    import threading
    _Ranges.got = []
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Ranges)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_port}/part-0.parquet'
    srv.shutdown()


def test_a_stopped_download_keeps_its_finished_ranges_and_resumes(tmp_path, ranges_url):
    """At ~0.7 MB/s from S3 a release file takes a long time: a stop (time limit,
    kill) keeps every finished range on disk and the next run fetches only the rest."""
    import pipeline
    dest = tmp_path / 'part-0.parquet'
    clock = iter([0.0] + [0.0] * 3 + [999.0] * 100)
    with pytest.raises(pipeline.OutOfTime):
        b.download_ranged(ranges_url, dest, parts=1, chunk=10_000,
                          deadline=pipeline.Deadline(1, clock=lambda: next(clock)))
    assert not dest.exists()
    first = list(_Ranges.got)
    assert 0 < len(first) < 11
    _Ranges.got = []
    b.download_ranged(ranges_url, dest, parts=4, chunk=10_000)
    assert dest.read_bytes() == _Ranges.body
    assert sorted(first + _Ranges.got) == list(range(0, 102_400, 10_000))  # no range fetched twice
    assert not list(tmp_path.glob('*.chunks'))


def test_a_finished_file_is_not_fetched_again(tmp_path, ranges_url):
    dest = tmp_path / 'part-0.parquet'
    dest.write_bytes(b'done')
    b.download_ranged(ranges_url, dest)
    assert _Ranges.got == []


# ── the bake publishes the point-read layout itself (audit 2026-12-12 B1) ──

def _overture_release(src: Path, n: int = 40) -> None:
    """A tiny Overture-shaped places file: nested names/addresses/bbox, the contact
    columns the clip drops, points inside one district polygon."""
    from pipeline import make_con
    src.mkdir(parents=True, exist_ok=True)
    make_con().execute(f"""COPY (
        SELECT 'p' || i AS id, {{'primary': 'Place ' || i}} AS names,
               ['shop', 'cafe'][1 + i % 2] AS basic_category, 0.5 + (i % 5) / 10 AS confidence,
               'open' AS operating_status, 1 AS version,
               [{{'freeform': i || ' MG Road', 'locality': 'Bengaluru', 'postcode': '560001', 'region': 'KA',
                  'country': 'IN'}}] AS addresses,
               ['x@example.com'] AS emails, ['+91'] AS phones, ['s'] AS socials,
               {{'xmin': 77.5 + i * 0.001, 'xmax': 77.5 + i * 0.001, 'ymin': 12.9, 'ymax': 12.9}} AS bbox,
               ST_Point(77.5 + i * 0.001, 12.9) AS geometry
        FROM range({n}) t(i)) TO '{src / 'part-0.parquet'}' (FORMAT PARQUET)""")


def test_bake_writes_the_point_read_layout_rebake_point_reads_plans(tmp_path, monkeypatch):
    # rebake_point_reads gave the live parquet the layout that stopped /nearby running out of
    # memory; the monthly refresh must publish it too, not DuckDB's default row groups.
    import rebake_point_reads as rpr
    from pipeline import make_con
    from test_rebake_point_reads import assert_point_read_layout
    small = rpr.Layout(**{**rpr.asdict(rpr.PLAN[b.LAYER_ID]), 'rows_per_group': 8, 'page_bytes': 64})
    monkeypatch.setitem(rpr.PLAN, b.LAYER_ID, small)
    _overture_release(tmp_path / 'src')

    def districts(catalog, lid, fmt, dest):
        make_con().execute("COPY (SELECT 'KARNATAKA' AS stname, "
                           "ST_GeomFromText('POLYGON((77 12, 78 12, 78 13.5, 77 13.5, 77 12))') AS geometry) "
                           f"TO '{dest}' (FORMAT PARQUET)")
        return dest
    monkeypatch.setattr(b.bake_formats, 'fetch_layer_file', districts)
    out = tmp_path / 'out'
    out.mkdir()
    for fmt in ('pmtiles', 'geojson', 'shapefile'):  # the other formats are not what is checked here
        (out / f'{b.LAYER_ID}.{b.FORMATS[fmt]}').write_bytes(b'x')
    summary = b.bake('2026-12-17.0', tmp_path / 'src', out)
    parquet = out / f'{b.LAYER_ID}.parquet'
    assert summary['rows'] == 40
    assert_point_read_layout(parquet, small)
    cols = [r[0] for r in make_con().execute(f"DESCRIBE SELECT * FROM read_parquet('{parquet}')").fetchall()]
    assert {'xmin', 'ymin', 'xmax', 'ymax'} <= set(cols) and not set(b.PERSONAL_COLUMNS) & set(cols)
    left = sorted(p.name for p in out.glob('*.parquet'))
    assert left == ['lgd_districts.parquet', 'overture_places_india.parquet', 'place_states.parquet']  # no intermediates
