import tempfile
import unittest
from pathlib import Path

from core.contour import (
    create_manual_contour_job,
    write_registration_sheet,
    write_registration_svg,
)
from core.converter import paths_to_hpgl
from core.hpgl import HPGLBuilder
from core.svg_parser import extract_paths


class ManualContourTests(unittest.TestCase):
    def test_job_offsets_artwork_and_places_four_marks(self) -> None:
        job = create_manual_contour_job([[(5, 12), (25, 12), (25, 32)]])
        self.assertEqual(job.paths_mm, [[(10, 10), (30, 10), (30, 30)]])
        self.assertEqual((job.width_mm, job.height_mm), (40, 40))
        self.assertEqual(
            job.registration_marks_mm,
            [(0, 0), (40, 0), (0, 40), (40, 40)],
        )

    def test_empty_or_degenerate_artwork_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            create_manual_contour_job([])
        with self.assertRaises(ValueError):
            create_manual_contour_job([[(1, 1), (1, 2)]])

    def test_registration_svg_contains_artwork_and_marks_at_actual_size(self) -> None:
        job = create_manual_contour_job([[(0, 0), (20, 10)]])
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "registered.svg"
            write_registration_svg(job, output)
            contents = output.read_text(encoding="utf-8")
        self.assertIn('width="40.0000mm"', contents)
        self.assertIn('height="30.0000mm"', contents)
        self.assertEqual(contents.count('stroke="#e00000"'), 4)
        self.assertIn('stroke="black"', contents)

    def test_hpgl_contains_manual_origin_relative_cut_points(self) -> None:
        job = create_manual_contour_job([[(0, 0), (20, 10)]])
        hpgl = paths_to_hpgl(job.paths_mm, HPGLBuilder())
        self.assertNotIn("IN;", hpgl)
        self.assertIn("PA;", hpgl)
        self.assertIn("PU400,400;", hpgl)
        self.assertIn("PD1200,800;", hpgl)
        self.assertTrue(hpgl.endswith("PU;SP0;"))

    def test_svg_viewbox_dimensions_are_scaled_to_millimeters(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="50mm" '
            'height="25mm" viewBox="0 0 100 100">'
            '<path d="M 10,10 L 30,30"/></svg>'
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "input.svg"
            source.write_text(svg, encoding="utf-8")
            paths = extract_paths(source, samples_per_path=2)
        self.assertEqual(paths[0][0], (5.0, 2.5))
        self.assertEqual(paths[0][-1], (15.0, 7.5))

    def test_workspace_registration_sheet_preserves_position_and_insets_marks(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "workspace.svg"
            write_registration_sheet(
                [[(10, 10), (30, 20)]],
                300,
                200,
                output,
            )
            contents = output.read_text(encoding="utf-8")
        self.assertIn('width="320.0000mm"', contents)
        self.assertIn('height="220.0000mm"', contents)
        self.assertIn('points="20.0000,20.0000 40.0000,30.0000"', contents)
        self.assertIn('M 7.5000,10.0000', contents)
        self.assertEqual(contents.count('stroke="#e00000"'), 4)


if __name__ == "__main__":
    unittest.main()
