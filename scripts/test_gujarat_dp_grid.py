"""The ruled-table finder for scanned order pages, on drawn pages: lines, skew, merged cells, two tables a page.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_grid.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('scipy')
Image = pytest.importorskip('PIL.Image')
ImageDraw = pytest.importorskip('PIL.ImageDraw')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import grid  # noqa: E402

W, H = 1819, 2573


def page(tables, bold_blob=True, angle=0.0):
    """A white page with ruled tables: each (x_lines, y_lines, missing) where missing lists the horizontal line
    pieces left out as (row line index, column index), which merges the cell above with the one below."""
    im = Image.new('L', (W, H), 255)
    d = ImageDraw.Draw(im)
    for xs, ys, missing in tables:
        for i, y in enumerate(ys):
            for j in range(len(xs) - 1):
                if (i, j) not in missing:
                    d.line([(xs[j], y), (xs[j + 1], y)], fill=150, width=3)
        for x in xs:
            d.line([(x, ys[0]), (x, ys[-1])], fill=150, width=3)
    if bold_blob:            # a bold word: long and dark, but thick, so not a ruled line
        d.rectangle([300, 100, 700, 125], fill=0)
    if angle:
        im = im.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    return np.asarray(im)


XS = [200, 330, 730, 900, 1690]
YS = [300 + 55 * i for i in range(12)]


def test_finds_one_table_with_its_rows_and_columns():
    tables = grid.find_tables(page([(XS, YS, set())]))
    assert len(tables) == 1
    t = tables[0]
    assert len(t.rows) == 12 and len(t.cols) == 5
    assert all(abs(a - b) <= 3 for a, b in zip(t.cols, XS))
    assert all(abs(a - b) <= 3 for a, b in zip(t.rows, YS))


def test_a_missing_row_line_in_one_column_merges_those_cells():
    t = grid.find_tables(page([(XS, YS, {(2, 0), (3, 0), (2, 1), (3, 1)})]))[0]
    cells = grid.cells(t)
    merged = [c for c in cells if c.c0 == 0 and c.r1 > c.r0]
    assert [(c.r0, c.r1) for c in merged] == [(1, 3)]
    assert len([c for c in cells if c.c0 == 1 and c.r0 == 1 and c.r1 == 3]) == 1
    assert len([c for c in cells if c.c0 == 3]) == 11          # the village column keeps every row


def test_two_tables_on_a_page_stay_apart():
    second = [300 + 55 * i + 900 for i in range(6)]
    tables = grid.find_tables(page([(XS, YS, set()), (XS, second, set())]))
    assert [len(t.rows) for t in tables] == [12, 6]
    assert tables[0].y1 < tables[1].y0


def test_a_skewed_scan_is_straightened():
    a = page([(XS, YS, set())], angle=0.4)
    b, angle = grid.deskew(a)
    assert abs(abs(angle) - 0.4) < 0.1
    t = grid.find_tables(b)[0]
    assert len(t.rows) == 12 and len(t.cols) == 5


def test_a_page_without_a_table_has_none():
    assert grid.find_tables(page([], bold_blob=True)) == []


def test_ink_tells_an_empty_cell_from_a_written_one():
    a = page([(XS, YS, set())], bold_blob=False).copy()
    a[YS[1] + 15:YS[1] + 35, XS[3] + 20:XS[3] + 200] = 0
    t = grid.find_tables(a)[0]
    clean = grid.erase_lines(a)
    cells = {(c.r0, c.c0): c for c in grid.cells(t)}
    assert grid.has_ink(clean, cells[(1, 3)].box(t))
    assert not grid.has_ink(clean, cells[(2, 3)].box(t))


def test_scan_streaks_and_specks_are_wiped_but_faint_words_and_dark_strokes_stay():
    a = np.full((H, W), 255, np.uint8)
    a[50:150, 100:102] = 190                    # a streak: thin and light
    a[200:205, 300:304] = 185                   # a light speck
    a[60:90, 300:340] = 170                     # a faint word, light all through but large
    a[60:90, 400:403] = 60                      # a dark thin stroke (the aa sign) stays
    out = grid.erase_lines(a)
    assert (out[50:150, 100:102] == 255).all()
    assert (out[200:205, 300:304] == 255).all()
    assert out[60:90, 300:340].max() == 170
    assert out[60:90, 400:403].max() == 60
