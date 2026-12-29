import contextlib
import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from contour_cli import main, parse_scale
from core.survey import read_survey_file


class ContourCliTests(unittest.TestCase):
    def test_make_sample_writes_a_readable_survey(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "sample.csv"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = main(["--make-sample", str(target)])
            self.assertEqual(code, 0)
            self.assertIn("Wrote sample survey", output.getvalue())
            dataset = read_survey_file(target)
        self.assertGreater(dataset.count, 400)
        self.assertEqual(dataset.bounds, (0.0, 0.0, 800.0, 600.0))

    def test_cli_exports_svg_and_hpgl(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            svg = Path(temp_dir) / "map.svg"
            hpgl = Path(temp_dir) / "map.hpgl"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = main(
                    [
                        "--sample",
                        "--interval", "5",
                        "--resolution", "120",
                        "--page", "A4",
                        "--svg", str(svg),
                        "--hpgl", str(hpgl),
                    ]
                )
            self.assertEqual(code, 0, output.getvalue())
            self.assertIn("Wrote SVG", output.getvalue())
            self.assertIn("Wrote HPGL", output.getvalue())
            root = ET.parse(svg).getroot()
            self.assertTrue(root.tag.endswith("svg"))
            text = hpgl.read_text(encoding="ascii")
            self.assertTrue(text.startswith("PA;"))
            self.assertTrue(text.endswith("PU;SP0;"))

    def test_cli_info_prints_levels(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = main(["--sample", "--resolution", "100", "--interval", "10", "--info"])
        self.assertEqual(code, 0)
        self.assertIn("Contour levels:", output.getvalue())
        self.assertIn("Sheet:", output.getvalue())

    def test_cli_rejects_missing_input(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as error:
            code = main(["definitely-not-a-file.csv"])
        self.assertEqual(code, 2)
        self.assertIn("error:", error.getvalue())

    def test_scale_parser(self) -> None:
        self.assertEqual(parse_scale("auto"), 0)
        self.assertEqual(parse_scale("1:5000"), 5000)
        self.assertEqual(parse_scale("2500"), 2500)
        with self.assertRaises(ValueError):
            parse_scale("small")


if __name__ == "__main__":
    unittest.main()
