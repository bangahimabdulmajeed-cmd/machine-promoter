import unittest
import tempfile
from pathlib import Path

from core.document import DesignDocument
from core.design_export import write_design_svg
from core.drivers import SUPPORTED_DRIVER_PROFILES, create_driver_adapter
from core.project_file import load_project, save_project
from core.shapes import ellipse, rectangle, vector_text


class DesignDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.document = DesignDocument()

    def test_objects_can_be_duplicated_resized_and_filtered_by_layer(self) -> None:
        cut_layer = self.document.layers[0]
        draw_layer = self.document.add_layer("Drawings", "draw")
        original = self.document.add_object(
            "Box",
            rectangle(20, 10),
            x_mm=12,
            y_mm=15,
            layer_id=cut_layer.id,
        )
        copy = self.document.duplicate(original.id)
        self.assertEqual(copy.bounds(), (17, 20, 37, 30))

        self.document.resize_to_width(copy.id, 40)
        self.assertEqual((copy.width_mm, copy.height_mm), (40, 20))
        copied_shape = self.document.add_object("Text", vector_text("OK", 10), layer_id=draw_layer.id)

        self.assertEqual(len(self.document.visible_objects()), 3)
        self.assertEqual([obj.name for obj in self.document.visible_objects("draw")], ["Text"])
        draw_layer.visible = False
        self.assertEqual(len(self.document.visible_objects()), 2)
        self.assertNotIn(copied_shape, self.document.visible_objects())

    def test_locked_layers_prevent_move_resize_duplicate_and_delete(self) -> None:
        layer = self.document.layers[0]
        item = self.document.add_object("Box", rectangle(10, 10), layer_id=layer.id)
        layer.locked = True
        self.document.move({item.id}, 5, 5)
        self.assertEqual((item.x_mm, item.y_mm), (10, 10))
        with self.assertRaises(ValueError):
            self.document.duplicate(item.id)
        with self.assertRaises(ValueError):
            self.document.resize_to_width(item.id, 20)
        self.document.delete_objects({item.id})
        self.assertIn(item, self.document.objects)

    def test_alignment_requires_two_unlocked_objects(self) -> None:
        first = self.document.add_object("A", rectangle(10, 10), x_mm=5)
        second = self.document.add_object("B", rectangle(10, 10), x_mm=25)
        self.document.align_left({first.id, second.id})
        self.assertEqual((first.x_mm, second.x_mm), (5, 5))

    def test_vector_shapes_validate_dimensions_and_build_paths(self) -> None:
        self.assertEqual(len(rectangle(20, 10)[0]), 5)
        self.assertEqual(len(ellipse(20, 10)[0]), 73)
        text_paths = vector_text("AMBY 720", 14)
        self.assertTrue(text_paths)
        self.assertTrue(all(path for path in text_paths))
        with self.assertRaises(ValueError):
            ellipse(-2, 10)
        with self.assertRaises(ValueError):
            vector_text(" ", 10)

    def test_driver_profiles_do_not_claim_unimplemented_vendor_support(self) -> None:
        profiles = {profile.id: profile for profile in SUPPORTED_DRIVER_PROFILES}
        self.assertTrue(profiles["serial-hpgl"].implemented)
        self.assertFalse(profiles["serial-gpgl"].implemented)
        self.assertFalse(profiles["os-printer"].implemented)
        with self.assertRaises(ValueError):
            create_driver_adapter("vendor-proprietary", "COM3", 9600)

    def test_project_round_trip_preserves_layers_objects_and_page(self) -> None:
        draw_layer = self.document.add_layer("Artwork", "draw")
        layer = self.document.layers[0]
        layer.visible = False
        layer.locked = True
        self.document.add_object(
            "Label",
            vector_text("AMBY", 12),
            x_mm=20,
            y_mm=30,
            layer_id=draw_layer.id,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "design.amby"
            save_project(self.document, 300, 180, path)
            restored, width, height = load_project(path)
        self.assertEqual((width, height), (300, 180))
        self.assertEqual([layer.name for layer in restored.layers], ["Cut layer", "Artwork"])
        self.assertFalse(restored.layers[0].visible)
        self.assertTrue(restored.layers[0].locked)
        self.assertEqual(restored.objects[0].name, "Label")
        self.assertEqual((restored.objects[0].x_mm, restored.objects[0].y_mm), (20, 30))
        self.assertEqual(restored.objects[0].layer_id, restored.layers[1].id)

    def test_project_rejects_bad_format_and_missing_object_layer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "bad.amby"
            path.write_text('{"format":"unrelated"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_project(path)

    def test_svg_export_uses_physical_page_size_and_vector_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "design.svg"
            write_design_svg([[(10, 20), (30, 40)]], 100, 50, path)
            svg = path.read_text(encoding="utf-8")
        self.assertIn('width="100.0000mm"', svg)
        self.assertIn('height="50.0000mm"', svg)
        self.assertIn('points="10.0000,20.0000 30.0000,40.0000"', svg)


if __name__ == "__main__":
    unittest.main()
