"""Shared pipeline helpers (scripts/pipeline.py).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_pipeline.py -q
"""
from __future__ import annotations

import contextlib
import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402


def test_importing_the_library_creates_no_directories():
    # ingest_ramseraph made /tmp/ramseraph at import, so every script that
    # borrowed a helper from it made that directory too.
    code = ('import pathlib, sys; sys.path.insert(0, sys.argv[1])\n'
            'def boom(*a, **k): raise SystemExit("mkdir at import")\n'
            'pathlib.Path.mkdir = boom\n'
            'import pipeline, ingest_ramseraph, bake_formats, bake_extracts\n')
    r = subprocess.run([sys.executable, '-c', code, str(HERE)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_old_import_names_still_work():
    # Other scripts import these from bake_formats, bake_extracts and
    # bake_mgnrega_districts. (ingest_ramseraph re-exports nothing since the
    # 12 Dec 2026 audit: import pipeline's names from pipeline.)
    import bake_extracts
    import bake_formats
    import bake_mgnrega_districts
    assert bake_formats.atomic_output is pipeline.atomic_output
    assert bake_extracts.make_con is pipeline.make_con
    assert bake_mgnrega_districts.with_retries is pipeline.with_retries
    assert bake_mgnrega_districts.log is pipeline.log


# ── downloads (review item 3) ────────────────────────────────────────────────

@contextlib.contextmanager
def _server(responses: list):
    """Serve `responses` in order: (status, body) per request; records each request's UA."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append(self.headers.get('User-Agent'))
            status, body = responses.pop(0) if responses else (500, b'')
            self.send_response(status)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{srv.server_address[1]}/f', seen
    finally:
        srv.shutdown()


def test_download_writes_atomically_and_skips_on_rerun(tmp_path):
    dest = tmp_path / 'x.parquet'
    with _server([(200, b'PAR1data')]) as (url, seen):
        assert pipeline.download(url, dest) == 8
        assert pipeline.download(url, dest) == 8  # cached: no second request
    assert dest.read_bytes() == b'PAR1data' and len(seen) == 1
    assert 'Python-urllib' not in seen[0]  # r2.dev refuses urllib's default UA
    assert list(tmp_path.iterdir()) == [dest]  # no .part left behind


def test_download_sends_the_callers_headers_over_its_own(tmp_path):
    # bake_designations asks for a browser User-Agent; download() refused the argument.
    dest = tmp_path / 'x.pdf'
    with _server([(200, b'%PDF')]) as (url, seen):
        assert pipeline.download(url, dest, headers={'User-Agent': 'Mozilla/5.0'}) == 4
    assert seen == ['Mozilla/5.0']


def test_download_retries_then_succeeds(tmp_path):
    dest = tmp_path / 'x.bin'
    with _server([(503, b'busy'), (200, b'ok')]) as (url, seen):
        pipeline.download(url, dest, wait=lambda n: None)
    assert dest.read_bytes() == b'ok' and len(seen) == 2


def test_failed_download_leaves_no_file_that_counts_as_done(tmp_path):
    # A killed or failed download left a truncated file, skipped forever after.
    dest = tmp_path / 'x.bin'
    with _server([(404, b'<html>not found</html>')] * 3) as (url, _):
        with pytest.raises(OSError):
            pipeline.download(url, dest, tries=3, wait=lambda n: None)
    assert list(tmp_path.iterdir()) == []


def test_get_json_retries_a_cut_off_answer_as_the_house_client():
    with _server([(200, b'{"a": '), (200, b'{"a": 1}')]) as (url, seen):
        assert pipeline.get_json(url, wait=lambda n: None) == {'a': 1}
    assert len(seen) == 2 and seen[0] == pipeline.USER_AGENT


def test_get_bytes_gives_up_on_a_client_error():
    with _server([(404, b'gone'), (200, b'never asked')]) as (url, seen):
        with pytest.raises(OSError):
            pipeline.get_bytes(url, give_up=pipeline.is_client_error, wait=lambda n: None)
    assert len(seen) == 1


def test_json_gz_pages_read_back_and_keep_their_bytes(tmp_path):
    import gzip
    page = tmp_path / 'cache' / 'offset_0000000.json.gz'
    pipeline.write_json_gz(page, [{'a': 1}, {'b': 'ā'}])
    assert pipeline.read_json_gz(page) == [{'a': 1}, {'b': 'ā'}]
    # the bytes the bakes' caches always held: compact JSON, gzip with mtime 0
    assert page.read_bytes() == gzip.compress(json.dumps([{'a': 1}, {'b': 'ā'}]).encode(), mtime=0)
    assert [p.name for p in page.parent.iterdir()] == [page.name]   # no .part left


def test_haversine_m_is_the_great_circle_distance_in_metres():
    assert pipeline.haversine_m(77, 12, 77, 13) == pytest.approx(111_195, rel=1e-4)   # one degree of latitude
    assert pipeline.haversine_m(77.2, 28.6, 77.2, 28.6) == 0


def test_write_if_changed_writes_text_or_bytes_only_when_they_differ(tmp_path):
    p = tmp_path / 'meta' / 'index.json'
    assert pipeline.write_if_changed(p, 'ā\r\n') is True
    assert p.read_bytes() == 'ā\r\n'.encode()          # utf-8, newlines as given
    stamp = p.stat().st_mtime_ns
    assert pipeline.write_if_changed(p, 'ā\r\n'.encode()) is False and p.stat().st_mtime_ns == stamp
    assert pipeline.write_if_changed(p, b'new') is True and p.read_bytes() == b'new'


def test_ingest_ramseraph_downloads_through_the_shared_helper():
    import ingest_ramseraph as ir
    assert ir.http_download is pipeline.download


# ── byte-stable zips (review item 5) ─────────────────────────────────────────

def _zip_twice(tmp_path, make):
    outs = []
    for i, stamp in enumerate((1_000_000_000, 1_700_000_000)):
        d = tmp_path / f'src{i}'
        d.mkdir()
        for name, body in (('x.shp', b'shp'), ('x.dbf', b'dbf')):
            (d / name).write_bytes(body)
            os.utime(d / name, (stamp, stamp))
        out = tmp_path / f'out{i}.shp.zip'
        make(d, out)
        outs.append(out.read_bytes())
    return outs


def test_stable_zip_bytes_do_not_depend_on_file_times(tmp_path):
    a, b = _zip_twice(tmp_path, lambda d, out: pipeline.write_stable_zip(sorted(d.iterdir()), out))
    assert a == b


def test_stable_zip_streams_and_writes_what_writestr_wrote(tmp_path, monkeypatch):
    """Shapefiles and GeoJSON run to GBs: stream them, and keep the bytes (and so the md5 and key) the
    in-memory writer gave."""
    import random
    import zipfile
    files = []
    for name, body in (('a.dbf', b''), ('b.shp', random.Random(7).randbytes(3 << 20)), ('c.txt', b'k\n' * 999)):
        files.append(tmp_path / name)
        files[-1].write_bytes(body)
    ref = tmp_path / 'ref.zip'
    with zipfile.ZipFile(ref, 'w', zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            info = zipfile.ZipInfo(f.name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            zf.writestr(info, f.read_bytes())
    monkeypatch.setattr(Path, 'read_bytes', lambda self: pytest.fail(f'{self.name} loaded whole'))
    pipeline.write_stable_zip(files, tmp_path / 'out.zip')
    monkeypatch.undo()
    assert (tmp_path / 'out.zip').read_bytes() == ref.read_bytes()


def test_bake_formats_zip_with_key_is_byte_stable(tmp_path):
    import bake_formats
    a, b = _zip_twice(tmp_path, lambda d, out: bake_formats.zip_with_key(d, out, ['k']))
    assert a == b


def test_whole_layer_shapefile_zip_is_byte_stable(tmp_path, monkeypatch):
    import bake_whole_layer as bwl

    def fake_ogr(cmd, *a, **k):  # ogr2ogr stand-in: write a fixed shapefile set
        shp = Path(cmd[cmd.index('ESRI Shapefile') + 3])
        for ext in ('shp', 'dbf'):
            p = shp.with_suffix(f'.{ext}')
            p.write_bytes(ext.encode())
            os.utime(p, (fake_ogr.stamp, fake_ogr.stamp))
        fake_ogr.stamp += 10_000_000
    fake_ogr.stamp = 1_000_000_000
    monkeypatch.setattr(bwl, 'run', fake_ogr)
    a, b = _zip_twice(tmp_path, lambda d, out: bwl.write_shapefile_zip(d / 'x.geojson', 'x', out))
    assert a == b


# ── freshness (review item 8) ────────────────────────────────────────────────

def test_is_fresh_needs_a_non_empty_output_newer_than_every_source(tmp_path):
    src, out = tmp_path / 'src.parquet', tmp_path / 'out.geojson'
    src.write_bytes(b'x')
    os.utime(src, (2000, 2000))
    assert not pipeline.is_fresh(out, src)  # missing
    out.write_bytes(b'')
    assert not pipeline.is_fresh(out, src)  # empty
    out.write_bytes(b'{}')
    os.utime(out, (1000, 1000))
    assert not pipeline.is_fresh(out, src)  # older than its source: rebake
    os.utime(out, (3000, 3000))
    assert pipeline.is_fresh(out, src)


def _tiny_parquet(path: Path) -> Path:
    con = pipeline.make_con()
    con.execute("COPY (SELECT 'Ward 1' AS wardname, 29 AS state_lgd, ST_Point(77.6, 12.9) AS geometry) "
                f"TO '{path}' (FORMAT PARQUET)")
    return path


def test_whole_layer_rebakes_an_output_older_than_its_source(tmp_path, monkeypatch):
    # "Skip if size > 0" kept stale (or partial) downloads after a source refresh.
    import bake_whole_layer as bwl
    monkeypatch.setattr(bwl, 'OUT', tmp_path / 'baked')
    pq = _tiny_parquet(tmp_path / 'w.parquet')
    paths = bwl.out_paths('p', 'w')
    paths['geojson'].parent.mkdir(parents=True)
    paths['geojson'].write_text('stale')
    os.utime(paths['geojson'], (1000, 1000))
    written, skipped, errors = bwl.bake_one(pipeline.make_con(), 'w', pq, 'p', 'w', False)
    assert errors == [] and written == 2  # geojson + kml rebuilt
    assert 'Ward 1' in paths['geojson'].read_text()
    written, skipped, _ = bwl.bake_one(pipeline.make_con(), 'w', pq, 'p', 'w', False)
    assert written == 0 and skipped == 3  # second run: nothing to do


def test_whole_layer_failure_leaves_no_partial_output(tmp_path, monkeypatch):
    import bake_whole_layer as bwl
    monkeypatch.setattr(bwl, 'OUT', tmp_path / 'baked')

    def half_then_die(con, parquet, out):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text('{"type":"FeatureCollection","features":[')
        raise RuntimeError('killed')
    monkeypatch.setattr(bwl, 'write_geojson_whole', half_then_die)
    pq = _tiny_parquet(tmp_path / 'w.parquet')
    _, _, errors = bwl.bake_one(None, 'w', pq, 'p', 'w', False)
    assert errors and not bwl.out_paths('p', 'w')['geojson'].exists()


def _wkt_parquet(path: Path, wkts: list[str]) -> Path:
    con = pipeline.make_con()
    rows = ' UNION ALL '.join(f"SELECT {i} AS id, ST_GeomFromText('{w}') AS geometry" for i, w in enumerate(wkts))
    con.execute(f"COPY ({rows} ORDER BY id) TO '{path}' (FORMAT PARQUET)")
    return path


def test_whole_layer_geojson_keeps_every_feature_whole_where_7_decimals_would_break_it(tmp_path):
    """GDAL's RFC 7946 writer snaps to 7 decimals (~1 cm) and repairs whatever that makes invalid, so a
    polygon or line with vertices closer than that came out as a line, a point or a GeometryCollection
    (GLHYMPS, gs_highways, ward maps), and the shapefile step then failed. Such a layer keeps full precision."""
    from bake_whole_layer import write_geojson_whole
    fine = ['POLYGON((77 12, 77.00000002 12, 77.00000002 12.00000002, 77 12.00000002, 77 12))',  # collapses
            'POLYGON((77 12, 77.1 12, 77.1 12.00000003, 77 12))',                                # a sliver
            'LINESTRING(77 12, 77.00000002 12.00000001)',                                         # a short line
            'MULTIPOLYGON(((77 12, 77.00000002 12, 77.00000002 12.00000002, 77 12)),'             # GDAL fails
            '((78 12, 78.1 12, 78.1 12.1, 78 12)))',
            'POLYGON((78 13, 78.1 13, 78.1 13.1, 78 13))']
    pq = _wkt_parquet(tmp_path / 'fine.parquet', fine)
    out = tmp_path / 'fine.geojson'
    write_geojson_whole(pipeline.make_con(), pq, out)
    geoms = [f['geometry'] for f in json.loads(out.read_text())['features']]
    assert [g['type'] for g in geoms] == ['Polygon', 'Polygon', 'LineString', 'MultiPolygon', 'Polygon']
    assert geoms[0]['coordinates'][0][2] == [77.00000002, 12.00000002]   # lon, lat
    first = out.read_bytes()
    write_geojson_whole(pipeline.make_con(), pq, out)
    assert out.read_bytes() == first                                      # a re-run writes the same bytes


def test_whole_layer_geojson_of_a_layer_with_an_ogc_fid_column(tmp_path):
    """NDEM_Landslides (Dec 2026) publishes a column ogc_fid, which DuckDB's ST_Read also adds for the
    feature id: reading the GeoJSON back failed on the duplicate name. The check reads the shapes alone."""
    from bake_whole_layer import write_geojson_whole
    con = pipeline.make_con()
    pq = tmp_path / 'fid.parquet'
    con.execute(f"""COPY (SELECT 7 AS ogc_fid, 'a' AS id,
                     ST_GeomFromText('POLYGON((77 12, 77.1 12, 77.1 12.1, 77 12))') AS geometry) TO '{pq}'""")
    out = tmp_path / 'fid.geojson'
    write_geojson_whole(con, pq, out)
    f = json.loads(out.read_text())['features'][0]
    assert f['properties']['ogc_fid'] == 7 and f['geometry']['coordinates'][0][1] == [77.1, 12]


def test_whole_layer_geojson_needs_the_gdal_driver(tmp_path, monkeypatch):
    import bake_whole_layer as bwl
    monkeypatch.setattr(bwl, 'gdal_geojson_available', lambda con: False)
    with pytest.raises(RuntimeError, match='GDAL GeoJSON driver'):
        bwl.write_geojson_whole(pipeline.make_con(), _tiny_parquet(tmp_path / 'w.parquet'), tmp_path / 'w.geojson')


def test_sizes_and_names_record_each_file_by_size_and_content(tmp_path):
    a = tmp_path / 'X.parquet'
    a.write_bytes(b'one')
    assert pipeline.sizes_and_names({'parquet': a}) == {'sizes': {'parquet': 3},
                                                        'names': pipeline.versioned_names({'parquet': a})}


def test_whole_layer_geojson_falls_back_to_gdal_full_precision_when_every_grid_changes_geometry(tmp_path, monkeypatch):
    # PMGSY_Blocks (Nov 2026): 7, 15 and 12 decimals each changed geometries; GDAL's
    # plain (pre-RFC 7946) writer keeps 15 significant digits and repairs nothing.
    import bake_whole_layer as bwl
    monkeypatch.setattr(bwl, 'GEOJSON_FALLBACK_PRECISIONS', (8, 7))     # every grid too coarse
    pq = _wkt_parquet(tmp_path / 'fine.parquet', ['LINESTRING(77 12, 77.000000002 12.000000001)'])
    out = tmp_path / 'fine.geojson'
    bwl.write_geojson_whole(pipeline.make_con(), pq, out)
    geom = json.loads(out.read_text())['features'][0]['geometry']
    assert geom == {'type': 'LineString', 'coordinates': [[77.0, 12.0], [77.000000002, 12.000000001]]}


def test_whole_layer_geojson_fails_rather_than_ship_changed_geometry(tmp_path, monkeypatch):
    import bake_whole_layer as bwl
    monkeypatch.setattr(bwl, 'geojson_changed_features', lambda *a: 1)  # every writer changes something
    pq = _wkt_parquet(tmp_path / 'fine.parquet', ['LINESTRING(77 12, 77.000000002 12.000000001)'])
    with pytest.raises(ValueError, match='every precision'):
        bwl.write_geojson_whole(pipeline.make_con(), pq, tmp_path / 'fine.geojson')


def test_whole_layer_geojson_is_unchanged_for_a_layer_7_decimals_do_not_break(tmp_path):
    from bake_whole_layer import write_geojson_whole
    pq = _wkt_parquet(tmp_path / 'coarse.parquet', ['POLYGON((77.123456789 12, 77.2 12, 77.2 12.1, 77.123456789 12))',
                                                    'MULTIPOLYGON(((78 12, 78.1 12, 78.1 12.1, 78 12)))'])
    out, plain = tmp_path / 'coarse.geojson', tmp_path / 'plain' / 'coarse.geojson'   # same layer name
    plain.parent.mkdir()
    con = pipeline.make_con()
    write_geojson_whole(con, pq, out)
    con.execute(f"COPY (SELECT * EXCLUDE geometry, geometry FROM '{pq}') TO '{plain}' "
                "WITH (FORMAT GDAL, DRIVER 'GeoJSON', LAYER_CREATION_OPTIONS ('RFC7946=YES'))")
    assert out.read_bytes() == plain.read_bytes()                         # the 7-decimal file, byte for byte
    assert '77.1234568' in out.read_text()


def test_per_state_extract_skip_needs_a_fresh_output(tmp_path):
    src, out = tmp_path / 'src.parquet', tmp_path / 'out.parquet'
    src.write_bytes(b'x')
    out.write_bytes(b'y')
    os.utime(out, (1000, 1000))
    assert not pipeline.is_fresh(out, src)
    os.utime(out, (src.stat().st_mtime + 10,) * 2)
    assert pipeline.is_fresh(out, src)


# ── GeoJSON -> parquet / pmtiles converters (review items 13, 22) ────────────

def _tiny_geojson(path: Path) -> Path:
    path.write_text('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"name":"A"},'
                    '"geometry":{"type":"Point","coordinates":[77.6,12.9]}}]}')
    return path


def test_geojson_to_parquet_adds_the_nearby_bbox_columns(tmp_path):
    out = tmp_path / 'o.parquet'
    assert pipeline.geojson_to_parquet(_tiny_geojson(tmp_path / 'i.geojson'), out, geometry_name='geometry') == 1
    cols = [c[0] for c in pipeline.make_con().execute(f"DESCRIBE SELECT * FROM '{out}'").fetchall()]
    assert {'xmin', 'ymin', 'xmax', 'ymax', 'geometry', 'name'} <= set(cols)
    assert not list(tmp_path.glob('*.raw.parquet'))


def test_geojson_to_parquet_adds_no_reader_column(tmp_path):
    # DuckDB's ST_Read numbers features as OGC_FID; that is not the source's data.
    out = tmp_path / 'o.parquet'
    pipeline.geojson_to_parquet(_tiny_geojson(tmp_path / 'i.geojson'), out, geometry_name='geometry')
    cols = [c[0] for c in pipeline.make_con().execute(f"DESCRIBE SELECT * FROM '{out}'").fetchall()]
    assert cols == ['name', 'geometry', 'xmin', 'ymin', 'xmax', 'ymax']


def _ids_geojson(path: Path, ids: list, props: list[dict] | None = None) -> Path:
    feats = [{'type': 'Feature', **({} if i is None else {'id': i}), 'properties': (props or [{}] * len(ids))[n],
              'geometry': {'type': 'Point', 'coordinates': [77 + n, 12 + n]}} for n, i in enumerate(ids)]
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}))
    return path


def _parquet_rows(out: Path) -> tuple[list[str], list[tuple]]:
    con = pipeline.make_con()
    rows = con.execute(f"SELECT * EXCLUDE (geometry, xmin, ymin, xmax, ymax) FROM '{out}' ORDER BY xmin").fetchall()
    return [d[0] for d in con.description], rows


@pytest.mark.parametrize('ids', [[None, None, None], [0, 1, 2], [1, 2, 3]])
def test_geojson_to_parquet_drops_row_numbers(tmp_path, ids):
    # No feature ids: ST_Read's OGC_FID is just the row number, not source data.
    out = tmp_path / 'o.parquet'
    pipeline.geojson_to_parquet(_ids_geojson(tmp_path / 'i.geojson', ids, [{'n': 'a'}, {'n': 'b'}, {'n': 'c'}]),
                                out, geometry_name='geometry')
    assert _parquet_rows(out) == (['n'], [('a',), ('b',), ('c',)])


def test_geojson_to_parquet_keeps_integer_feature_ids_as_id(tmp_path):
    # ST_Read puts a Feature's integer "id" into OGC_FID: that is source data.
    out = tmp_path / 'o.parquet'
    pipeline.geojson_to_parquet(_ids_geojson(tmp_path / 'i.geojson', [17, 42]), out, geometry_name='geometry')
    assert _parquet_rows(out) == (['id'], [(17,), (42,)])


def test_geojson_to_parquet_keeps_integer_ids_beside_an_id_property(tmp_path):
    out = tmp_path / 'o.parquet'
    gj = _ids_geojson(tmp_path / 'i.geojson', [17, 42], [{'id': 'p1'}, {'id': 'p2'}])
    pipeline.geojson_to_parquet(gj, out, geometry_name='geometry')
    assert _parquet_rows(out) == (['OGC_FID', 'id'], [(17, 'p1'), (42, 'p2')])


def test_geojson_to_parquet_keeps_string_feature_ids(tmp_path):
    # A string "id" comes through as an `id` column; OGC_FID is then row numbers.
    out = tmp_path / 'o.parquet'
    pipeline.geojson_to_parquet(_ids_geojson(tmp_path / 'i.geojson', ['x1', 'x2']), out, geometry_name='geometry')
    assert _parquet_rows(out) == (['id'], [('x1',), ('x2',)])


def test_judiciary_parquet_gets_bbox_columns_for_nearby(tmp_path):
    # bake_judiciary wrote plain ST_Read parquet: no bbox columns, no Hilbert order.
    import bake_judiciary as bj
    out = tmp_path / 'hc.parquet'
    bj.geojson_to_parquet(pipeline.make_con(), _tiny_geojson(tmp_path / 'hc.geojson'), out)
    cols = [c[0] for c in pipeline.make_con().execute(f"DESCRIBE SELECT * FROM '{out}'").fetchall()]
    assert {'xmin', 'ymin', 'xmax', 'ymax'} <= set(cols)


def _popup_geojson(path: Path) -> Path:
    """A feature with a name, a code, a GIS artefact and flat bbox columns."""
    path.write_text('{"type": "FeatureCollection", "features": [{"type": "Feature", "properties": '
                    '{"name": "Patna HC", "code": 7, "Shape_Area": 1.5, "OBJECTID": 3, "xmin": 85.0, '
                    '"ymax": 25.7}, "geometry": {"type": "Point", "coordinates": [85.1, 25.6]}}]}')
    return path


def test_popup_fields_of_a_geojson_leave_out_artefacts_and_bbox(tmp_path):
    import bake_formats
    assert bake_formats.geojson_popup_fields(_popup_geojson(tmp_path / 'p.geojson')) == ['name', 'code', 'OBJECTID']


def test_judiciary_and_community_tiles_carry_popup_fields_only(tmp_path, monkeypatch):
    import bake_community as bc
    import bake_formats
    import bake_judiciary as bj
    seen = []
    monkeypatch.setattr(pipeline, 'run', lambda cmd, *a, **k: seen.append(cmd))
    monkeypatch.setattr(bc, '_run', lambda cmd: seen.append(cmd))
    gj, out = _popup_geojson(tmp_path / 'high_courts.geojson'), tmp_path / 'o.pmtiles'
    bj.geojson_to_pmtiles(gj, out)
    bc.geojson_to_pmtiles(gj, out, 'c_x')
    fields = ['name', 'code', 'OBJECTID']
    assert seen == [bake_formats.pmtiles_args(gj, out, 'high_courts', fields),
                    bake_formats.pmtiles_args(gj, out, 'c_x', fields)]


# ── R2 uploads (review items 1, 11) ──────────────────────────────────────────

class FakeS3:
    class exceptions:  # noqa: N801
        ClientError = KeyError

    def __init__(self, head=None):
        self.head, self.puts = head, []

    def head_object(self, Bucket, Key):  # noqa: N803
        if self.head is None:
            raise KeyError(Key)
        return self.head

    def upload_file(self, path, bucket, key, ExtraArgs, Config):  # noqa: N803
        self.puts.append((key, ExtraArgs))


def test_r2_upload_skips_on_md5_not_size(tmp_path):
    f = tmp_path / 'a.geojson'
    f.write_bytes(b'{"x":[85.1,25.6]}')
    same_size = FakeS3({'ContentLength': f.stat().st_size, 'Metadata': {'md5': 'x' * 32}, 'ETag': '"y"'})
    pipeline.r2_upload(same_size, f, 'k/a.geojson', new_only=False)
    assert len(same_size.puts) == 1
    match = FakeS3({'Metadata': {'md5': pipeline.file_md5(f)}})
    pipeline.r2_upload(match, f, 'k/a.geojson')
    assert match.puts == []


class FakeClientError(Exception):
    """Stands in for botocore's ClientError: not a KeyError, so a missing key in a
    response is a crash here too, as it is against real R2."""


class FakeMultipartS3:
    """Multipart stand-in; `fail_parts` lose their connection every time."""
    class exceptions:  # noqa: N801
        ClientError = FakeClientError

    def __init__(self, fail_parts=()):
        self.objects, self.pending, self.sent, self.completed = {}, {}, [], 0
        self.fail_parts = set(fail_parts)

    def head_object(self, Bucket, Key):  # noqa: N803
        if Key not in self.objects:
            raise FakeClientError('404 Not Found')
        return self.objects[Key]

    def create_multipart_upload(self, Bucket, Key, **extra):  # noqa: N803
        uid = f'u{len(self.pending) + 1}'
        self.pending[uid] = {'extra': extra, 'parts': {}}
        return {'UploadId': uid}

    def upload_part(self, Bucket, Key, PartNumber, UploadId, Body):  # noqa: N803
        if PartNumber in self.fail_parts:
            raise ConnectionResetError('connection dropped')
        self.sent.append(PartNumber)
        self.pending[UploadId]['parts'][PartNumber] = Body
        return {'ETag': f'"e{PartNumber}"'}

    def list_parts(self, Bucket, Key, UploadId, MaxParts):  # noqa: N803
        if UploadId not in self.pending:
            raise FakeClientError('NoSuchUpload')
        parts = [{'PartNumber': n, 'ETag': f'"e{n}"'} for n in sorted(self.pending[UploadId]['parts'])]
        return {'Parts': parts} if parts else {}  # like R2: no 'Parts' key before the first part lands

    def complete_multipart_upload(self, Bucket, Key, UploadId, MultipartUpload):  # noqa: N803
        up = self.pending.pop(UploadId)
        assert [p['PartNumber'] for p in MultipartUpload['Parts']] == sorted(up['parts'])
        self.completed += 1
        self.objects[Key] = {'Metadata': up['extra']['Metadata'], 'extra': up['extra'],
                             'body': b''.join(up['parts'][n] for n in sorted(up['parts']))}


def test_resumable_upload_continues_after_a_dropped_run_and_then_skips(tmp_path):
    f = tmp_path / 'big.geojson'
    f.write_bytes(bytes(range(256)) * 10)          # 2,560 bytes -> 3 parts of 1,000
    state = tmp_path / 'state'
    s3 = FakeMultipartS3(fail_parts={2})
    with pytest.raises(ConnectionResetError):
        pipeline.r2_upload_resumable(s3, f, 'k/big.geojson', state, part_size=1000, tries=2, wait=lambda n: None)
    assert s3.sent == [1] and 'k/big.geojson' not in s3.objects
    s3.fail_parts.clear()
    s3.sent.clear()
    pipeline.r2_upload_resumable(s3, f, 'k/big.geojson', state, part_size=1000, wait=lambda n: None)
    assert s3.sent == [2, 3]                         # resumed: part 1 not sent again
    obj = s3.objects['k/big.geojson']
    assert obj['body'] == f.read_bytes() and obj['Metadata'] == {'md5': pipeline.file_md5(f)}
    assert obj['extra']['ContentDisposition'] == 'attachment; filename="big.geojson"'
    assert not list(state.glob('*.json'))            # state removed once complete
    pipeline.r2_upload_resumable(s3, f, 'k/big.geojson', state, part_size=1000)
    assert s3.completed == 1                         # unchanged file: skipped by md5


def test_resumable_upload_resumes_a_run_that_dropped_before_its_first_part(tmp_path):
    # 2026-11-18: the 2.4 GB water-bodies geojson's saved upload had 0 parts;
    # R2's ListParts then has no 'Parts' key and the resume crashed (KeyError).
    f = tmp_path / 'big.geojson'
    f.write_bytes(bytes(range(256)) * 10)
    state = tmp_path / 'state'
    s3 = FakeMultipartS3(fail_parts={1})
    with pytest.raises(ConnectionResetError):
        pipeline.r2_upload_resumable(s3, f, 'k/big.geojson', state, part_size=1000, tries=2, wait=lambda n: None)
    assert s3.sent == []
    s3.fail_parts.clear()
    pipeline.r2_upload_resumable(s3, f, 'k/big.geojson', state, part_size=1000, wait=lambda n: None)
    assert s3.sent == [1, 2, 3] and s3.objects['k/big.geojson']['body'] == f.read_bytes()


def test_uploads_hold_the_host_wide_lock(tmp_path, monkeypatch):
    lock = tmp_path / 'upload.lock'
    monkeypatch.setattr(pipeline, 'UPLOAD_LOCK', lock)
    f = tmp_path / 'a.parquet'
    f.write_bytes(b'x')
    held = []

    class S3(FakeS3):
        def upload_file(self, *a, **k):
            held.append(lock.is_dir())
    pipeline.r2_upload(S3(), f, 'k/a.parquet')
    s3 = FakeMultipartS3()
    orig = s3.upload_part
    s3.upload_part = lambda **k: held.append(lock.is_dir()) or orig(**k)
    pipeline.r2_upload_resumable(s3, f, 'k/b.parquet', tmp_path / 'state')
    assert held == [True, True] and not lock.exists()


def test_uploads_never_overwrite_other_bytes_unless_asked(tmp_path):
    # R2 objects are served immutable: overwriting is the exception a caller names (audit 2026-12-12 B2).
    f = tmp_path / 'a.parquet'
    f.write_bytes(b'new bytes')
    with pytest.raises(pipeline.KeyTaken):
        pipeline.r2_upload(FakeS3({'Metadata': {'md5': 'f' * 32}}), f, 'k/a.parquet')
    s3 = FakeMultipartS3()
    s3.objects['k/a.parquet'] = {'Metadata': {'md5': 'f' * 32}}
    with pytest.raises(pipeline.KeyTaken):
        pipeline.r2_upload_resumable(s3, f, 'k/a.parquet', tmp_path / 'state')
    with pytest.raises(pipeline.KeyTaken):
        pipeline.r2_upload_retrying(s3, f, 'k/a.parquet', tmp_path / 'state')
    assert s3.sent == []
    overwrite = FakeS3({'Metadata': {'md5': 'f' * 32}})
    pipeline.r2_upload(overwrite, f, 'k/a.parquet', new_only=False)
    assert [k for k, _ in overwrite.puts] == ['k/a.parquet']


def test_a_new_only_upload_refuses_to_overwrite_other_bytes(tmp_path):
    # Fixed keys (Overture <release>-r<N>/, releases/) must never get new bytes.
    f = tmp_path / 'a.parquet'
    f.write_bytes(b'new bytes')
    taken = FakeS3({'Metadata': {'md5': 'f' * 32}})
    with pytest.raises(pipeline.KeyTaken, match='k/a.parquet'):
        pipeline.r2_upload(taken, f, 'k/a.parquet', new_only=True)
    assert taken.puts == []
    s3 = FakeMultipartS3()
    s3.objects['k/a.parquet'] = {'Metadata': {'md5': 'f' * 32}}
    with pytest.raises(pipeline.KeyTaken):
        pipeline.r2_upload_retrying(s3, f, 'k/a.parquet', tmp_path / 'state', new_only=True)
    assert s3.sent == []
    pipeline.r2_upload(FakeS3({'Metadata': {'md5': pipeline.file_md5(f)}}), f, 'k/a.parquet', new_only=True)
    fresh = FakeS3()
    pipeline.r2_upload(fresh, f, 'k/a.parquet', new_only=True)  # absent: uploads
    assert [k for k, _ in fresh.puts] == ['k/a.parquet']


def test_r2_upload_trusts_a_single_part_etag_when_no_md5_metadata(tmp_path):
    # Objects put by upload_baked.py / wrangler carry no md5 metadata; a
    # single-part ETag is the MD5, so an unchanged file is still skipped.
    f = tmp_path / 'a.kml'
    f.write_bytes(b'<kml/>')
    s3 = FakeS3({'Metadata': {}, 'ETag': f'"{pipeline.file_md5(f)}"'})
    pipeline.r2_upload(s3, f, 'k/a.kml')
    assert s3.puts == []
    multipart = FakeS3({'Metadata': {}, 'ETag': f'"{pipeline.file_md5(f)}-3"'})
    pipeline.r2_upload(multipart, f, 'k/a.kml', new_only=False)
    assert len(multipart.puts) == 1


def test_r2_upload_serves_downloads_as_attachments_and_tiles_inline(tmp_path):
    s3 = FakeS3()
    for name in ('a.parquet', 'a.geojson', 'a.kml', 'a.shp.zip', 'a.pmtiles'):
        (tmp_path / name).write_bytes(b'x')
        pipeline.r2_upload(s3, tmp_path / name, f'k/{name}')
    disp = {k: e['ContentDisposition'] for k, e in s3.puts}
    assert disp['k/a.pmtiles'] == 'inline'  # MapLibre range-reads it
    for name in ('a.parquet', 'a.geojson', 'a.kml', 'a.shp.zip'):
        assert disp[f'k/{name}'] == f'attachment; filename="{name}"'
    assert {k: e['ContentType'] for k, e in s3.puts}['k/a.shp.zip'] == 'application/zip'


def _upload_baked_env(monkeypatch, tmp_path, remote: dict[str, str] | None = None):
    import upload_baked as ub
    monkeypatch.setattr(ub, 'BAKED', tmp_path / 'data' / 'baked')
    monkeypatch.setattr(ub, 'ROOT', tmp_path)
    monkeypatch.setattr(ub, 'r2_client', lambda: 'S3')
    monkeypatch.setattr(ub, '_remote_md5', lambda s3, key: (remote or {}).get(key))
    calls = []
    monkeypatch.setattr(ub, 'r2_upload', lambda s3, path, key, **kw: calls.append((path.name, key, kw)))
    for k in ('R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY', 'CLOUDFLARE_ACCOUNT_ID'):
        monkeypatch.setenv(k, 'x')
    return ub, calls


def test_upload_baked_publishes_new_bytes_under_content_versioned_keys(tmp_path, monkeypatch, capsys):
    # It overwrote data/baked/<prefix>/<name> in place while R2 serves every object immutable
    # (audit 2026-12-12 B2). New bytes now go to <name>.<md5:8>.<ext> with new_only, and it prints
    # each key for the catalog patch. A file over its download limit, or half-written, never goes up.
    from tile_keys import versioned_key
    baked = tmp_path / 'data' / 'baked' / 'admin' / 'wards-x'
    baked.mkdir(parents=True)
    for name in ('wards_x.geojson', 'wards_x.shp.zip', 'wards_x.kml.over-limit', 'wards_x.part.kml'):
        (baked / name).write_bytes(name.encode())
    ub, calls = _upload_baked_env(monkeypatch, tmp_path)
    assert ub.main([]) == 0
    want = {n: f'admin/wards-x/{versioned_key(n, pipeline.file_md5(baked / n))}' for n in ('wards_x.geojson', 'wards_x.shp.zip')}
    assert calls == [(n, k, {'new_only': True}) for n, k in want.items()]
    out = capsys.readouterr().out
    assert all(f'admin/wards-x/{n} -> {k}' in out for n, k in want.items())


def test_upload_baked_leaves_a_published_key_that_holds_the_same_bytes(tmp_path, monkeypatch, capsys):
    # A legacy fixed key already serving these exact bytes needs no new key and no catalog patch.
    baked = tmp_path / 'data' / 'baked' / 'reference'
    baked.mkdir(parents=True)
    (baked / 'india_boundary.geojson').write_bytes(b'{}')
    ub, calls = _upload_baked_env(monkeypatch, tmp_path,
                                  {'reference/india_boundary.geojson': pipeline.file_md5(baked / 'india_boundary.geojson')})
    assert ub.main([]) == 0
    assert calls == [] and 'unchanged' in capsys.readouterr().out


def test_upload_r2_sh_is_retired():
    # Its level_of() put 32 ward parquets under admin/misc/ and it overwrote published keys; nothing
    # documented ran it any more (audit 2026-12-12). upload_baked.py is the one uploader of data/baked.
    assert not (HERE / 'upload_r2.sh').exists()
    assert not (HERE / 'upload_r2_multipart.py').exists()  # r2_upload does multipart itself
    assert '--pairs' not in (HERE / 'upload_baked.py').read_text()


# ── one copy of the R2 constants and helpers (review items 16, 20) ───────────

def test_find_parquet_looks_in_sources_then_data_baked(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT', tmp_path)
    baked = tmp_path / 'data' / 'baked' / 'admin' / 'wards-x' / 'wards_x.parquet'
    baked.parent.mkdir(parents=True)
    baked.write_bytes(b'x')
    layer = {'parquet': {'url': f'{pipeline.R2_PUBLIC}/admin/wards-x/wards_x.parquet'}}
    assert pipeline.find_parquet(layer) == baked
    src = tmp_path / 'sources' / 'india-geodata' / 'wards_x.parquet'
    src.parent.mkdir(parents=True)
    src.write_bytes(b'x')
    assert pipeline.find_parquet(layer) == src
    assert pipeline.find_parquet({'parquet': None}) is None


def test_build_scripts_share_the_r2_constants_and_helpers():
    import build_api_indexes
    import build_catalog
    import build_ward_index
    assert build_catalog.R2 == pipeline.R2_PUBLIC
    assert build_api_indexes.find_parquet is pipeline.find_parquet
    assert build_ward_index.find_parquet is pipeline.find_parquet
    assert not hasattr(build_catalog, '_load_prev_layers')  # no callers anywhere


# ── catalog patching (review items 6, 7) ─────────────────────────────────────

def test_upsert_by_id_replaces_in_place_and_appends_new():
    rows = [{'id': 'a', 'v': 1}, {'id': 'b', 'v': 1}, {'id': 'c', 'v': 1}]
    assert pipeline.upsert_by_id(rows, {'id': 'b', 'v': 2}) == [
        {'id': 'a', 'v': 1}, {'id': 'b', 'v': 2}, {'id': 'c', 'v': 1}]
    assert [r['id'] for r in pipeline.upsert_by_id(rows, {'id': 'd'})] == ['a', 'b', 'c', 'd']


def test_upsert_layer_keeps_position_and_first_fetched_at():
    catalog = {'layers': [{'id': 'x', 'fetched_at': '2026-01-01T00:00:00+00:00'}, {'id': 'y'}],
               'level_meta': {}, 'level_order': ['x', 'y'], 'categories': {'a': 'A', 'other': 'Other'}}
    entry = {'id': 'x', 'rows': 5, 'fetched_at': '2026-11-17T00:00:00+00:00'}
    pipeline.upsert_layer(catalog, entry, level_meta={'label': 'X'},
                          attribution=('S', {'name': 's'}), category=('economy', 'Economy'))
    assert catalog['layers'][0] == {'id': 'x', 'rows': 5, 'fetched_at': '2026-01-01T00:00:00+00:00'}
    assert catalog['level_order'] == ['x', 'y'] and catalog['level_meta']['x'] == {'label': 'X'}
    assert catalog['attribution']['S'] == {'name': 's'}
    assert list(catalog['categories']) == ['a', 'economy', 'other']  # 'other' stays last


def test_register_layer_keeps_rebaked_tiles_on_a_rerun(tmp_path):
    """Re-registering a bake (same data) must not point the layer back at the
    bake's own tiles: rebake_tiles.py's tiles carry the Filter panel's columns."""
    r2 = 'https://pub.r2.dev'
    rebaked = {'url': f'{r2}/e/X.c08c0de4.pmtiles', 'bytes': 7}
    parquet = {'url': f'{r2}/e/X.11111111.parquet', 'bytes': 3}
    catalog, manifest = tmp_path / 'catalog.json', tmp_path / 'manifest.json'
    catalog.write_text(json.dumps({'layers': [{'id': 'x', 'parquet': parquet, 'pmtiles': rebaked,
                                               'fetched_at': '2026-01-01'}]}))
    manifest.write_text('[]')
    entry = {'id': 'x', 'parquet': dict(parquet), 'pmtiles': {'url': f'{r2}/e/X.99999999.pmtiles', 'bytes': 9}}
    pipeline.register_layer(catalog, manifest, entry, {'id': 'x'}, {'label': 'X'})
    layer = json.loads(catalog.read_text())['layers'][0]
    assert layer['pmtiles'] == rebaked
    assert layer['fetched_at'] == '2026-01-01'


def test_register_layer_as_built_takes_the_entry_given_the_previous_one(tmp_path):
    """A bake that makes every file of the layer: its entry (built from the
    previous one) stands as built, its own tiles and this build's fetched_at."""
    r2 = 'https://pub.r2.dev'
    old = {'id': 'x', 'parquet': {'url': f'{r2}/e/X.1.parquet', 'bytes': 3},
           'pmtiles': {'url': f'{r2}/e/X.c08c0de4.pmtiles', 'bytes': 7}, 'fetched_at': '2026-01-01',
           'refresh': {'audited_at': '2026-02-02'}}
    catalog, manifest = tmp_path / 'catalog.json', tmp_path / 'manifest.json'
    catalog.write_text(json.dumps({'layers': [{'id': 'w'}, old]}))
    manifest.write_text('[{"id": "x", "old": true}]')
    seen = []

    def entry_for(prev):
        seen.append(prev)
        return {'id': 'x', 'parquet': dict(old['parquet']), 'pmtiles': {'url': f'{r2}/e/X.9.pmtiles', 'bytes': 9},
                'fetched_at': '2026-11-22', 'refresh': {'audited_at': prev['refresh']['audited_at']}}
    pipeline.register_layer(catalog, manifest, entry_for, {'id': 'x'}, {'label': 'X'}, as_built=True)
    assert seen == [old]
    got = json.loads(catalog.read_text())
    assert [x['id'] for x in got['layers']] == ['w', 'x'] and got['level_order'] == ['x']
    assert got['layers'][1] == entry_for(old)
    assert json.loads(manifest.read_text()) == [{'id': 'x'}]


def test_layer_files_name_the_local_files_their_urls_and_manifest_columns(tmp_path):
    exts = {'parquet': 'parquet', 'pmtiles': 'pmtiles', 'shapefile': 'shp.zip'}
    assert pipeline.layer_paths(tmp_path, 'X', exts) == {
        'parquet': tmp_path / 'X.parquet', 'pmtiles': tmp_path / 'X.pmtiles', 'shapefile': tmp_path / 'X.shp.zip'}
    names = {'parquet': 'X.a.parquet', 'pmtiles': 'X.b.pmtiles', 'shapefile': 'X.c.shp.zip'}
    sizes = {'parquet': 1, 'pmtiles': 2, 'shapefile': 3}
    blocks = pipeline.format_blocks(exts, names, sizes, 'https://r2/e/x')
    assert list(blocks) == ['parquet', 'pmtiles', 'shapefile']
    assert blocks['shapefile'] == {'url': 'https://r2/e/x/X.c.shp.zip', 'bytes': 3}
    assert list(pipeline.manifest_files(names, sizes).items()) == [
        ('parquet_file', 'X.a.parquet'), ('parquet_bytes', 1), ('pmtiles_file', 'X.b.pmtiles'), ('pmtiles_bytes', 2)]


def test_upload_layer_puts_every_local_file_at_its_versioned_key(tmp_path, monkeypatch):
    exts = {'parquet': 'parquet', 'pmtiles': 'pmtiles'}
    for p in pipeline.layer_paths(tmp_path, 'X', exts).values():
        p.write_bytes(p.name.encode())
    keys = []
    monkeypatch.setattr(pipeline, 'r2_client', lambda **kw: 'S3')
    monkeypatch.setattr(pipeline, 'r2_upload', lambda s3, p, k: keys.append((s3, p.name, k)))
    names = pipeline.upload_layer(tmp_path, 'X', exts, 'e/x')
    assert keys == [('S3', 'X.parquet', f'e/x/{names["parquet"]}'), ('S3', 'X.pmtiles', f'e/x/{names["pmtiles"]}')]


def test_step_cli_runs_the_named_step_with_its_options(capsys):
    seen = []
    steps = {'pull': lambda a: seen.append(('pull', a.max_minutes)) or 'pulled', 'bake': lambda a: seen.append('bake')}
    assert pipeline.step_cli('doc', steps, ('--max-minutes', {'type': float, 'default': 5}),
                             argv=['pull', '--max-minutes', '2']) == 'pulled'
    pipeline.step_cli('doc', steps, argv=['bake'])
    assert seen == [('pull', 2.0), 'bake']
    with pytest.raises(SystemExit):
        pipeline.step_cli('doc', steps, argv=['upload'])
    assert "invalid choice: 'upload'" in capsys.readouterr().err


def test_versioned_names_name_each_file_by_its_content(tmp_path):
    a, b = tmp_path / 'X.parquet', tmp_path / 'X.shp.zip'
    a.write_bytes(b'one')
    b.write_bytes(b'two')
    names = pipeline.versioned_names({'parquet': a, 'shapefile': b})
    assert names == {'parquet': f'X.{pipeline.file_md5(a)[:8]}.parquet',
                     'shapefile': f'X.{pipeline.file_md5(b)[:8]}.shp.zip'}


def test_upload_versioned_names_each_key_by_content_and_is_stable(tmp_path):
    a = tmp_path / 'X.parquet'
    a.write_bytes(b'one')
    keys = []
    names = pipeline.upload_versioned('S3', {'parquet': a}, 'e/x', put=lambda s3, p, k: keys.append(k))
    assert keys == [f'e/x/{names["parquet"]}'] and names['parquet'] == f'X.{pipeline.file_md5(a)[:8]}.parquet'
    assert pipeline.upload_versioned('S3', {'parquet': a}, 'e/x', put=lambda s3, p, k: keys.append(k)) == names
    a.write_bytes(b'two')  # new content, new key
    assert pipeline.upload_versioned('S3', {'parquet': a}, 'e/x', put=lambda *_: None) != names


def test_upsert_layer_stamps_a_new_layer_once():
    catalog = {'layers': []}
    pipeline.upsert_layer(catalog, {'id': 'n'}, level_meta={})
    stamp = catalog['layers'][0]['fetched_at']
    assert stamp
    pipeline.upsert_layer(catalog, {'id': 'n', 'fetched_at': 'later'}, level_meta={})
    assert catalog['layers'][0]['fetched_at'] == stamp and catalog['level_order'] == ['n']


def test_write_json_ends_with_a_newline(tmp_path):
    p = tmp_path / 'm.json'
    pipeline.write_json(p, [{'id': 'a', 'name': 'ā'}])
    assert p.read_text().endswith(']\n') and '\\u0101' in p.read_text()


# ── durable cache backup to R2 (review item 10) ─────────────────────────────

class FakeBucket:
    """list_objects_v2 / upload_file / download_file over a dict, paged two
    keys at a time so the listing's continuation is exercised."""
    class exceptions:  # noqa: N801
        ClientError = KeyError

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.extra: dict[str, dict] = {}

    def list_objects_v2(self, Bucket, Prefix, **kw):  # noqa: N803
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        start = int(kw.get('ContinuationToken') or 0)
        page = keys[start:start + 2]
        out = {'KeyCount': len(page), 'IsTruncated': start + 2 < len(keys),
               'Contents': [{'Key': k, 'ETag': f'"{pipeline.hashlib.md5(self.objects[k]).hexdigest()}"',
                             'Size': len(self.objects[k])} for k in page]}
        if out['IsTruncated']:
            out['NextContinuationToken'] = str(start + 2)
        return out

    def upload_file(self, path, bucket, key, ExtraArgs=None, Config=None):  # noqa: N803
        self.objects[key] = Path(path).read_bytes()
        self.extra[key] = ExtraArgs

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(self.objects[key])


def _cache(tmp_path):
    d = tmp_path / 'raw'
    (d / 'a').mkdir(parents=True)
    (d / 'a' / 'p1.json.gz').write_bytes(b'one')
    (d / 'p2.json').write_bytes(b'two')
    (d / 'p3.json').write_bytes(b'three')
    (d / 'p4.json.part').write_bytes(b'half')       # a write in progress: never backed up
    return d


def test_checkpoint_cache_uploads_under_cache_prefix_and_skips_unchanged(tmp_path):
    d, s3 = _cache(tmp_path), FakeBucket()
    assert pipeline.checkpoint_cache(d, 'bake_x', s3) == 3
    assert sorted(s3.objects) == ['cache/bake_x/a/p1.json.gz', 'cache/bake_x/p2.json', 'cache/bake_x/p3.json']
    assert s3.extra['cache/bake_x/p2.json']['CacheControl'] == 'no-cache'
    assert pipeline.checkpoint_cache(d, 'bake_x', s3) == 0     # md5 match: nothing re-sent
    (d / 'p2.json').write_bytes(b'two, changed')
    (d / 'p5.json').write_bytes(b'five')
    assert pipeline.checkpoint_cache(d, 'bake_x', s3) == 2
    assert s3.objects['cache/bake_x/p2.json'] == b'two, changed'


def test_restore_cache_fetches_only_missing_files(tmp_path):
    d, s3 = _cache(tmp_path), FakeBucket()
    pipeline.checkpoint_cache(d, 'bake_x', s3)
    fresh = tmp_path / 'fresh'
    fresh.mkdir()
    (fresh / 'p2.json').write_bytes(b'local wins')
    assert pipeline.restore_cache(fresh, 'bake_x', s3) == 2
    assert (fresh / 'a' / 'p1.json.gz').read_bytes() == b'one'
    assert (fresh / 'p2.json').read_bytes() == b'local wins'
    assert pipeline.restore_cache(fresh, 'bake_x', s3) == 0     # second run: no work
    assert not list(fresh.rglob('*.part*'))


def test_cache_backup_restores_checkpoints_at_intervals_and_on_failure(tmp_path):
    d, s3 = _cache(tmp_path), FakeBucket()
    s3.objects['cache/job/old.json'] = b'from an earlier run'
    with pytest.raises(RuntimeError):
        with pipeline.cache_backup(d, 'job', s3, every_s=0.05):
            assert (d / 'old.json').read_bytes() == b'from an earlier run'
            (d / 'new.json').write_bytes(b'answer')
            for _ in range(200):                      # wait for an interval checkpoint
                if 'cache/job/new.json' in s3.objects:
                    break
                threading.Event().wait(0.02)
            assert 'cache/job/new.json' in s3.objects
            (d / 'last.json').write_bytes(b'saved on the way out')
            raise RuntimeError('killed mid-run')
    assert s3.objects['cache/job/last.json'] == b'saved on the way out'


def _recording_backup(seen):
    @contextlib.contextmanager
    def fake(local_dir, prefix, *a, **k):
        seen.append(('enter', local_dir, prefix))
        yield
        seen.append(('exit',))
    return fake


@pytest.mark.parametrize('name, prefix', [
    ('bake_mgnrega_districts', 'bake_mgnrega_districts'),
    ('bake_state_finance', 'bake_state_finance'),
    ('bake_wbc1_water_bodies', 'bake_wbc1_water_bodies'),
    ('bake_cityfinance_ulbs', 'cityfinance'),
    ('bake_cityfinance_balance_sheet', 'cityfinance'),
])
def test_pull_steps_run_inside_a_cache_backup(monkeypatch, name, prefix):
    import importlib
    mod = importlib.import_module(name)
    seen = []
    monkeypatch.setattr(mod, 'cache_backup', _recording_backup(seen))
    monkeypatch.setattr(mod, 'pull', lambda *a, **k: seen.append(('pull',)) or True)
    monkeypatch.setattr(sys, 'argv', [name, 'pull'])
    with contextlib.suppress(SystemExit):
        mod.main()
    assert [s[0] for s in seen] == ['enter', 'pull', 'exit']
    assert seen[0][1:] == (mod.RAW, prefix)


def test_fetch_osm_areas_runs_inside_a_cache_backup(monkeypatch, tmp_path):
    import build_ward_index
    import fetch_osm_areas
    (tmp_path / 'catalog.json').write_text('{"layers": []}')
    monkeypatch.setattr(build_ward_index, 'CATALOG', tmp_path / 'catalog.json')
    seen = []
    monkeypatch.setattr(fetch_osm_areas, 'cache_backup', _recording_backup(seen))
    monkeypatch.setattr(sys, 'argv', ['fetch_osm_areas'])
    assert fetch_osm_areas.main() == 0
    assert seen == [('enter', fetch_osm_areas.CACHE, 'fetch_osm_areas'), ('exit',)]


def test_cache_backup_without_r2_credentials_is_local_only(tmp_path, monkeypatch):
    for k in ('CLOUDFLARE_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY'):
        monkeypatch.delenv(k, raising=False)
    d = _cache(tmp_path)
    with pipeline.cache_backup(d, 'job'):
        (d / 'x.json').write_text('{}')
    assert (d / 'x.json').exists()


def test_read_head_reads_only_the_first_bytes(tmp_path):
    f = tmp_path / 'x.pmtiles'
    f.write_bytes(b'PMTiles' + b'\0' * 1000)
    assert pipeline.read_head(f, 7) == b'PMTiles'


def test_no_script_loads_a_whole_file_to_look_at_its_first_bytes():
    here = Path(__file__).resolve().parent
    offenders = [p.name for p in here.glob('*.py')
                 if not p.name.startswith('test_') and 'read_bytes()[' in p.read_text()]
    assert offenders == []


def test_judiciary_bake_fails_loudly_and_leaves_no_partial_file(tmp_path, monkeypatch):
    """A failed format used to print FAIL and exit 0, so a partial bake looked done."""
    import bake_judiciary as bj
    src = tmp_path / 'LGD_States.parquet'
    src.write_bytes(b'x')
    monkeypatch.setattr(bj, 'SRC', src)
    monkeypatch.setattr(bj, 'OUT', tmp_path / 'out')
    monkeypatch.setattr(bj, 'make_con', lambda: None)
    monkeypatch.setattr(bj, 'dissolve_layer', lambda con, s, lookup, kind, out: out.write_text('{}'))

    def half_written(con, gj, out):
        out.write_text('half')
        raise RuntimeError('disk full')
    monkeypatch.setattr(bj, 'geojson_to_parquet', half_written)
    for name in ('geojson_to_pmtiles', 'write_shapefile_zip'):
        monkeypatch.setattr(bj, name, lambda gj, *a: a[-1].write_text('ok'))
    monkeypatch.setattr(bj, 'write_kml_from_geojson', lambda gj, name, out: out.write_text('ok'))
    assert bj.main() == 1
    out = tmp_path / 'out'
    assert not list(out.glob('*.parquet')) and not list(out.glob('*.part*'))
    assert (out / 'high_courts.kml').exists()


# ── a requested layer follows the usual licence policy (owner 2026-12-05: requests are free) ──

def test_a_requested_layer_may_be_non_commercial(monkeypatch):
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    cat = pipeline.upsert_layer({'layers': []}, {'id': 'a', 'level': 'a', 'licence': 'CC-BY-NC-4.0',
                                                 'requested_by': {'name': 'A'}}, {'label': 'A'})
    cat = pipeline.upsert_layer(cat, {'id': 'b', 'level': 'b', 'licence': 'CC-BY-4.0', 'non_commercial': True,
                                      'requested_by': {'name': 'B'}}, {'label': 'B'})
    assert [layer['id'] for layer in cat['layers']] == ['a', 'b']


# ── a supported layer: the support is catalog state, kept when the layer is rebuilt ──

def test_a_rebuilt_layer_keeps_its_support(monkeypatch):
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    sup = [{'name': 'Org A', 'until': '2027-11-30'}, {'name': 'Org B', 'until': '2027-06-30'}]
    cat = {'layers': [{'id': 'a', 'level': 'a', 'licence': 'CC0-1.0', 'rows': 1, 'supported_by': sup}]}
    cat = pipeline.upsert_layer(cat, {'id': 'a', 'level': 'a', 'licence': 'CC0-1.0', 'rows': 2}, {'label': 'A'})
    assert cat['layers'][0]['supported_by'] == sup and cat['layers'][0]['rows'] == 2
    with pytest.raises(pipeline.SupportedLayerNotOpen):     # a rebuild that turns it non-commercial stops
        pipeline.upsert_layer(cat, {'id': 'a', 'level': 'a', 'licence': 'CC-BY-NC-4.0'}, {'label': 'A'})


def test_a_supported_layer_that_is_non_commercial_or_community_is_refused(monkeypatch):
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    sup = [{'name': 'A', 'until': '2027-01-01'}]
    for bad in ({'licence': 'CC-BY-NC-4.0'}, {'licence': 'CC0-1.0', 'provenance': 'community'}):
        with pytest.raises(pipeline.SupportedLayerNotOpen):
            pipeline.upsert_layer({'layers': []}, {'id': 'x', 'level': 'x', 'supported_by': sup, **bad}, {'label': 'X'})


def test_a_layer_rebuilt_as_built_keeps_its_support_and_is_checked(monkeypatch):
    gated = []
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', gated.append)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    sup = [{'name': 'Org A', 'until': '2027-11-30'}]
    cat = {'layers': [{'id': 'x', 'licence': 'CC0-1.0', 'rows': 1, 'fetched_at': '2026-01-01', 'supported_by': sup}]}
    pipeline.upsert_as_built(cat, {'id': 'x', 'licence': 'CC0-1.0', 'rows': 2, 'fetched_at': '2026-12-01'}, {})
    assert cat['layers'] == [{'id': 'x', 'licence': 'CC0-1.0', 'rows': 2, 'fetched_at': '2026-12-01',
                              'supported_by': sup}]
    assert gated == ['x']
    with pytest.raises(pipeline.SupportedLayerNotOpen):
        pipeline.upsert_as_built(cat, {'id': 'x', 'licence': 'CC-BY-NC-4.0'}, {})


def test_an_as_built_entry_without_fetched_at_keeps_the_first_one(monkeypatch):
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    cat = {'layers': [{'id': 'x', 'fetched_at': '2026-01-01'}]}
    pipeline.upsert_as_built(cat, {'id': 'x', 'rows': 2}, {})
    assert cat['layers'] == [{'id': 'x', 'rows': 2, 'fetched_at': '2026-01-01'}]


def test_an_as_built_entry_takes_no_tiles_or_fields_the_bake_left_out(monkeypatch):
    # Only catalog state carries over: a rebaked tile block or a format the bake no longer writes does not.
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)
    r2 = 'https://pub.r2.dev'
    old = {'id': 'x', 'parquet': {'url': f'{r2}/X.11111111.parquet'}, 'pmtiles': {'url': f'{r2}/X.c08c0de4.pmtiles'},
           'kml': {'url': f'{r2}/X.1.kml'}, 'fetched_at': '2026-01-01'}
    entry = {'id': 'x', 'parquet': {'url': f'{r2}/X.11111111.parquet'}, 'fetched_at': '2026-12-01'}
    cat = pipeline.upsert_as_built({'layers': [old]}, dict(entry), {})
    assert cat['layers'] == [entry]


# ── download size limits per format ──────────────────────────────────────────


def _sized(tmp_path, name, nbytes):
    p = tmp_path / name
    with p.open('wb') as fh:
        fh.truncate(nbytes)
    return p


def test_format_limits_are_350_mb_kml_and_1_gb_geojson():
    assert pipeline.over_format_limit('kml', 350_000_001)
    assert not pipeline.over_format_limit('kml', 350_000_000)
    assert pipeline.over_format_limit('geojson', 1_000_000_001)
    assert not pipeline.over_format_limit('geojson', 1_000_000_000)
    # parquet, pmtiles and shapefile have no download limit here (shapefile's 2 GB is enforced at bake)
    assert not pipeline.over_format_limit('parquet', 10**12)
    assert not pipeline.over_format_limit('shapefile', 10**12)


def test_upload_versioned_never_uploads_a_file_over_its_format_limit(tmp_path, monkeypatch):
    monkeypatch.setitem(pipeline.FORMAT_MAX_BYTES, 'kml', 10)
    small, big = _sized(tmp_path, 'a.geojson', 5), _sized(tmp_path, 'a.kml', 11)
    keys = []
    names = pipeline.upload_versioned('S3', {'geojson': small, 'kml': big}, 'e/x', put=lambda s3, p, k: keys.append(k))
    assert list(names) == ['geojson'] and len(keys) == 1


def test_format_blocks_leave_out_a_format_that_was_not_uploaded():
    blocks = pipeline.format_blocks(['parquet', 'kml'], {'parquet': 'x.1.parquet'}, {'parquet': 3, 'kml': 9}, 'https://r2/e')
    assert blocks == {'parquet': {'url': 'https://r2/e/x.1.parquet', 'bytes': 3}}


def test_and_list_reads_like_a_sentence():
    assert [pipeline.and_list(x) for x in (['A'], ['A', 'B'], ['A', 'B', 'C'])] == ['A', 'A and B', 'A, B and C']


def test_a_file_not_uploaded_yet_is_read_from_this_machine_only_if_it_is_the_same_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT', tmp_path)
    for name in ('X.parquet', 'X.pmtiles'):
        local = tmp_path / 'data' / 'baked' / 'water' / name
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b'one')
        url = f"{pipeline.R2_PUBLIC}/water/{pipeline.versioned_names({'f': local})['f']}"
        assert pipeline.local_copy(url) == local
        local.write_bytes(b'two')
        assert pipeline.local_copy(url) is None
    assert pipeline.local_copy(f'{pipeline.R2_PUBLIC}/water/none.12345678.parquet') is None
    assert pipeline.local_copy('https://elsewhere.example/X.parquet') is None
