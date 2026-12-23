"""Tests for grid_zones.py: exact area shares of raster cells under polygons.

Run: python3 -m pytest scripts/test_grid_zones.py -q -p no:cacheprovider -p no:recording
"""
import math

import pytest

np = pytest.importorskip('numpy')
shapely = pytest.importorskip('shapely')
from shapely.geometry import MultiPolygon, Point, Polygon, box  # noqa: E402

import grid_zones as gz  # noqa: E402
from grid_zones import Grid, overlaps, zone_weights  # noqa: E402

G = Grid(west=70.0, north=30.0, step=0.5, rows=8, cols=10)      # 70-75 E, 26-30 N


def as_dict(geom, grid=G):
    cells, share = overlaps(geom, grid)
    return dict(zip(cells.tolist(), share.tolist()))


class TestOverlaps:
    def test_one_whole_cell(self):
        assert as_dict(box(70.5, 29.0, 71.0, 29.5)) == {1 * 10 + 1: pytest.approx(1.0)}

    def test_polygon_smaller_than_a_cell_gets_its_true_share(self):
        assert as_dict(box(70.1, 29.6, 70.2, 29.7)) == {0: pytest.approx(0.01 / 0.25)}

    def test_polygon_across_four_cells(self):
        got = as_dict(box(70.25, 29.25, 70.75, 29.75))
        assert got == {c: pytest.approx(0.25) for c in (0, 1, 10, 11)}

    def test_shares_add_up_to_the_polygon_area_for_a_curved_shape_with_a_hole(self):
        ring = Point(72.3, 28.1).buffer(1.4, 64).difference(Point(72.3, 28.1).buffer(0.6, 64))
        _, share = overlaps(ring, G)
        assert share.sum() * 0.25 == pytest.approx(ring.area, rel=1e-9)
        assert share.max() <= 1 + 1e-9

    def test_multipolygon(self):
        got = as_dict(MultiPolygon([box(70, 29.5, 70.5, 30), box(74.5, 26, 75, 26.5)]))
        assert got == {0: pytest.approx(1.0), 79: pytest.approx(1.0)}

    def test_invalid_bowtie_is_repaired(self):
        bow = Polygon([(70, 29), (71, 30), (71, 29), (70, 30)])
        assert not bow.is_valid
        assert sum(as_dict(bow).values()) * 0.25 == pytest.approx(shapely.make_valid(bow).area)

    def test_land_outside_the_grid_stops_the_run(self):
        with pytest.raises(ValueError, match='outside the grid'):
            overlaps(box(69.9, 29, 70.5, 29.5), G)

    def test_a_wrong_fast_clip_is_caught_and_cut_exactly(self, monkeypatch):
        disc = Point(72.3, 28.1).buffer(1.4, 64)
        monkeypatch.setattr(gz.shapely, 'clip_by_rect', lambda g, *_: g)     # keeps everything
        _, share = overlaps(disc, G)
        assert share.sum() * 0.25 == pytest.approx(disc.area, rel=1e-9)

    def test_empty_geometry_has_no_cells(self):
        assert as_dict(Polygon()) == {}


class TestCellAreas:
    def test_cell_area_matches_the_ellipsoid_and_shrinks_to_the_north(self):
        a = G.cell_areas()
        assert len(a) == G.rows and (np.diff(a) > 0).all()       # row 0 is the northernmost
        # 0.5 degree cell centred on 28.25 N: M(lat) x N(lat) cos(lat) x step^2 on WGS84
        lat = math.radians(28.25)
        e2, r = 0.00669437999014, 6378137.0
        w = 1 - e2 * math.sin(lat) ** 2
        expect = (r * (1 - e2) / w ** 1.5) * (r / w ** 0.5) * math.cos(lat) * math.radians(0.5) ** 2
        assert a[3] == pytest.approx(expect, rel=1e-4)


class TestZones:
    def test_mean_is_weighted_by_overlap_and_latitude(self):
        zones = zone_weights([box(70, 26, 70.5, 30)], G)         # one column, all rows
        v = np.zeros((G.rows, G.cols))
        v[0, 0] = 1.0                                            # only the northernmost, smallest cell
        areas = G.cell_areas()
        assert zones.mean(v)[0] == pytest.approx(areas[0] / areas.sum())
        assert zones.mean(v)[0] < 1 / G.rows

    def test_cells_without_data_are_left_out_of_the_mean(self):
        zones = zone_weights([box(70, 29.5, 71, 30)], G)
        v = np.zeros((G.rows, G.cols))
        v[0, 0], v[0, 1] = 8.0, 999.0
        ok = np.ones_like(v, dtype=bool)
        ok[0, 1] = False
        assert zones.mean(v, ok)[0] == pytest.approx(8.0)
        assert zones.area(ok)[0] == pytest.approx(zones.area()[0] / 2)

    def test_zone_without_any_data_reads_nan_not_zero(self):
        zones = zone_weights([box(70, 29.5, 70.5, 30)], G)
        assert np.isnan(zones.mean(np.ones((G.rows, G.cols)), np.zeros((G.rows, G.cols), dtype=bool))[0])

    def test_extra_weight(self):
        zones = zone_weights([box(70, 29.5, 71, 30)], G)
        v, w = np.zeros((G.rows, G.cols)), np.zeros((G.rows, G.cols))
        v[0, :2], w[0, :2] = (10, 20), (3, 1)
        assert zones.mean(v, weight=w)[0] == pytest.approx(12.5)

    def test_cells_counts_shares_of_cells(self):
        zones = zone_weights([box(70, 29.5, 70.75, 30), Polygon()], G)
        assert zones.cells().tolist() == pytest.approx([1.5, 0.0])

    def test_save_and_load(self, tmp_path):
        zones = zone_weights([box(70, 29.5, 71, 30)], G)
        zones.save(tmp_path / 'z.npz')
        back = gz.Zones.load(tmp_path / 'z.npz', G)
        assert back.area().tolist() == zones.area().tolist()
