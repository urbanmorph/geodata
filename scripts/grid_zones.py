"""Exact area-weighted summaries of a lon/lat raster over polygons.

Each polygon is cut along the raster's cells, so every cell counts by the share of it that lies inside the polygon
and by its true ground area at that latitude. A polygon smaller than one cell gets that cell's value. The weights do
not depend on the raster's values: they are worked out once per grid and reused for every raster on it.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import shapely

WGS84_A = 6378137.0
WGS84_E2 = 0.00669437999014
AREA_TOLERANCE = 1e-6      # the cells' shares must add up to the polygon's own area


@dataclasses.dataclass(frozen=True)
class Grid:
    """A north-up raster in degrees; row 0 is the northernmost."""
    west: float
    north: float
    step: float
    rows: int
    cols: int

    def x(self, col: int) -> float:
        return self.west + col * self.step

    def y(self, row: int) -> float:
        return self.north - row * self.step

    def cell_areas(self) -> np.ndarray:
        """Ground area (m2, WGS84 ellipsoid) of one cell in each row."""
        e = math.sqrt(WGS84_E2)
        s = np.sin(np.radians(self.north - np.arange(self.rows + 1) * self.step))
        q = (1 - WGS84_E2) * (s / (1 - WGS84_E2 * s * s) + np.arctanh(e * s) / e)
        return WGS84_A ** 2 / 2 * np.radians(self.step) * (q[:-1] - q[1:])


def polygonal(geom):
    """The geometry's polygons, made valid (lines and points that repair leaves behind are dropped)."""
    if geom is None or geom.is_empty:
        return shapely.Polygon()
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    if geom.geom_type in ('Polygon', 'MultiPolygon'):
        return geom
    return shapely.unary_union([g for g in shapely.get_parts(geom) if g.area > 0])


def _exact_clip(g, x0: float, y0: float, x1: float, y1: float):
    return polygonal(shapely.intersection(g, shapely.box(x0, y0, x1, y1)))


def _cut(geom, grid: Grid, window: tuple[int, int, int, int], clip: Callable) -> tuple[list[int], list[float]]:
    """Halve the window until it is one cell or wholly inside: each cut leaves fewer vertices to clip."""
    cells: list[int] = []
    shares: list[float] = []
    cell_area = grid.step ** 2
    todo = [(geom, *window)]
    while todo:
        g, r0, r1, c0, c1 = todo.pop()
        area, n = g.area, (r1 - r0) * (c1 - c0)
        if area <= 0:
            continue
        if n == 1:
            cells.append(r0 * grid.cols + c0)
            shares.append(area / cell_area)
        elif area >= n * cell_area * (1 - 1e-9):
            for r in range(r0, r1):
                cells.extend(range(r * grid.cols + c0, r * grid.cols + c1))
            shares.extend([1.0] * n)
        else:
            rm, cm = (r0 + r1) // 2, (c0 + c1) // 2
            halves = (((r0, rm, c0, c1), (rm, r1, c0, c1)) if r1 - r0 >= c1 - c0
                      else ((r0, r1, c0, cm), (r0, r1, cm, c1)))
            todo.extend((clip(g, grid.x(b), grid.y(s), grid.x(e), grid.y(n)), n, s, b, e) for n, s, b, e in halves)
    return cells, shares


def overlaps(geom, grid: Grid) -> tuple[np.ndarray, np.ndarray]:
    """(cell numbers row * cols + col, the share 0..1 of each cell inside the polygon). clip_by_rect is fast but now
    and then keeps the wrong side of a complicated edge: the cells' sum shows it, and the exact cut is used instead."""
    geom = polygonal(geom)
    if geom.is_empty:
        return np.empty(0, dtype=np.int64), np.empty(0)
    x0, y0, x1, y1 = geom.bounds
    c0, c1 = math.floor((x0 - grid.west) / grid.step), math.ceil((x1 - grid.west) / grid.step)
    r0, r1 = math.floor((grid.north - y1) / grid.step), math.ceil((grid.north - y0) / grid.step)
    if c0 < 0 or r0 < 0 or c1 > grid.cols or r1 > grid.rows:
        raise ValueError(f'polygon {geom.bounds} lies outside the grid')
    total = 0.0
    for clip in (shapely.clip_by_rect, _exact_clip):
        cells, shares = _cut(geom, grid, (r0, r1, c0, c1), clip)
        total = sum(shares) * grid.step ** 2
        if abs(total - geom.area) <= AREA_TOLERANCE * geom.area + 1e-12:
            return np.array(cells, dtype=np.int64), np.array(shares)
    raise ValueError(f'cells add up to {total}, the polygon to {geom.area} square degrees')


@dataclasses.dataclass
class Zones:
    """The cells under each of `count` polygons: parallel arrays (polygon number, cell number, share of the cell)."""
    grid: Grid
    count: int
    zone: np.ndarray
    cell: np.ndarray
    share: np.ndarray

    def __post_init__(self) -> None:
        self.m2 = self.share * self.grid.cell_areas()[self.cell // self.grid.cols]

    def _sum(self, w: np.ndarray) -> np.ndarray:
        return np.bincount(self.zone, weights=w, minlength=self.count)

    def _weights(self, ok: np.ndarray | None, weight: np.ndarray | None) -> np.ndarray:
        w = self.m2 if ok is None else self.m2 * ok.ravel()[self.cell]
        return w if weight is None else w * weight.ravel()[self.cell]

    def cells(self, ok: np.ndarray | None = None) -> np.ndarray:
        """Cells under each polygon, part cells counted by their share."""
        return self._sum(self.share if ok is None else self.share * ok.ravel()[self.cell])

    def area(self, ok: np.ndarray | None = None) -> np.ndarray:
        """Ground area (m2) of each polygon, or of its part where `ok`."""
        return self._sum(self._weights(ok, None))

    def mean(self, values: np.ndarray, ok: np.ndarray | None = None, weight: np.ndarray | None = None) -> np.ndarray:
        """Each polygon's area-weighted mean of `values` over the cells where `ok`, each also counted by `weight`
        when given; NaN where nothing counts."""
        w = self._weights(ok, weight)
        total = self._sum(w)
        with np.errstate(invalid='ignore', divide='ignore'):
            return np.where(total > 0, self._sum(w * values.ravel()[self.cell]) / total, np.nan)

    def save(self, path: Path) -> None:
        np.savez_compressed(path, count=self.count, zone=self.zone, cell=self.cell, share=self.share)

    @classmethod
    def load(cls, path: Path, grid: Grid) -> Zones:
        with np.load(path) as z:
            return cls(grid, int(z['count']), z['zone'], z['cell'], z['share'])


def zone_weights(geoms: Iterable, grid: Grid) -> Zones:
    parts = [overlaps(g, grid) for g in geoms]
    return Zones(grid, len(parts), np.repeat(np.arange(len(parts)), [len(c) for c, _ in parts]),
                 np.concatenate([c for c, _ in parts]), np.concatenate([s for _, s in parts]))
