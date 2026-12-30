"""Tests for scripts/moderate_submission.py.

A submission is accepted only when it is complete: its file is in R2 at the
recorded size and its admin token exists. The June 2026 orphan (no admin
token) was accepted because `accept` only flipped the status; the Oct 2026
orphan had no file at all.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_moderate_submission.py -q
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import moderate_submission as m  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_wrangler_probe():
    m.wrangler_bin.cache_clear()  # cached per process; tests swap subprocess.run
    yield
    m.wrangler_bin.cache_clear()


ROW = {'id': 'abc', 'name': 'Wards', 'status': 'pending', 'bytes': 1000, 'r2_key': 'community/abc/w.geojson'}


# ── integrity rules ───────────────────────────────────────────────────────

def test_complete_submission_has_no_problems():
    assert m.integrity_problems(ROW, stored_size=1000, admin_tokens=1) == []


def test_missing_file_is_a_problem():
    assert m.integrity_problems(ROW, stored_size=None, admin_tokens=1) == [
        'file missing in R2 (community/abc/w.geojson)']


def test_wrong_size_is_a_problem():
    assert m.integrity_problems(ROW, stored_size=999, admin_tokens=1) == [
        'file in R2 is 999 bytes, expected 1000']


def test_missing_admin_token_is_a_problem():
    assert m.integrity_problems(ROW, stored_size=1000, admin_tokens=0) == [
        'no admin token, so the owner cannot manage it']


# ── accept / reject ───────────────────────────────────────────────────────

@pytest.fixture
def fake_d1(monkeypatch):
    class Calls(list):
        """The SQL run, plus knobs: admin tokens, and whether the status moved meanwhile."""
        tokens = 1
        lost = False
        status_now = 'rejected'
    calls = Calls()

    def d1(sql: str):
        calls.append(sql)
        if sql.startswith('SELECT') and 'FROM submissions' in sql:
            reread = any(c.startswith('UPDATE') for c in calls)  # after a lost update: what it is now
            return [dict(ROW, status=calls.status_now if reread else ROW['status'])]
        if 'FROM submission_tokens' in sql:
            return [{'submission_id': 'abc', 'n': calls.tokens}]
        if sql.startswith('UPDATE'):  # RETURNING: the row it changed, none if the status moved meanwhile
            return [] if calls.lost else [{'id': 'abc'}]
        return []
    monkeypatch.setattr(m, 'd1', d1)
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    monkeypatch.setattr(m, 'hide_file', lambda row: calls.append(f"hide {row['id']} {row['status']}"))
    return calls


def test_accept_refuses_an_incomplete_submission_and_changes_nothing(fake_d1, monkeypatch):
    monkeypatch.setattr(m, 'r2_size', lambda key: None)
    with pytest.raises(SystemExit, match='file missing in R2'):
        m.set_status('abc', 'accepted')
    assert not any(sql.startswith('UPDATE') for sql in fake_d1)


def test_accept_goes_ahead_when_complete(fake_d1, monkeypatch):
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    m.set_status('abc', 'accepted')
    assert any(sql.startswith("UPDATE submissions SET status='accepted'") for sql in fake_d1)


def test_accept_records_when(fake_d1, monkeypatch):
    # The hourly CI gate rebuilds the site after an accept by looking for recent accepted_at (the
    # created_at it used never matched: submissions are created pending, accepted later).
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    m.set_status('abc', 'accepted')
    update = next(sql for sql in fake_d1 if sql.startswith('UPDATE'))
    assert "accepted_at=datetime('now')" in update


def test_reject_sets_no_accepted_at(fake_d1):
    m.set_status('abc', 'rejected')
    update = next(sql for sql in fake_d1 if sql.startswith('UPDATE'))
    assert 'accepted_at' not in update


def test_reject_hides_the_file_after_the_status_and_accept_does_not(fake_d1, monkeypatch):
    m.set_status('abc', 'rejected')
    assert fake_d1[-1] == 'hide abc rejected'
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    fake_d1.clear()
    m.set_status('abc', 'accepted')
    assert not any(c.startswith('hide') for c in fake_d1)


def test_reject_records_the_reason(fake_d1):
    m.set_status('abc', 'rejected', reason="upload failed; file was not stored (contributor's error)")
    update = next(sql for sql in fake_d1 if sql.startswith('UPDATE'))
    assert "rejection_reason='upload failed; file was not stored (contributor''s error)'" in update


def test_status_change_is_conditional_on_the_status_just_read(fake_d1, monkeypatch):
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    m.set_status('abc', 'accepted')
    update = next(sql for sql in fake_d1 if sql.startswith('UPDATE'))
    assert update.endswith("WHERE id='abc' AND status='pending' RETURNING id")


# ── a rejected file loses its public address ──────────────────────────────

class FakeS3:
    def __init__(self, *keys, short=False):
        self.objects, self.calls, self.short = {k: 1000 for k in keys}, [], short

    def copy_object(self, Bucket, Key, CopySource, **kw):
        self.calls.append(('copy', CopySource['Key'], Key))
        self.objects[Key] = 1 if self.short else self.objects[CopySource['Key']]

    class exceptions:
        ClientError = ClientError

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({'Error': {'Code': '404'}, 'ResponseMetadata': {'HTTPStatusCode': 404}}, 'HeadObject')
        return {'ContentLength': self.objects[Key]}

    def delete_object(self, Bucket, Key):
        self.calls.append(('delete', Key))
        self.objects.pop(Key, None)


def hide(monkeypatch, s3, row, lost=False, linked=()):
    sql = []
    monkeypatch.setattr(m, 'linked_keys', lambda: set(linked))
    monkeypatch.setattr(m, '_s3', lambda: s3)
    monkeypatch.setattr(m, 'd1', lambda q: sql.append(q) or ([] if lost else [{'id': 'abc'}]))
    return m.hide_file(row), sql


def test_reject_moves_the_file_to_a_random_address(monkeypatch):
    old = 'community/abc/my wards.geojson'
    s3 = FakeS3(old)
    new, sql = hide(monkeypatch, s3, dict(ROW, status='rejected', r2_key=old))
    assert re.fullmatch(r'community/abc/[\w-]{22}/my wards\.geojson', new)
    assert list(s3.objects) == [new]                       # the file is kept, only its address changes
    assert [c[0] for c in s3.calls] == ['copy', 'delete']  # deleted only after the copy and the row
    assert f"r2_key='{new}'" in sql[0] and f"r2_key='{old}'" in sql[0] and "status='rejected'" in sql[0]


def test_a_published_maps_contributors_file_moves_with_it(monkeypatch):
    s3 = FakeS3('community/abc/abc.geojson', 'community/abc/contributors.json')
    new, sql = hide(monkeypatch, s3, dict(ROW, status='rejected', r2_key='community/abc/abc.geojson'))
    folder = new.rsplit('/', 1)[0]
    assert sorted(s3.objects) == [f'{folder}/abc.geojson', f'{folder}/contributors.json']
    assert sql[1].startswith('UPDATE publications') and f"r2_key='{new}'" in sql[1]


def test_a_file_the_site_or_a_release_links_to_is_never_moved(monkeypatch):
    s3 = FakeS3(ROW['r2_key'])
    with pytest.raises(SystemExit, match='links to it'):
        hide(monkeypatch, s3, dict(ROW, status='rejected'), linked=[ROW['r2_key']])
    assert s3.calls == [] and list(s3.objects) == [ROW['r2_key']]


def test_linked_keys_reads_the_real_catalog_and_releases():
    keys = m.linked_keys()
    assert len(keys) > 100 and not any(k.startswith('http') for k in keys)


def test_an_old_copy_that_cannot_be_deleted_is_named(monkeypatch):
    s3 = FakeS3(ROW['r2_key'])
    monkeypatch.setattr(s3, 'delete_object', lambda **kw: (_ for _ in ()).throw(OSError('offline')))
    with pytest.raises(SystemExit, match='still opens'):
        hide(monkeypatch, s3, dict(ROW, status='rejected'))


def test_a_rejected_submission_with_no_file_changes_nothing(monkeypatch, capsys):
    s3 = FakeS3()
    new, sql = hide(monkeypatch, s3, dict(ROW, status='rejected'))
    assert new is None and sql == [] and s3.calls == []
    assert 'nothing to hide' in capsys.readouterr().out


def test_a_waiting_file_already_at_a_random_address_stays_put(fake_d1, monkeypatch):
    monkeypatch.setitem(ROW, 'r2_key', 'community/abc/aB3_dE6-gH9jK2mN5pQ8sT/w.geojson')
    m.set_status('abc', 'rejected')
    assert not any(c.startswith('hide') for c in fake_d1)


def test_rejecting_again_after_a_failed_move_moves_the_file(fake_d1, monkeypatch):
    monkeypatch.setitem(ROW, 'r2_key', 'community/abc/aB3_dE6-gH9jK2mN5pQ8sT/w.geojson')
    monkeypatch.setitem(ROW, 'status', 'rejected')   # was live; the first reject stopped before the move
    m.set_status('abc', 'rejected')
    assert fake_d1[-1] == 'hide abc rejected'


def test_reject_changes_nothing_when_storage_cannot_be_reached(fake_d1, monkeypatch):
    monkeypatch.setattr(m, 'r2_size', lambda key: (_ for _ in ()).throw(KeyError('CLOUDFLARE_ACCOUNT_ID')))
    with pytest.raises(SystemExit, match='Nothing was changed'):
        m.set_status('abc', 'rejected')
    assert not any('UPDATE' in c or c.startswith('hide') for c in fake_d1)


def test_the_publication_follows_the_file_even_after_an_earlier_half_move(monkeypatch):
    s3 = FakeS3('community/abc/aB3_dE6-gH9jK2mN5pQ8sT/abc.geojson')
    _, sql = hide(monkeypatch, s3, dict(ROW, status='rejected', r2_key='community/abc/aB3_dE6-gH9jK2mN5pQ8sT/abc.geojson'))
    assert sql[1].endswith("WHERE submission_id='abc'")   # not by the old key, which it may no longer hold


def test_an_accepted_submission_is_never_moved(monkeypatch):
    s3 = FakeS3(ROW['r2_key'])
    with pytest.raises(SystemExit, match='not rejected'):
        hide(monkeypatch, s3, dict(ROW, status='accepted'))
    assert s3.calls == []


def test_a_bad_copy_leaves_the_original_and_the_row(monkeypatch):
    s3 = FakeS3(ROW['r2_key'], short=True)
    with pytest.raises(SystemExit, match='was not moved'):
        hide(monkeypatch, s3, dict(ROW, status='rejected'))
    assert list(s3.objects) == [ROW['r2_key']]


def test_a_row_changed_meanwhile_keeps_the_original_file(monkeypatch):
    s3 = FakeS3(ROW['r2_key'])
    with pytest.raises(SystemExit, match='was not moved'):
        hide(monkeypatch, s3, dict(ROW, status='rejected'), lost=True)
    assert list(s3.objects) == [ROW['r2_key']]


@pytest.mark.parametrize('status', ['accepted', 'rejected'])
def test_a_status_moved_meanwhile_fails_loudly(fake_d1, monkeypatch, capsys, status):
    # Two maintainers at once: the second must not report a change it did not make.
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    fake_d1.lost = True
    with pytest.raises(SystemExit) as e:
        m.set_status('abc', status)
    assert e.value.code not in (0, None)
    assert 'abc was not changed' in str(e.value)
    assert 'pending' in str(e.value)
    assert '✓' not in capsys.readouterr().out


def test_a_submission_deleted_meanwhile_fails_loudly(monkeypatch, capsys):
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    reads = []

    def d1(sql):
        if sql.startswith('SELECT') and 'FROM submissions' in sql:
            reads.append(sql)
            return [dict(ROW)] if len(reads) == 1 else []
        return []
    monkeypatch.setattr(m, 'd1', d1)
    with pytest.raises(SystemExit, match='abc was not changed: it no longer exists'):
        m.set_status('abc', 'rejected')


def test_show_gives_the_maintainer_the_contact_email(fake_d1, capsys):
    m.show('abc')
    assert 'contact_email' in next(sql for sql in fake_d1 if sql.startswith('SELECT'))


# ── wrangler lookup ───────────────────────────────────────────────────────

def test_wrangler_used_only_when_it_actually_runs(monkeypatch):
    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout='4.1.0', stderr='')
    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.wrangler_bin() == ['wrangler']


def test_broken_wrangler_shim_falls_back_to_npx(monkeypatch):
    def run(cmd, **kw):  # mise: "wrangler is not a valid shim" exits non-zero
        return subprocess.CompletedProcess(cmd, 1, stdout='', stderr='mise ERROR wrangler is not a valid shim')
    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.wrangler_bin() == ['npx', '--yes', 'wrangler@4']


def test_missing_wrangler_falls_back_to_npx(monkeypatch):
    def run(cmd, **kw):
        raise FileNotFoundError(cmd[0])
    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.wrangler_bin() == ['npx', '--yes', 'wrangler@4']


# ── no needless work ──────────────────────────────────────────────────────

def test_wrangler_probe_runs_once_per_process(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout='4.1.0', stderr='')
    m.wrangler_bin.cache_clear()
    monkeypatch.setattr(m.subprocess, 'run', run)
    for _ in range(3):
        m.wrangler_bin()
    assert len(calls) == 1
    m.wrangler_bin.cache_clear()


def test_check_counts_admin_tokens_in_one_query(monkeypatch, capsys):
    queries = []
    rows = [dict(ROW, id=f's{i}', r2_key=f'community/s{i}/f.geojson') for i in range(5)]

    def d1(sql):
        queries.append(sql)
        if 'FROM submission_tokens' in sql:
            return [{'submission_id': 's0', 'n': 1}, {'submission_id': 's1', 'n': 1}]
        return rows
    monkeypatch.setattr(m, 'd1', d1)
    monkeypatch.setattr(m, 'r2_size', lambda key: 1000)
    m.check_all()
    assert sum('submission_tokens' in q for q in queries) == 1
    assert '5 submissions checked, 3 incomplete.' in capsys.readouterr().out


@pytest.mark.parametrize('came_from', ['challenge', None])
def test_the_review_list_says_when_one_came_from_the_challenge_page(monkeypatch, capsys, came_from):
    sql = []
    row = {'id': 'abc', 'name': 'Wells', 'category': 'water', 'feature_count': 1, 'is_original': 0, 'source_url': '',
           'bytes': 10, 'r2_key': 'k', 'day': '2026-12-30', 'came_from': came_from}
    monkeypatch.setattr(m, 'd1', lambda q: sql.append(q) or [row])
    monkeypatch.setattr(m, 'admin_token_counts', lambda ids: {'abc': 1})
    monkeypatch.setattr(m, 'r2_size', lambda key: 10)
    m.list_pending()
    assert ('came from: the challenge page' in capsys.readouterr().out) == bool(came_from)
    assert 'came_from' in sql[0] and 'collections' in sql[0]   # a published collect map: its own mark
