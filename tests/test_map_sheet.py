import math
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from core.contour_engine import extract_contours
from core.hpgl import HPGLBuilder
from core.map_sheet import (
    LAYER_ORDER,
    MapSpec,
    build_map_sheet,
    optimise_path_order,
    paper_size,
    render_preview,
    write_map_hpgl,
    write_map_svg,
)
from core.sample_terrain import generate_sample_dataset
from core.surface import build_surface


class MapSheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dataset = generate_sample_dataset()
        cls.grid = build_surface(cls.dataset, resolution=160, method="tin")
        cls.contours = extract_contours(cls.grid, 10.0, index_every=5, smooth_passes=2)
        cls.spec = MapSpec(
            page_width_mm=420,
            page_height_mm=297,
            title="AMBY TEST CONTOUR PLAN",
            subtitle="UNIT TEST SHEET",
            generated_on="01 DEC 2026",
        )
        cls.sheet = build_map_sheet(cls.dataset, cls.grid, cls.contours, cls.spec)

    def test_layout_and_statistics(self) -> None:
        sheet = self.sheet
        left, top, right, bottom = sheet.frame
        self.assertGreater(right, left)
        self.assertGreater(bottom, top)
        self.assertLessEqual(right, self.spec.page_width_mm)
        self.assertLessEqual(bottom, self.spec.page_height_mm)
        self.assertEqual(sheet.stats["scale_denominator"], 3000)
        self.assertAlmostEqual(sheet.stats["map_width_mm"], 800 / 3, places=2)
        self.assertAlmostEqual(sheet.stats["map_height_mm"], 200.0, places=2)
        self.assertEqual(sheet.stats["point_count"], self.dataset.count)
        self.assertGreater(sheet.stats["contour_count"], 10)

    def test_transform_round_trip(self) -> None:
        transform = self.sheet.transform
        for x, y in ((self.dataset.bounds[0], self.dataset.bounds[1]), (350, 420), (800, 600)):
            sheet = transform.to_sheet(x, y)
            back = transform.to_data(*sheet)
            self.assertAlmostEqual(back[0], x, places=8)
            self.assertAlmostEqual(back[1], y, places=8)
        self.assertTrue(transform.contains(*transform.to_sheet(400, 300)))
        self.assertFalse(transform.contains(-1, -1))

    def test_all_layers_are_populated(self) -> None:
        for layer in ("grid", "contours", "index_contours", "labels", "annotations", "frame", "title_block"):
            self.assertTrue(self.sheet.layers[layer], f"{layer} has no paths")
        self.assertGreater(len(self.sheet.layers["contours"]), 5)
        self.assertGreater(len(self.sheet.layers["index_contours"]), 1)
        self.assertGreater(len(self.sheet.layers["labels"]), 5)
        self.assertGreater(len(self.sheet.layers["title_block"]), 50)
        self.assertEqual(set(self.sheet.layers), set(LAYER_ORDER))

    def test_contour_labels_split_lines_and_stay_inside_frame(self) -> None:
        left, top, right, bottom = self.sheet.frame
        label_points = [
            point for path in self.sheet.layers["labels"] for point in path
        ]
        self.assertTrue(label_points)
        self.assertGreaterEqual(min(x for x, _ in label_points), left)
        self.assertLessEqual(max(x for x, _ in label_points), right)
        self.assertGreaterEqual(min(y for _, y in label_points), top)
        self.assertLessEqual(max(y for _, y in label_points), bottom)
        self.assertGreaterEqual(
            self.sheet.contour_path_count, len(self.contours.lines)
        )

    def test_svg_is_valid_xml_with_layers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "sheet.svg"
            write_map_svg(self.sheet, output)
            contents = output.read_text(encoding="utf-8")
            root = ET.fromstring(contents)
        self.assertIn('width="420.000mm"', contents)
        self.assertIn('height="297.000mm"', contents)
        names = {element.attrib.get("id") for element in root if element.tag.endswith("g")}
        self.assertTrue(set(LAYER_ORDER).issubset(names))
        polylines = [element for element in root.iter() if element.tag.endswith("polyline")]
        self.assertGreater(len(polylines), 100)

    def test_visible_layers_reduce_the_export(self) -> None:
        all_paths = self.sheet.paths()
        contour_only = self.sheet.paths({"contours"})
        self.assertLess(len(contour_only), len(all_paths))
        self.assertTrue(contour_only)

    def test_hpgl_coordinates_fit_the_page(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "sheet.hpgl"
            write_map_hpgl(
                self.sheet,
                output,
                builder=HPGLBuilder(scale=40, speed=8, force=8),
            )
            text = output.read_text(encoding="ascii")
        self.assertTrue(text.startswith("PA;SP1;VS8;FS8;"))
        self.assertTrue(text.endswith("PU;SP0;"))
        coordinates = re.findall(r"P[UD](\d+),(\d+);", text)
        self.assertGreater(len(coordinates), 1000)
        xs = [int(x) for x, _ in coordinates]
        ys = [int(y) for _, y in coordinates]
        self.assertGreaterEqual(min(xs), 0)
        self.assertGreaterEqual(min(ys), 0)
        self.assertLessEqual(max(xs), 420 * 40 + 1)
        self.assertLessEqual(max(ys), 297 * 40 + 1)

    def test_preview_raster_has_expected_shape(self) -> None:
        image = render_preview(self.sheet, 160, 120)
        self.assertEqual(image.width, 160)
        self.assertEqual(image.height, 120)
        self.assertEqual(len(image.rows), 120)
        self.assertTrue(image.rows[0].startswith("{"))
        self.assertTrue(image.rows[0].endswith("}"))
        colors = image.rows[20].strip("{}").split()
        self.assertEqual(len(colors), 160)
        self.assertTrue(all(color.startswith("#") and len(color) == 7 for color in colors))
        self.assertGreater(len(set(colors)), 5)

    def test_scale_that_does_not_fit_is_rejected(self) -> None:
        spec = MapSpec(page_width_mm=420, page_height_mm=297, scale_denominator=100)
        with self.assertRaises(ValueError):
            build_map_sheet(self.dataset, self.grid, self.contours, spec)

    def test_paper_sizes_and_orientation(self) -> None:
        self.assertEqual(paper_size("A3", "landscape"), (420.0, 297.0))
        self.assertEqual(paper_size("A3", "portrait"), (297.0, 420.0))
        self.assertEqual(paper_size("A4", "portrait"), (210.0, 297.0))
        with self.assertRaises(ValueError):
            paper_size("B7")

    def test_optimise_path_order_starts_near_the_origin(self) -> None:
        paths = [
            [(100.0, 0.0), (100.0, 10.0)],
            [(0.0, 0.0), (0.0, 10.0)],
        ]
        ordered = optimise_path_order(paths)
        self.assertEqual(ordered[0][0], (0.0, 0.0))
        self.assertEqual(ordered[1][0][0], 100.0)

    def test_map_spec_validation(self) -> None:
        with self.assertRaises(ValueError):
            MapSpec(page_width_mm=10, page_height_mm=10)
        with self.assertRaises(ValueError):
            MapSpec(label_height_mm=20)
        with self.assertRaises(ValueError):
            MapSpec(scale_denominator=-5)


if __name__ == "__main__":
    unittest.main()
