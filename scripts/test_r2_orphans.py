"""r2_orphans: which uploaded files nothing points at, and which rows point at nothing. Report only."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import r2_orphans as ro  # noqa: E402

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
OLD = (NOW - timedelta(days=30)).isoformat()
NEW = (NOW - timedelta(days=2)).isoformat()


def obj(key: str, at: str = OLD, size: int = 10) -> dict:
    return {'key': key, 'size': size, 'last_modified': at}


def report(objects, subs=(), pubs=(), photos=(), referenced=()):
    d1 = {'submissions': list(subs), 'publications': list(pubs), 'photos': list(photos)}
    return ro.compare(objects, d1, set(referenced), NOW, min_age_days=7)


def test_a_submission_file_a_baked_file_and_a_photo_with_rows_are_not_orphans() -> None:
    r = report(
        [obj('community/abc/roads.geojson'), obj('community/abc/abc.1a2b3c4d.parquet'),
         obj('collect/m1/photos/ph_1.jpg')],
        subs=[{'id': 'abc', 'r2_key': 'community/abc/roads.geojson', 'created_at': OLD}],
        photos=[{'id': 'ph_1', 'r2_key': 'collect/m1/photos/ph_1.jpg', 'created_at': OLD}],
        referenced={'community/abc/abc.1a2b3c4d.parquet'})
    assert r.orphans == [] and r.missing == []


def test_a_published_maps_contributors_file_belongs_to_its_publication() -> None:
    r = report([obj('community/s1/s1.geojson'), obj('community/s1/contributors.json')],
               subs=[{'id': 's1', 'r2_key': 'community/s1/s1.geojson', 'created_at': OLD}],
               pubs=[{'submission_id': 's1', 'r2_key': 'community/s1/s1.geojson'}])
    assert r.orphans == []


def test_a_contributors_file_beside_a_publication_in_its_random_folder_is_not_an_orphan() -> None:
    folder = 'community/s1/aB3_dE6-gH9jK2mN5pQ8sT'
    r = report([obj(f'{folder}/s1.geojson'), obj(f'{folder}/contributors.json')],
               subs=[{'id': 's1', 'r2_key': f'{folder}/s1.geojson', 'created_at': OLD}],
               pubs=[{'submission_id': 's1', 'r2_key': f'{folder}/s1.geojson'}])
    assert r.orphans == [] and r.checked == 2


def test_files_with_no_row_and_unreferenced_files_are_orphans_with_why() -> None:
    r = report([obj('community/gone/x.geojson', size=99), obj('community/abc/abc.00000000.parquet'),
                obj('community/abc/contributors.json'), obj('collect/m1/photos/ph_9.jpg')],
               subs=[{'id': 'abc', 'r2_key': 'community/abc/roads.geojson', 'created_at': OLD}])
    by_key = {o['key']: o for o in r.orphans}
    assert by_key['community/gone/x.geojson'] == {
        'key': 'community/gone/x.geojson', 'size': 99, 'last_modified': OLD, 'why': 'no submission row'}
    assert by_key['community/abc/abc.00000000.parquet']['why'] == 'not referenced (an older bake?)'
    assert by_key['community/abc/contributors.json']['why'] == 'not referenced (an older bake?)'
    assert by_key['collect/m1/photos/ph_9.jpg']['why'] == 'no photo row'


def test_recent_files_are_not_reported_yet() -> None:
    assert report([obj('community/gone/x.geojson', at=NEW)]).orphans == []
    assert report([obj('community/gone/x.geojson', at=NEW)]).young == 1


def test_rows_whose_file_is_missing_are_reported() -> None:
    r = report([], subs=[{'id': 'abc', 'r2_key': 'community/abc/roads.geojson', 'created_at': OLD}],
               pubs=[{'submission_id': 'abc', 'r2_key': 'community/abc/roads.geojson'}],
               photos=[{'id': 'ph_2', 'r2_key': 'collect/m1/photos/ph_2.jpg', 'created_at': NEW}],
               referenced={'community/abc/abc.1a2b3c4d.parquet'})
    assert [(m['table'], m['id'], m['key']) for m in r.missing] == [
        ('catalog', 'c_abc', 'community/abc/abc.1a2b3c4d.parquet'),
        ('collect_photos', 'ph_2', 'collect/m1/photos/ph_2.jpg'),
        ('publications', 'abc', 'community/abc/roads.geojson'),
        ('submissions', 'abc', 'community/abc/roads.geojson'),
    ]


def test_objects_outside_the_upload_prefixes_are_ignored() -> None:
    r = report([obj('admin/states/x.parquet'), obj('collect/m1/export.csv')])
    assert r.orphans == [] and r.missing == []


class FakeS3:
    """list_objects_v2 over `keys`, two per page; fails once after `fail_after` pages when set."""

    def __init__(self, keys: list[str], fail_after: int | None = None):
        self.keys, self.fail_after, self.calls = sorted(keys), fail_after, 0

    def list_objects_v2(self, Bucket: str, Prefix: str, ContinuationToken: str | None = None, **_) -> dict:
        if self.fail_after is not None and self.calls >= self.fail_after:
            self.fail_after = None
            raise ConnectionError('dropped')
        self.calls += 1
        mine = [k for k in self.keys if k.startswith(Prefix)]
        start = int(ContinuationToken or 0)
        page = mine[start:start + 2]
        out = {'Contents': [{'Key': k, 'Size': 1, 'LastModified': NOW} for k in page]}
        if start + 2 < len(mine):
            out['NextContinuationToken'] = str(start + 2)
        return out


def test_the_listing_is_cached_page_by_page_and_resumes_where_it_stopped(tmp_path) -> None:
    keys = [f'community/s{i}/f.geojson' for i in range(7)]
    s3 = FakeS3(keys, fail_after=2)
    with pytest.raises(ConnectionError):
        ro.list_prefix(s3, 'community/', tmp_path / 'community.json.gz')
    assert s3.calls == 2   # two pages saved before the drop
    got = ro.list_prefix(s3, 'community/', tmp_path / 'community.json.gz')
    assert [o['key'] for o in got] == keys
    assert s3.calls == 4   # resumed at page three, not from the start
    again = ro.list_prefix(s3, 'community/', tmp_path / 'community.json.gz')
    assert again == got and s3.calls == 4   # a finished listing is not asked again


def test_d1_answers_are_cached(tmp_path) -> None:
    asked = []

    def query(sql: str) -> list[dict]:
        asked.append(sql)
        return [{'id': 'x'}]

    first = ro.load_d1(query, tmp_path)
    assert ro.load_d1(query, tmp_path) == first
    assert len(asked) == 3   # submissions, publications, photos: once each
    assert all(sql.lstrip().upper().startswith('SELECT') for sql in asked)
