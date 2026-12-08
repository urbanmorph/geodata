"""Ruled tables on a scanned page: straighten the scan, find the ruled lines, group them into tables and the
tables into cells (merged cells too: a cell whose border is not drawn spans the rows or columns it joins).

Ruled lines are found by morphology: dark pixels that survive an opening with a long thin bar, kept only when
the component is thin (a bold word is long and dark too, but thick)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

DARK = 200            # grey level below which a pixel is ink (the ruled lines are light grey on some scans)
MAX_THICK = 12        # px: a ruled line is at most this thick on a 1819 px wide page
CLUSTER = 12          # px: line pieces this close are one line
COVER = 0.5           # share of a cell side a border must cover to count as drawn
REACH = 40            # px: a line that stops this short of another still meets it (faint ends)


@dataclass
class Table:
    rows: list[int]                 # y of each horizontal line, top to bottom
    cols: list[int]                 # x of each vertical line, left to right
    hsegs: list[tuple]              # (y, x0, x1) pieces of horizontal line
    vsegs: list[tuple]              # (x, y0, y1) pieces of vertical line

    @property
    def y0(self) -> int:
        return self.rows[0]

    @property
    def y1(self) -> int:
        return self.rows[-1]


@dataclass
class Cell:
    r0: int      # first row band (band i lies between rows[i] and rows[i + 1])
    r1: int      # last row band
    c0: int
    c1: int

    def box(self, t: Table) -> tuple[int, int, int, int]:
        return t.cols[self.c0], t.rows[self.r0], t.cols[self.c1 + 1], t.rows[self.r1 + 1]


def _masks(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    h, w = a.shape
    dark = a < DARK
    hm = _thin(ndi.binary_opening(dark, np.ones((1, w // 20), bool)), 1)
    vm = _thin(ndi.binary_opening(dark, np.ones((h // 40, 1), bool)), 0)
    return hm, vm


def _thin(mask: np.ndarray, along: int) -> np.ndarray:
    """Keep the components whose mean thickness is at most MAX_THICK (`along`: 1 horizontal, 0 vertical)."""
    lab, n = ndi.label(mask, structure=np.ones((3, 3)))
    if n == 0:
        return mask
    counts = np.bincount(lab.ravel())
    keep = np.zeros(n + 1, bool)
    for i, s in enumerate(ndi.find_objects(lab), 1):
        length = s[along].stop - s[along].start
        keep[i] = counts[i] / max(length, 1) <= MAX_THICK
    return keep[lab]


def _segments(mask: np.ndarray, along: int, min_len: int) -> list[tuple[float, int, int]]:
    """(position across, start, end along) of each long component."""
    lab, _ = ndi.label(mask, structure=np.ones((3, 3)))
    out = []
    for s in ndi.find_objects(lab):
        a, c = s[along], s[1 - along]
        if a.stop - a.start >= min_len:
            out.append(((c.start + c.stop - 1) / 2, a.start, a.stop))
    return sorted(out)


def deskew(a: np.ndarray, min_len: int = 400) -> tuple[np.ndarray, float]:
    """Rotate the page so its ruled lines lie level. Returns the page and the angle turned (degrees)."""
    hm, _ = _masks(a)
    lab, _ = ndi.label(hm, structure=np.ones((3, 3)))
    angles, weights = [], []
    for i, s in enumerate(ndi.find_objects(lab), 1):
        if s[1].stop - s[1].start < min_len:
            continue
        ys, xs = np.nonzero(lab[s] == i)
        angles.append(float(np.degrees(np.arctan(np.polyfit(xs, ys, 1)[0]))))
        weights.append(len(xs))
    if not angles:
        return a, 0.0
    order = np.argsort(angles)
    cum = np.cumsum(np.asarray(weights)[order])
    angle = float(np.asarray(angles)[order][np.searchsorted(cum, cum[-1] / 2)])
    if abs(angle) < 0.03:
        return a, 0.0
    im = Image.fromarray(a).rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    return np.asarray(im), angle


def _cluster(segs: list[tuple[float, int, int]]) -> list[list[tuple[float, int, int]]]:
    groups: list[list] = []
    for s in sorted(segs):
        if groups and s[0] - groups[-1][-1][0] <= CLUSTER:
            groups[-1].append(s)
        else:
            groups.append([s])
    return groups


def _split_runs(groups: list[list[tuple]], gap: int) -> list[list[tuple]]:
    """Split each line group where its pieces leave a gap along the line (two tables, one above the other,
    whose vertical lines share an x)."""
    out = []
    for g in groups:
        run, end = [], None
        for s in sorted(g, key=lambda s: s[1]):
            if run and s[1] - end > gap:
                out.append(run)
                run = []
            run.append(s)
            end = s[2] if len(run) == 1 else max(end, s[2])
        out.append(run)
    return out


def _dedupe(pos: list[float]) -> list[int]:
    out: list[float] = []
    for p in sorted(pos):
        if out and p - out[-1] <= CLUSTER:
            continue
        out.append(p)
    return [round(p) for p in out]


def find_tables(a: np.ndarray) -> list[Table]:
    """Tables on a straightened page, top to bottom. Lines that cross belong to one table."""
    h, w = a.shape
    hm, vm = _masks(a)
    hl = _cluster(_segments(hm, 1, w // 20))
    vl = _split_runs(_cluster(_segments(vm, 0, h // 40)), gap=30)
    hpos = [float(np.median([s[0] for s in g])) for g in hl]
    vpos = [float(np.median([s[0] for s in g])) for g in vl]
    tol = REACH
    # union-find over lines: a horizontal and a vertical line that cross are in one table
    parent = list(range(len(hl) + len(vl)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, g in enumerate(hl):
        for j, v in enumerate(vl):
            if any(x0 - tol <= vpos[j] <= x1 + tol for _, x0, x1 in g) and \
                    any(y0 - tol <= hpos[i] <= y1 + tol for _, y0, y1 in v):
                parent[find(i)] = find(len(hl) + j)
    comps: dict[int, tuple[list, list]] = {}
    for i in range(len(hl)):
        comps.setdefault(find(i), ([], []))[0].append(i)
    for j in range(len(vl)):
        comps.setdefault(find(len(hl) + j), ([], []))[1].append(j)
    tables = []
    for hs, vs in comps.values():
        if len(hs) < 2 or len(vs) < 2:
            continue
        tables.append(Table(rows=_dedupe([hpos[i] for i in hs]), cols=_dedupe([vpos[j] for j in vs]),
                            hsegs=[s for i in hs for s in hl[i]], vsegs=[s for j in vs for s in vl[j]]))
    return sorted(tables, key=lambda t: t.y0)


def _covered(segs: list[tuple], pos: float, lo: int, hi: int) -> bool:
    """Do the pieces at `pos` cover at least COVER of [lo, hi]?"""
    iv = sorted((max(a, lo), min(b, hi)) for p, a, b in segs if abs(p - pos) <= CLUSTER and b > lo and a < hi)
    total, end = 0, lo
    for a, b in iv:
        if b > end:
            total += b - max(a, end)
            end = b
    return total >= COVER * (hi - lo)


def cells(t: Table) -> list[Cell]:
    """The table's cells: grid units joined where the border between them is not drawn."""
    nr, nc = len(t.rows) - 1, len(t.cols) - 1
    parent = list(range(nr * nc))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for r in range(nr):
        for c in range(nc):
            if r + 1 < nr and not _covered(t.hsegs, t.rows[r + 1], t.cols[c], t.cols[c + 1]):
                parent[find((r + 1) * nc + c)] = find(r * nc + c)
            if c + 1 < nc and not _covered(t.vsegs, t.cols[c + 1], t.rows[r], t.rows[r + 1]):
                parent[find(r * nc + c + 1)] = find(r * nc + c)
    groups: dict[int, list[tuple[int, int]]] = {}
    for r in range(nr):
        for c in range(nc):
            groups.setdefault(find(r * nc + c), []).append((r, c))
    out = [Cell(min(r for r, _ in g), max(r for r, _ in g), min(c for _, c in g), max(c for _, c in g))
           for g in groups.values()]
    return sorted(out, key=lambda c: (c.r0, c.c0))


def erase_lines(a: np.ndarray) -> np.ndarray:
    """The page with its ruled lines painted white (so OCR does not read them as | or 1)."""
    hm, vm = _masks(a)
    lines = ndi.binary_dilation(hm | vm, np.ones((5, 5), bool))
    out = a.copy()
    out[lines] = 255
    return despeckle(out)


def despeckle(a: np.ndarray) -> np.ndarray:
    """Paint white the scan's streaks and specks: thin upright marks that are not dark (streaks, broken rule
    pieces), and small light blobs. Faint words are large and dark strokes are dark, so both stay."""
    lab, n = ndi.label(a < DARK, structure=np.ones((3, 3)))
    if n == 0:
        return a
    idx = np.arange(1, n + 1)
    darkest = np.asarray(ndi.minimum(a, lab, index=idx))
    area = np.bincount(lab.ravel())[1:]
    drop = np.zeros(n + 1, bool)
    for i, s in enumerate(ndi.find_objects(lab)):
        h, w = s[0].stop - s[0].start, s[1].stop - s[1].start
        streak = w <= 3 and h >= 2 * w and darkest[i] >= 100
        speck = area[i] < 40 and darkest[i] >= 150
        drop[i + 1] = streak or speck
    out = a.copy()
    out[drop[lab]] = 255
    return out


def has_ink(clean: np.ndarray, box: tuple[int, int, int, int], pad: int = 4, min_px: int = 40) -> bool:
    x0, y0, x1, y1 = box
    return int((clean[y0 + pad:y1 - pad, x0 + pad:x1 - pad] < DARK).sum()) >= min_px


def crop(clean: np.ndarray, box: tuple[int, int, int, int], pad: int = 3, margin: int = 12) -> Image.Image:
    """A cell's inside on a white margin, ready for OCR."""
    x0, y0, x1, y1 = box
    inner = clean[y0 + pad:max(y1 - pad, y0 + pad + 1), x0 + pad:max(x1 - pad, x0 + pad + 1)]
    canvas = np.full((inner.shape[0] + 2 * margin, inner.shape[1] + 2 * margin), 255, np.uint8)
    canvas[margin:margin + inner.shape[0], margin:margin + inner.shape[1]] = inner
    return Image.fromarray(canvas)
