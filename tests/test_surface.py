import math
import unittest

from core.contour_engine import extract_contours, suggest_interval
from core.surface import build_surface, convex_hull, delaunay_triangles
from core.survey import SurveyDataset, SurveyPoint


def plane_dataset(size: int = 11, step: float = 10.0) -> SurveyDataset:
    points = []
    for row in range(size):
        for column in range(size):
            x = column * step
            y = row * step
            points.append(SurveyPoint(x, y, 2.0 * x + 3.0 * y + 10.0))
    return SurveyDataset(tuple(points), name="plane")


class SurfaceTests(unittest.TestCase):
    def test_tin_reproduces_a_plane(self) -> None:
        dataset = plane_dataset()
        grid = build_surface(dataset, resolution=100, method="tin")
        for x, y in ((0, 0), (25, 30), (60, 45), (100, 100), (45, 80)):
            value = grid.value_at(x, y)
            self.assertIsNotNone(value)
            self.assertAlmostEqual(value, 2.0 * x + 3.0 * y + 10.0, delta=0.05)

    def test_idw_surface_is_close_to_a_plane(self) -> None:
        dataset = plane_dataset()
        grid = build_surface(dataset, resolution=80, method="idw", power=2.0, neighbors=12)
        errors = []
        for x, y in ((20, 20), (50, 50), (80, 30), (30, 80)):
            value = grid.value_at(x, y)
            self.assertIsNotNone(value)
            errors.append(abs(value - (2.0 * x + 3.0 * y + 10.0)))
        self.assertLess(max(errors), 1.5)

    def test_tin_contour_on_a_plane_is_one_straight_line(self) -> None:
        dataset = plane_dataset()
        grid = build_surface(dataset, resolution=80, method="tin")
        contours = extract_contours(grid, 10.0, index_every=5, smooth_passes=0)
        level_40 = contours.lines_at(40.0)
        self.assertEqual(len(level_40), 1)
        line = level_40[0]
        self.assertFalse(line.closed)
        endpoints = sorted((round(x, 2), round(y, 2)) for x, y in (line.points[0], line.points[-1]))
        self.assertEqual(endpoints, [(0.0, 10.0), (15.0, 0.0)])

    def test_tin_uses_every_survey_point(self) -> None:
        dataset = plane_dataset(size=8)
        triangles = delaunay_triangles(dataset.points)
        used = {index for triangle in triangles for index in triangle}
        self.assertEqual(len(used), dataset.count)
        self.assertGreater(len(triangles), dataset.count)

    def test_grid_outside_the_surface_is_invalid(self) -> None:
        dataset = plane_dataset(size=6)
        grid = build_surface(dataset, resolution=40, method="tin")
        self.assertIsNone(grid.value_at(-20, -20))
        self.assertIsNone(grid.value_at(500, 500))
        self.assertGreater(grid.valid_count, 0)

    def test_convex_hull_of_a_square(self) -> None:
        dataset = plane_dataset(size=2, step=100)
        hull = convex_hull(dataset.points)
        self.assertEqual(len(hull), 4)
        self.assertIn((0.0, 0.0), hull)
        self.assertIn((100.0, 100.0), hull)

    def test_invalid_surface_settings_are_rejected(self) -> None:
        dataset = plane_dataset()
        with self.assertRaises(ValueError):
            build_surface(dataset, resolution=5)
        with self.assertRaises(ValueError):
            build_surface(dataset, method="spline")
        with self.assertRaises(ValueError):
            build_surface(dataset, method="idw", power=0)
        with self.assertRaises(ValueError):
            build_surface(dataset, method="idw", neighbors=2)

    def test_suggest_interval_is_readable(self) -> None:
        self.assertEqual(suggest_interval(0, 100, target_levels=10), 10)
        self.assertEqual(suggest_interval(50, 150, target_levels=20), 5)
        self.assertEqual(suggest_interval(0, 1, target_levels=10), 0.1)
        with self.assertRaises(ValueError):
            suggest_interval(5, 5)

    def test_collinear_points_are_rejected(self) -> None:
        dataset = SurveyDataset(
            (
                SurveyPoint(0, 0, 1),
                SurveyPoint(10, 10, 2),
                SurveyPoint(20, 20, 3),
            )
        )
        with self.assertRaises(ValueError):
            build_surface(dataset)


if __name__ == "__main__":
    unittest.main()
