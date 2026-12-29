import math
import unittest

from core.contour_engine import (
    ContourLine,
    _chaikin,
    _rdp,
    contour_levels,
    extract_contours,
    format_level,
    polyline_length,
)
from core.surface import TerrainGrid, build_surface
from core.survey import SurveyDataset, SurveyPoint


def manual_grid(values, *, x0=0.0, y0=0.0, dx=1.0, dy=1.0, mask=None) -> TerrainGrid:
    rows = len(values)
    columns = len(values[0])
    mask = mask or [[True] * columns for _ in range(rows)]
    return TerrainGrid(x0, y0, dx, dy, values, mask, "manual")


class ContourLevelTests(unittest.TestCase):
    def test_levels_start_at_the_first_multiple_and_mark_index_lines(self) -> None:
        levels, index = contour_levels(51.2, 72.9, 2.0, 5)
        self.assertEqual(levels[0], 52.0)
        self.assertEqual(levels[-1], 72.0)
        self.assertEqual(len(levels), 11)
        self.assertEqual(index, frozenset({60.0, 70.0}))

    def test_too_large_interval_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            contour_levels(10, 12, 5)

    def test_level_format(self) -> None:
        self.assertEqual(format_level(120.0, 5), "120")
        self.assertEqual(format_level(120.5, 0.5), "120.5")
        self.assertEqual(format_level(120.25, 0.25), "120.25")
        self.assertEqual(format_level(120.4, 5), "120")


class ManualGridContourTests(unittest.TestCase):
    def test_single_crossing_in_a_two_by_two_grid(self) -> None:
        grid = manual_grid([[0.0, 1.0], [1.0, 2.0]])
        contours = extract_contours(grid, 0.5, smooth_passes=0)
        line = contours.lines_at(0.5)[0]
        self.assertFalse(line.closed)
        self.assertEqual(len(line.points), 2)
        self.assertAlmostEqual(polyline_length(line.points), math.sqrt(0.5), places=6)

    def test_mask_removes_cells_from_the_contour(self) -> None:
        mask = [[True, True], [True, False]]
        grid = manual_grid([[0.0, 1.0], [1.0, 2.0]], mask=mask)
        with self.assertRaises(ValueError):
            extract_contours(grid, 0.5, smooth_passes=0)

    def test_negative_elevations_and_index_levels(self) -> None:
        grid = manual_grid([[-3.0, -1.0], [-1.0, 1.0]])
        contours = extract_contours(grid, 1.0, index_every=2, smooth_passes=0)
        self.assertIn(-2.0, contours.index_levels)
        self.assertIn(0.0, contours.index_levels)
        levels = {line.level for line in contours.lines}
        self.assertEqual(levels, {-2.0, -1.0, 0.0})

    def test_closed_ring_around_a_cone(self) -> None:
        points = []
        for row in range(-10, 11):
            for column in range(-10, 11):
                x, y = column * 10.0, row * 10.0
                points.append(SurveyPoint(x, y, 100.0 - 0.8 * math.hypot(x, y)))
        dataset = SurveyDataset(tuple(points), name="cone")
        grid = build_surface(dataset, resolution=100, method="tin")
        contours = extract_contours(grid, 10.0, index_every=2, smooth_passes=1)
        closed = [line for line in contours.lines if line.closed]
        self.assertTrue(closed)
        ring = max(closed, key=lambda line: line.length_m)
        radii = [math.hypot(x, y) for x, y in ring.points]
        expected = (100.0 - ring.level) / 0.8
        self.assertAlmostEqual(sum(radii) / len(radii), expected, delta=1.5)
        self.assertGreater(len(ring.points), 8)

    def test_minimum_length_filters_short_lines(self) -> None:
        grid = manual_grid([[0.0, 1.0], [1.0, 2.0]])
        with self.assertRaises(ValueError):
            extract_contours(grid, 0.5, smooth_passes=0, min_length_m=10.0)

    def test_invalid_line_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ContourLine(10, ((0, 0),), closed=False)


class GeometryHelperTests(unittest.TestCase):
    def test_chaikin_preserves_open_endpoints_and_closes_rings(self) -> None:
        line = [(0, 0), (10, 0), (10, 10)]
        refined = _chaikin(line, closed=False, iterations=2)
        self.assertEqual(refined[0], (0, 0))
        self.assertEqual(refined[-1], (10, 10))
        ring = [(0, 0), (10, 0), (10, 10), (0, 10)]
        refined_ring = _chaikin(ring, closed=True, iterations=2)
        self.assertNotEqual(refined_ring[0], refined_ring[-1])
        self.assertGreater(len(refined_ring), len(ring))

    def test_rdp_removes_collinear_points(self) -> None:
        points = [(float(index), 0.0) for index in range(20)]
        self.assertEqual(_rdp(points, 0.01), [points[0], points[-1]])

    def test_polyline_length(self) -> None:
        self.assertEqual(polyline_length([(0, 0), (3, 4)]), 5.0)
        self.assertEqual(polyline_length([(0, 0), (3, 4), (0, 0)], closed=False), 10.0)


if __name__ == "__main__":
    unittest.main()
