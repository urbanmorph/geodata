"""bake_gujarat_dp ocr: the OCR records (hours of work) are kept on R2 while the step runs, so a killed or moved
run continues. Restored before the step looks for pages to read, saved on exit (a failure included), renders left
local. No OCR runs here: page reading is faked, and R2 is a dict (test_pipeline.FakeBucket).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_gujarat_dp_ocr_cache.py -q
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_gujarat_dp as g  # noqa: E402
import pipeline  # noqa: E402
from gujarat_dp import ocr  # noqa: E402
from test_pipeline import FakeBucket  # noqa: E402

PREFIX = 'cache/gujarat_dp/pass1/amreli/cache'


def _record(page: int) -> bytes:
    return json.dumps({'page': page, 'v': ocr.OCR_VERSION, 'tables': []}).encode()


@pytest.fixture
def run(monkeypatch, tmp_path):
    """step_ocr over a 3-page order, threads instead of processes, R2 credentials set and R2 a FakeBucket.
    Returns (bucket, pages read)."""
    s3, read = FakeBucket(), []
    monkeypatch.setattr(g, 'PASS', tmp_path / 'pass1')
    monkeypatch.setattr(g, 'ProcessPoolExecutor', ThreadPoolExecutor)
    monkeypatch.setattr(ocr, 'page_count', lambda pdf: 3)
    for k in pipeline.R2_ENV:
        monkeypatch.setenv(k, 'x')
    monkeypatch.setattr(pipeline, 'r2_client', lambda **kw: s3)

    def fake_page(pdf, page, cache, batch=None):
        if page == 3 and getattr(fake_page, 'fail', False):
            raise RuntimeError('tesseract died')
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f'page-{page:03d}.png').write_bytes(b'render')
        (cache / f'page-{page:03d}.json').write_bytes(_record(page))
        read.append(page)
        return json.loads(_record(page))
    monkeypatch.setattr(ocr, 'cached_page', fake_page)
    return s3, read, fake_page


def test_pages_on_r2_are_restored_and_not_read_again(run):
    s3, read, _ = run
    s3.objects[f'{PREFIX}/page-001.json'] = _record(1)
    s3.objects[f'{PREFIX}/page-002.json'] = _record(2)
    g.step_ocr(['amreli'], workers=2)
    assert read == [3]
    assert sorted(s3.objects) == [f'{PREFIX}/page-00{p}.json' for p in (1, 2, 3)]   # no renders on R2


def test_a_failed_run_still_saves_the_pages_it_read(run):
    s3, read, fake_page = run
    fake_page.fail = True
    with pytest.raises(RuntimeError, match='tesseract died'):
        g.step_ocr(['amreli'], workers=1)
    assert sorted(s3.objects) == [f'{PREFIX}/page-001.json', f'{PREFIX}/page-002.json']


def test_a_second_run_reads_and_sends_nothing(run):
    s3, read, _ = run
    g.step_ocr(['amreli'], workers=2)
    sent = dict(s3.objects)
    read.clear()
    g.step_ocr(['amreli'], workers=2)
    assert read == [] and s3.objects == sent


def test_without_r2_credentials_the_cache_is_local_only(run, monkeypatch):
    s3, read, _ = run
    for k in pipeline.R2_ENV:
        monkeypatch.delenv(k)
    g.step_ocr(['amreli'], workers=2)
    assert sorted(read) == [1, 2, 3] and s3.objects == {}


def test_the_older_orders_ocr_is_backed_up_under_its_own_prefix(monkeypatch):
    from gujarat_dp import older
    seen = []
    monkeypatch.setattr(g, 'ocr_backup', lambda prefix: seen.append(prefix) or _Noop())
    monkeypatch.setattr(older, 'ocr_all', lambda *a, **k: seen.append('ocr'))
    g.older_main('older-ocr', list(g.OLDER)[:1], 1, None)
    assert seen == ['gujarat_dp/older/pass1', 'ocr']


class _Noop:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
