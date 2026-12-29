import math
import unittest

from core.sample_terrain import generate_sample_dataset, sample_elevation
from core.survey import SurveyDataset, SurveyPoint, parse_survey_text


class SurveyParsingTests(unittest.TestCase):
    def test_header_columns_can_be_reordered(self) -> None:
        text = (
            "Elevation,Northing,Point,Easting\n"
            "120.50,800000.00,P-01,500000.00\n"
            "121.00,800000.00,P-02,500100.00\n"
            "123.00,800100.00,P-03,500000.00\n"
            "124.00,800100.00,P-04,500100.00\n"
        )
        dataset = parse_survey_text(text)
        self.assertEqual(dataset.count, 4)
        self.assertEqual(dataset.bounds, (500000.0, 800000.0, 500100.0, 800100.0))
        self.assertEqual(dataset.z_range, (120.5, 124.0))
        labels = {point.label for point in dataset.points}
        self.assertIn("P-01", labels)

    def test_headerless_point_id_column_is_detected(self) -> None:
        text = (
            "1,500000,800000,120\n"
            "2,500100,800000,121\n"
            "3,500000,800100,123\n"
            "4,500100,800100,124\n"
        )
        dataset = parse_survey_text(text)
        self.assertEqual(dataset.count, 4)
        self.assertEqual(dataset.bounds, (500000.0, 800000.0, 500100.0, 800100.0))
        self.assertEqual(dataset.points[0].label, "1")

    def test_semicolon_and_whitespace_delimiters(self) -> None:
        semicolon = "E;N;Z\n0;0;10\n100;0;20\n0;100;30\n100;100;40\n"
        whitespace = "X Y Z\n0 0 10\n100 0 20\n0 100 30\n100 100 40\n"
        for text in (semicolon, whitespace):
            dataset = parse_survey_text(text)
            self.assertEqual(dataset.count, 4)
            self.assertEqual(dataset.z_range, (10.0, 40.0))

    def test_invalid_rows_are_skipped_and_duplicates_are_averaged(self) -> None:
        text = (
            "X,Y,Z\n"
            "0,0,10\n"
            "100,0,20\n"
            "0,100,30\n"
            "100,100,40\n"
            "100,100,44\n"
            "bad,row,here\n"
            ",,\n"
        )
        dataset = parse_survey_text(text)
        self.assertEqual(dataset.count, 4)
        self.assertEqual(dataset.skipped_rows, 2)
        self.assertEqual(dataset.duplicate_points, 1)
        duplicate = [point for point in dataset.points if point.x == 100 and point.y == 100][0]
        self.assertAlmostEqual(duplicate.z, 42.0)

    def test_missing_coordinates_and_collinear_points_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_survey_text("X,Y\n0,0\n100,0\n0,100\n")
        with self.assertRaises(ValueError):
            parse_survey_text("X,Y,Z\n0,0,1\n10,10,2\n20,20,3\n30,30,4\n")

    def test_units_in_cells_are_tolerated(self) -> None:
        text = "Easting (m),Northing (m),Elevation (m)\n0 m,0 m,10.0 m\n100 m,0 m,20.0 m\n0 m,100 m,30.0 m\n"
        dataset = parse_survey_text(text)
        self.assertEqual(dataset.bounds, (0.0, 0.0, 100.0, 100.0))

    def test_sample_terrain_is_deterministic_and_plausible(self) -> None:
        first = generate_sample_dataset()
        second = generate_sample_dataset()
        self.assertEqual(first.count, second.count)
        self.assertEqual(first.bounds, second.bounds)
        self.assertGreater(first.count, 400)
        self.assertGreater(first.z_range[1] - first.z_range[0], 50)
        self.assertAlmostEqual(sample_elevation(258, 392), first.z_range[1], delta=12)
        self.assertTrue(all(0 <= point.x <= 800 for point in first.points))
        self.assertTrue(all(0 <= point.y <= 600 for point in first.points))


class SurveyDatasetTests(unittest.TestCase):
    def test_dataset_rejects_flat_or_tiny_input(self) -> None:
        with self.assertRaises(ValueError):
            SurveyDataset((SurveyPoint(0, 0, 5), SurveyPoint(1, 0, 5), SurveyPoint(0, 1, 5)))
        with self.assertRaises(ValueError):
            SurveyDataset((SurveyPoint(0, 0, 1), SurveyPoint(1, 0, 2)))

    def test_bounds_and_ranges(self) -> None:
        dataset = SurveyDataset(
            (
                SurveyPoint(10, 20, 5),
                SurveyPoint(30, 20, 7),
                SurveyPoint(10, 60, 9),
            )
        )
        self.assertEqual(dataset.bounds, (10, 20, 30, 60))
        self.assertEqual(dataset.z_range, (5, 9))
        self.assertEqual(dataset.width_m, 20)
        self.assertEqual(dataset.height_m, 40)
        self.assertTrue(math.isclose(dataset.points[0].z, 5))


if __name__ == "__main__":
    unittest.main()
