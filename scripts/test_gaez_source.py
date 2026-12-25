"""Tests for gaez_source.py: file names, clip checks, the listing and the resumable fetch (no network).

Run: python3 -m pytest scripts/test_gaez_source.py -q -p no:cacheprovider -p no:recording
"""
import base64
import time

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('shapely')

import gaez_source as gs  # noqa: E402
import pipeline  # noqa: E402

MD5 = base64.b64encode(bytes.fromhex('0123456789abcdef' * 2)).decode()


def test_object_names_are_the_buckets():
    assert gs.object_name(gs.INDEX_30, 'RCW', 'irrigated') == (
        'DATA/GAEZ-V5/MAPSET/RES05-SXX30AS/GAEZ-V5.RES05-SXX30AS.HP0120.AGERA5.HIST.RCW.HILM.tif')
    assert gs.object_name(gs.SUITABLE_5, 'TEA', 'rainfed').endswith('GAEZ-V5.RES05-SX2.HP0120.AGERA5.HIST.TEA.HRLM.tif')


def test_grids_cover_india_and_nest():
    assert (gs.GRID_5.rows, gs.GRID_5.cols) == (384, 360)
    assert (gs.GRID_30.rows, gs.GRID_30.cols) == (3840, 3600)
    assert gs.grid_of(gs.INDEX_30) is gs.GRID_30 and gs.grid_of(gs.SUITABLE_5) is gs.GRID_5


def test_clip_name_carries_the_source_md5():
    p = gs.clip_path(gs.Path('/c'), gs.object_name(gs.INDEX_5, 'WHE', 'rainfed'), MD5)
    assert p.name == 'GAEZ-V5.RES05-SXX.HP0120.AGERA5.HIST.WHE.HRLM.01234567.tif'


class TestCheckClip:
    def raster(self, fill=0):
        return np.full((384, 360), fill, dtype='int16')

    def test_good(self):
        gs.check_clip(gs.INDEX_5, self.raster(), -9)

    @pytest.mark.parametrize('value', [-1, -10, 10001])
    def test_undocumented_value_stops(self, value):
        a = self.raster()
        a[5, 5] = value
        with pytest.raises(ValueError, match='unexpected values'):
            gs.check_clip(gs.INDEX_5, a, -9)

    def test_no_cropland_is_known_only_at_1km(self):
        a = np.zeros((3840, 3600), dtype='int16')
        a[0, 0] = gs.NO_CROPLAND
        gs.check_clip(gs.INDEX_30, a, -9)

    def test_wrong_shape_no_data_or_an_empty_window_stops(self):
        with pytest.raises(ValueError, match='clip is'):
            gs.check_clip(gs.INDEX_5, np.zeros((3, 3)), -9)
        with pytest.raises(ValueError, match='no-data'):
            gs.check_clip(gs.INDEX_5, self.raster(), None)
        with pytest.raises(ValueError, match='has no data'):
            gs.check_clip(gs.INDEX_5, self.raster(-9), -9)


class TestFetch:
    WANTED = [(gs.INDEX_5, c, 'rainfed') for c in ('RCW', 'WHE', 'MZE')]

    @pytest.fixture
    def bucket(self, monkeypatch):
        fetched = []
        monkeypatch.setattr(gs, 'list_objects', lambda v: {
            gs.object_name(v, c, 'rainfed'): {'md5': MD5, 'bytes': 1, 'updated': 'x'} for c in ('RCW', 'WHE', 'MZE')})

        def clip(folder, name, md5):
            p = gs.clip_path(folder, name, md5)
            if not p.exists():
                fetched.append(name)
                p.write_bytes(b'x')
            return p
        monkeypatch.setattr(gs, 'fetch_clip', clip)
        return fetched

    def test_second_run_fetches_nothing(self, bucket, tmp_path):
        first = gs.fetch_all(tmp_path, self.WANTED, 5, workers=1)
        assert len(bucket) == 3
        assert gs.fetch_all(tmp_path, self.WANTED, 5, workers=1) == first
        assert len(bucket) == 3

    def test_time_limit_stops_and_a_rerun_continues(self, bucket, tmp_path):
        with pytest.raises(pipeline.OutOfTime):
            gs.fetch_all(tmp_path, self.WANTED, -1, workers=1)
        assert not bucket
        assert len(gs.fetch_all(tmp_path, self.WANTED, 5, workers=1)) == 3

    def test_a_failed_clip_drops_the_ones_still_waiting(self, bucket, tmp_path, monkeypatch):
        tried = []

        def broken(_folder, name, _md5):
            tried.append(name)
            time.sleep(0.005)  # a real clip takes a while: without this the queue can be empty before it is dropped
            raise ValueError('bad clip')
        monkeypatch.setattr(gs, 'fetch_clip', broken)
        with pytest.raises(ValueError, match='bad clip'):
            gs.fetch_all(tmp_path, self.WANTED * 200, 5, workers=1)
        assert len(tried) < 300

    def test_file_missing_from_the_bucket_stops(self, bucket, tmp_path):
        with pytest.raises(SystemExit, match='not in the bucket'):
            gs.fetch_all(tmp_path, [(gs.INDEX_5, 'XXX', 'rainfed')], 5)

    def test_listing_follows_pages_and_keeps_tifs(self, monkeypatch):
        pages = [{'items': [{'name': 'a.tif', 'md5Hash': MD5, 'size': '5', 'updated': 'u'},
                            {'name': 'a.json', 'md5Hash': MD5, 'size': '1', 'updated': 'u'}], 'nextPageToken': 't'},
                 {'items': [{'name': 'b.tif', 'md5Hash': MD5, 'size': '6', 'updated': 'u'}]}]
        urls = []
        monkeypatch.setattr(pipeline, 'get_json', lambda url: (urls.append(url), pages[len(urls) - 1])[1])
        assert list(gs.list_objects(gs.INDEX_5)) == ['a.tif', 'b.tif']
        assert 'pageToken=t' in urls[1]
