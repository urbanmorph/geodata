"""Security and integrity guards in the pipeline (audit 13 Dec 2026).

- a contributor's raw file is read only as the format it claims (a GDAL VRT
  saved as .kml could otherwise read local files into a public layer);
- a bake publishes only accepted submissions;
- an R2 error other than "not found" never counts as "no object" (that
  would let an upload overwrite an immutable key);
- catalog.json is written whole or not at all, and read-modify-write patches
  are serialised so two scripts never lose each other's entries.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_pipeline_security.py -q"""

import io
import json
import os
import sys
import threading
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import bake_community as bc  # noqa: E402
import pipeline  # noqa: E402

VRT = (b'<OGRVRTDataSource><OGRVRTLayer name="s"><SrcDataSource>/etc/hosts</SrcDataSource>'
       b'</OGRVRTLayer></OGRVRTDataSource>')
KML = b'<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document/></kml>'
GPX = b'\xef\xbb\xbf<?xml version="1.0"?><!-- made by x --><gpx version="1.1"></gpx>'


def _kmz(name: str, body: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr(name, body)
    return buf.getvalue()


# ---------- raw file matches its claimed format ------------------------------

@pytest.mark.parametrize('fmt,data', [
    ('kml', KML),
    ('gpx', GPX),
    ('kmz', _kmz('doc.kml', KML)),
    ('geojson', b' {"type":"FeatureCollection","features":[]}'),
    ('json', b'{"type":"FeatureCollection","features":[]}'),
    ('parquet', b'PAR1' + b'\0' * 32 + b'PAR1'),
])
def test_a_real_file_passes_the_raw_check(tmp_path, fmt, data) -> None:
    raw = tmp_path / f'_raw_x.{fmt}'
    raw.write_bytes(data)
    bc.check_raw(raw, fmt)


@pytest.mark.parametrize('fmt,data', [
    ('kml', VRT),                                                   # the proven attack
    ('kml', b'<?xml version="1.0"?>' + VRT),
    ('kml', b'<!DOCTYPE kml [<!ENTITY x SYSTEM "file:///etc/hosts">]><kml>&x;</kml>'),
    ('gpx', KML),                                                   # wrong root
    ('kmz', KML),                                                   # not a zip
    ('kmz', _kmz('doc.kml', VRT)),                                  # a VRT inside the zip
    ('kmz', _kmz('a.vrt', VRT)),                                    # no .kml inside
    ('geojson', VRT),
    ('parquet', b'not parquet'),
    ('tcx', b'<TrainingCenterDatabase/>'),                          # no reader for it in the bake
])
def test_a_disguised_or_wrong_file_is_refused(tmp_path, fmt, data) -> None:
    raw = tmp_path / f'_raw_x.{fmt}'
    raw.write_bytes(data)
    with pytest.raises(bc.RawFileRefused):
        bc.check_raw(raw, fmt)


def test_ogr2ogr_is_told_the_reader_so_content_cannot_pick_one(tmp_path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(bc, '_run', lambda cmd: calls.append(cmd))
    raw = tmp_path / '_raw_x.kml'
    raw.write_bytes(KML)
    bc.normalize_to_geojson(raw, 'kml', tmp_path / 'out.geojson')
    cmd = calls[0]
    assert cmd[cmd.index('-if') + 1] == 'KML'


def test_a_kmz_is_baked_from_its_checked_kml_with_the_kml_reader(tmp_path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(bc, '_run', lambda cmd: calls.append(cmd))
    raw = tmp_path / '_raw_x.kmz'
    raw.write_bytes(_kmz('doc.kml', KML))
    bc.normalize_to_geojson(raw, 'kmz', tmp_path / 'out.geojson')
    cmd = calls[0]
    assert cmd[cmd.index('-if') + 1] == 'KML'
    assert cmd[-1].endswith('.kml') and Path(cmd[-1]).read_bytes() == KML


def test_normalize_refuses_before_running_any_tool(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bc, '_run', lambda cmd: (_ for _ in ()).throw(AssertionError('ran ogr2ogr')))
    raw = tmp_path / '_raw_x.kml'
    raw.write_bytes(VRT)
    with pytest.raises(bc.RawFileRefused):
        bc.normalize_to_geojson(raw, 'kml', tmp_path / 'out.geojson')


# ---------- only accepted submissions are baked ------------------------------

@pytest.mark.parametrize('status', ['pending', 'rejected', None])
def test_bake_refuses_a_submission_that_is_not_accepted(tmp_path, monkeypatch, status) -> None:
    meta = {'id': 'abc', 'status': status, 'r2_key': 'community/abc/x.kml', 'format': 'kml'}
    monkeypatch.setattr(bc, 'fetch_submission', lambda sub_id, scope: dict(meta))
    monkeypatch.setattr(bc, 'r2_download', lambda *a, **k: (_ for _ in ()).throw(AssertionError('downloaded')),
                        raising=False)
    with pytest.raises(RuntimeError, match='not accepted'):
        bc.bake('abc', 'remote', object(), tmp_path, dry_run=True)


# ---------- R2: only "not found" means no object -----------------------------

class _Err(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.response = {'Error': {'Code': code}}


class _S3:
    class exceptions:  # noqa: N801
        ClientError = _Err

    def __init__(self, code: str):
        self.code = code

    def head_object(self, Bucket, Key):  # noqa: N803
        raise _Err(self.code)


@pytest.mark.parametrize('code', ['404', 'NoSuchKey', 'NotFound'])
def test_remote_md5_is_none_only_when_the_object_is_missing(code) -> None:
    assert pipeline._remote_md5(_S3(code), 'k') is None


@pytest.mark.parametrize('code', ['403', 'AccessDenied', '500', 'SlowDown', 'InternalError'])
def test_remote_md5_raises_on_any_other_error_so_a_key_is_never_overwritten(code) -> None:
    with pytest.raises(_Err):
        pipeline._remote_md5(_S3(code), 'k')


# ---------- catalog.json: atomic writes, serialised patches ------------------

def test_write_json_leaves_the_old_file_when_serialising_fails(tmp_path) -> None:
    p = tmp_path / 'catalog.json'
    pipeline.write_json(p, {'layers': [1]})
    with pytest.raises(TypeError):
        pipeline.write_json(p, {'layers': [object()]})
    assert json.loads(p.read_text()) == {'layers': [1]}
    assert [f.name for f in tmp_path.iterdir()] == ['catalog.json']   # no temp file left behind


def test_patch_json_serialises_concurrent_patches(tmp_path) -> None:
    p = tmp_path / 'catalog.json'
    pipeline.write_json(p, {'layers': []})

    def add(i: int) -> None:
        def fn(cat: dict) -> dict:
            cat['layers'].append(i)
            return cat
        pipeline.patch_json(p, fn)

    threads = [threading.Thread(target=add, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(json.loads(p.read_text())['layers']) == list(range(20))


def test_patch_json_keeps_the_house_style(tmp_path) -> None:
    p = tmp_path / 'catalog.json'
    pipeline.write_json(p, {'a': 'ñ'})
    pipeline.patch_json(p, lambda c: {**c, 'b': 1})
    assert p.read_text() == '{\n  "a": "\\u00f1",\n  "b": 1\n}\n'


def test_patch_json_leaves_the_file_alone_when_nothing_changed(tmp_path) -> None:
    p = tmp_path / 'catalog.json'
    pipeline.write_json(p, {'a': 1})
    os.utime(p, (0, 0))
    assert pipeline.patch_json(p, lambda c: c) == {'a': 1}
    assert p.stat().st_mtime == 0   # not rewritten: no churn for a re-run that changes nothing


def test_patch_json_writes_nothing_when_the_patch_fails(tmp_path) -> None:
    p = tmp_path / 'catalog.json'
    pipeline.write_json(p, {'a': 1})

    def boom(c: dict) -> dict:
        c['a'] = 2
        raise RuntimeError('half way')
    with pytest.raises(RuntimeError):
        pipeline.patch_json(p, boom)
    assert json.loads(p.read_text()) == {'a': 1}


def test_a_kmz_that_unpacks_too_large_is_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bc, '_MAX_KML_IN_KMZ', 100)
    raw = tmp_path / '_raw_x.kmz'
    raw.write_bytes(_kmz('doc.kml', KML + b' ' * 200))
    with pytest.raises(bc.RawFileRefused, match='unpacks'):
        bc.check_raw(raw, 'kmz')
