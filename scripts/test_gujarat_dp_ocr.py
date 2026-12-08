"""The per-page OCR record: cells found and read once, cached as JSON, redone only when stale.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_ocr.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('scipy')
Image = pytest.importorskip('PIL.Image')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import ocr  # noqa: E402
from test_gujarat_dp_grid import XS, YS, page  # noqa: E402


class FakeOCR:
    def __init__(self):
        self.calls = 0

    def __call__(self, paths, psm, whitelist=''):
        self.calls += 1
        return [('12' if whitelist else 'ગામ') for _ in paths]


def drawn_page(cache: Path) -> None:
    a = page([(XS, YS, set())], bold_blob=False).copy()
    a[YS[1] + 15:YS[1] + 35, XS[3] + 20:XS[3] + 200] = 0          # one written cell
    cache.mkdir(parents=True, exist_ok=True)
    Image.fromarray(a).save(cache / 'page-001.png')


def test_a_page_record_holds_its_table_cells_with_text_and_digits(tmp_path):
    drawn_page(tmp_path)
    rec = ocr.cached_page(tmp_path / 'none.pdf', 1, tmp_path, FakeOCR())
    assert rec['page'] == 1 and rec['v'] == ocr.OCR_VERSION
    (t,) = rec['tables']
    assert len(t['rows']) == 12 and len(t['cols']) == 5
    written = [c for c in t['cells'] if c['text']]
    assert [(c['r0'], c['c0'], c['text'], c['digits']) for c in written] == [(1, 3, 'ગામ', '12')]
    assert len(t['cells']) == 11 * 4


def test_a_cached_page_is_not_read_again_and_a_stale_one_is(tmp_path):
    drawn_page(tmp_path)
    fake = FakeOCR()
    ocr.cached_page(tmp_path / 'none.pdf', 1, tmp_path, fake)
    n = fake.calls
    ocr.cached_page(tmp_path / 'none.pdf', 1, tmp_path, fake)
    assert fake.calls == n
    rec_path = tmp_path / 'page-001.json'
    rec = json.loads(rec_path.read_text())
    rec['v'] = -1
    rec_path.write_text(json.dumps(rec))
    ocr.cached_page(tmp_path / 'none.pdf', 1, tmp_path, fake)
    assert fake.calls > n
    assert not list(tmp_path.glob('*.part'))
