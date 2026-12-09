"""One order page to a cached record: render (pdftoppm), straighten, find the ruled tables, OCR every written
cell twice (Gujarati text, and digits only) plus the page's own text. The record is JSON, written once per page
(atomically), so a stopped run redoes only the pages it had not finished."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

WIDTH = 1819                    # px: an A4 page at 220 dpi, what the line finder's sizes are tuned for
OCR_VERSION = 4                 # bump to redo every cached page after a change to what a record holds
DIGITS = '૦૧૨૩૪૫૬૭૮૯0123456789'
ABOVE_PX = 260                  # px above a table read as its caption (taluka name, annexure title)


def tesseract_batch(paths: list[Path], psm: int, whitelist: str = '', lang: str = 'guj') -> list[str]:
    """OCR many images in one tesseract run (a list file); one text per image, in order."""
    if not paths:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        lst = Path(tmp) / 'list.txt'
        lst.write_text(''.join(f'{p}\n' for p in paths))
        cmd = ['tesseract', str(lst), '-', '-l', lang, '--psm', str(psm)]
        if whitelist:
            cmd += ['-c', f'tessedit_char_whitelist={whitelist}']
        out = subprocess.run(cmd, capture_output=True, timeout=900).stdout.decode()
    texts = out.split('\f')
    if len(texts) < len(paths):           # never seen, but never misalign cells with texts
        return [tesseract_one(p, psm, whitelist, lang) for p in paths]
    return [' '.join(t.split()) for t in texts[:len(paths)]]


def tesseract_one(path: Path, psm: int, whitelist: str = '', lang: str = 'guj') -> str:
    cmd = ['tesseract', str(path), '-', '-l', lang, '--psm', str(psm)]
    if whitelist:
        cmd += ['-c', f'tessedit_char_whitelist={whitelist}']
    return ' '.join(subprocess.run(cmd, capture_output=True, timeout=300).stdout.decode().split())


def render(pdf: Path, page: int, out: Path) -> Path:
    """The page as a grey PNG WIDTH px wide (cached)."""
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        prefix = out.with_name(out.stem + '.part')
        subprocess.run(['pdftoppm', '-f', str(page), '-l', str(page), '-gray', '-png', '-singlefile',
                        '-scale-to-x', str(WIDTH), '-scale-to-y', '-1', str(pdf), str(prefix)],
                       check=True, capture_output=True, timeout=300)
        os.replace(prefix.with_suffix('.part.png'), out)
    return out


def page_count(pdf: Path) -> int:
    out = subprocess.run(['pdfinfo', str(pdf)], capture_output=True, check=True, timeout=60).stdout.decode()
    return int(next(line.split()[-1] for line in out.splitlines() if line.startswith('Pages:')))


def read_page(png: Path, batch: Callable = tesseract_batch) -> dict:
    """The record of one rendered page (see the module doc)."""
    import numpy as np
    from PIL import Image
    from . import grid

    a = np.asarray(Image.open(png).convert('L'))
    a, angle = grid.deskew(a)
    clean = grid.erase_lines(a)
    tables = grid.find_tables(a)
    h, w = a.shape
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        jobs = []                         # (table index, cell, path, tall)
        for ti, t in enumerate(tables):
            heights = sorted(b - a_ for a_, b in zip(t.rows, t.rows[1:]))
            row_h = heights[len(heights) // 2] if heights else 50
            for c in grid.cells(t):
                box = c.box(t)
                if not grid.has_ink(clean, box):
                    jobs.append((ti, c, None, False))
                    continue
                p = tmpd / f't{ti}_{c.r0}_{c.c0}.png'
                grid.crop(clean, box).save(p)
                jobs.append((ti, c, p, box[3] - box[1] > 1.6 * row_h))
        texts: dict[tuple, dict] = {}
        for tall in (False, True):
            todo = [j for j in jobs if j[2] is not None and j[3] == tall]
            psm = 6 if tall else 7
            txt = batch([j[2] for j in todo], psm)
            dig = batch([j[2] for j in todo], psm, DIGITS)
            for j, t_, d_ in zip(todo, txt, dig):
                texts[(j[0], j[1].r0, j[1].c0)] = {'text': t_, 'digits': d_}
        bands, prev = [], 0
        for t in tables:
            top = max(prev, t.y0 - ABOVE_PX)
            p = tmpd / f'above{len(bands)}.png'
            if t.y0 - top > 20:
                grid.crop(clean, (0, top, w, t.y0), pad=0).save(p)
                bands.append(p)
            else:
                bands.append(None)
            prev = t.y1
        above = batch([p for p in bands if p is not None], 6)
        it = iter(above)
        above_text = [next(it) if p is not None else '' for p in bands]
        page_png = tmpd / 'page.png'
        Image.fromarray(clean).save(page_png)
        page_text = batch([page_png], 3)[0]
    out_tables = []
    for ti, t in enumerate(tables):
        cells = []
        for j in jobs:
            if j[0] != ti:
                continue
            c = j[1]
            tx = texts.get((ti, c.r0, c.c0), {'text': '', 'digits': ''})
            cells.append({'r0': c.r0, 'r1': c.r1, 'c0': c.c0, 'c1': c.c1, **tx})
        out_tables.append({'rows': t.rows, 'cols': t.cols, 'above': above_text[ti], 'cells': cells})
    return {'v': OCR_VERSION, 'size': [w, h], 'angle': round(angle, 3), 'text': page_text, 'tables': out_tables}


def is_current(rec_path: Path) -> bool:
    """A page record made by this version of the reader (an older one is read again)."""
    try:
        return json.loads(rec_path.read_text()).get('v') == OCR_VERSION
    except (OSError, ValueError):
        return False


def cached_page(pdf: Path, page: int, cache: Path, batch: Callable = tesseract_batch) -> dict:
    """The page's record from cache/page-NNN.json, made (and saved at once) when missing or stale."""
    rec_path = cache / f'page-{page:03d}.json'
    if is_current(rec_path):
        return json.loads(rec_path.read_text())
    png = render(pdf, page, cache / f'page-{page:03d}.png')
    rec = {'page': page, **read_page(png, batch)}
    part = rec_path.with_suffix('.json.part')
    part.write_text(json.dumps(rec, ensure_ascii=False))
    os.replace(part, rec_path)
    return rec
