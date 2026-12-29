import json
import tempfile
import unittest
from pathlib import Path

from file_manager.organizer import (
    category_for,
    move_suggestions,
    suggest_moves,
    undo_last_batch,
)


class FileManagerTests(unittest.TestCase):
    def test_suggestions_only_include_visible_top_level_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "report.pdf").write_text("document", encoding="utf-8")
            (root / ".hidden.txt").write_text("hidden", encoding="utf-8")
            (root / "folder").mkdir()
            (root / "folder" / "nested.png").write_text("image", encoding="utf-8")

            suggestions = suggest_moves([("Documents", root)])

            self.assertEqual(len(suggestions), 1)
            self.assertEqual(suggestions[0].category, "Documents")
            self.assertEqual(
                suggestions[0].destination,
                root / "Sorted" / "Documents" / "report.pdf",
            )

    def test_unknown_extensions_are_other(self):
        self.assertEqual(category_for(Path("archive.custom")), "Other")

    def test_move_batch_can_be_undone_and_is_journaled(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            journal = root / "history.json"
            source = root / "photo.jpg"
            source.write_bytes(b"photo")
            suggestion = suggest_moves([("Pictures", root)])[0]

            moved, errors = move_suggestions([suggestion], journal)

            self.assertEqual((moved, errors), (1, []))
            self.assertFalse(source.exists())
            self.assertTrue(suggestion.destination.exists())
            history = json.loads(journal.read_text(encoding="utf-8"))
            self.assertEqual(history["batches"][-1]["moves"][0]["state"], "moved")

            restored, errors = undo_last_batch(journal)

            self.assertEqual((restored, errors), (1, []))
            self.assertTrue(source.exists())
            self.assertFalse(suggestion.destination.exists())

    def test_existing_destination_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.jpg"
            source.write_bytes(b"new")
            destination = root / "Sorted" / "Images" / "photo.jpg"
            destination.parent.mkdir(parents=True)
            destination.write_bytes(b"existing")

            suggestions = suggest_moves([("Pictures", root)])

            self.assertEqual(
                suggestions[0].destination.name,
                "photo (2).jpg",
            )
            moved, errors = move_suggestions(suggestions, root / "history.json")

            self.assertEqual((moved, errors), (1, []))
            self.assertEqual(destination.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
