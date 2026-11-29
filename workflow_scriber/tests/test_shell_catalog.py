import json
import tempfile
import unittest
from pathlib import Path

from workflow_scriber.shell import catalog

from workflow_scriber.tests._fixtures import write_library


class ScribblesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = Path(tmp.name)

    def test_missing_library_is_empty(self):
        self.assertEqual(catalog.scribbles(self.library / "nope"), [])

    def test_empty_library_is_empty(self):
        self.assertEqual(catalog.scribbles(self.library), [])

    def test_lists_both_scribbles(self):
        rec_dir = write_library(self.library)
        entries = catalog.scribbles(self.library)
        self.assertEqual([e.id for e in entries], ["explorer_open", "explorer_delete"])
        self.assertEqual(entries[0].recording, "case1")
        self.assertEqual(entries[0].actions, 1)
        self.assertEqual(entries[0].path, rec_dir / "workflows" / "explorer_open.json")
        self.assertIn("case1/explorer_open", entries[0].label)
        self.assertIn("[1 actions]", entries[0].label)

    def test_workflow_deleted_by_approval_is_not_listed(self):
        rec_dir = write_library(self.library)
        (rec_dir / "workflows" / "explorer_delete.json").unlink()
        self.assertEqual([e.id for e in catalog.scribbles(self.library)], ["explorer_open"])

    def test_replayed_copies_are_not_listed(self):
        rec_dir = write_library(self.library)
        (rec_dir / "workflows" / "explorer_open.replayed.json").write_text("{}", encoding="utf-8")
        self.assertEqual(len(catalog.scribbles(self.library)), 2)

    def test_corrupt_bundle_is_skipped(self):
        rec_dir = write_library(self.library)
        (rec_dir / "scribbles.json").write_text("not json", encoding="utf-8")
        self.assertEqual(catalog.scribbles(self.library), [])

    def test_recordings_are_ordered(self):
        write_library(self.library, "zeta")
        write_library(self.library, "alpha")
        self.assertEqual(
            [e.recording for e in catalog.scribbles(self.library)],
            ["alpha", "alpha", "zeta", "zeta"],
        )

    def test_requires_is_read(self):
        write_library(self.library)
        entries = catalog.scribbles(self.library)
        self.assertEqual(entries[0].requires, "")
        self.assertEqual(
            entries[1].requires, "File Explorer open and focused, with one file selected."
        )

    def test_workflow_metadata_overrides_bundle(self):
        rec_dir = write_library(self.library)
        path = rec_dir / "workflows" / "explorer_delete.json"
        flow = json.loads(path.read_text(encoding="utf-8"))
        flow["workflow"]["prerequisite"] = "Explorer showing a folder, file focused."
        flow["workflow"]["title"] = "Delete the selected item"
        path.write_text(json.dumps(flow), encoding="utf-8")
        entries = catalog.scribbles(self.library)
        self.assertEqual(entries[1].requires, "Explorer showing a folder, file focused.")
        self.assertEqual(entries[1].title, "Delete the selected item")

    def test_legacy_workflow_falls_back_to_bundle(self):
        rec_dir = write_library(self.library)
        path = rec_dir / "workflows" / "explorer_delete.json"
        flow = json.loads(path.read_text(encoding="utf-8"))
        del flow["workflow"]
        path.write_text(json.dumps(flow), encoding="utf-8")
        entries = catalog.scribbles(self.library)
        self.assertEqual(
            entries[1].requires, "File Explorer open and focused, with one file selected."
        )
        self.assertEqual(entries[1].title, "Delete the selected file")

    def test_a_bundle_without_requires_still_lists(self):
        rec_dir = write_library(self.library)
        bundle = json.loads((rec_dir / "scribbles.json").read_text(encoding="utf-8"))
        for item in bundle["scribbles"]:
            del item["requires"]
        (rec_dir / "scribbles.json").write_text(json.dumps(bundle), encoding="utf-8")
        for path in (rec_dir / "workflows").glob("*.json"):
            flow = json.loads(path.read_text(encoding="utf-8"))
            flow.pop("workflow", None)
            path.write_text(json.dumps(flow), encoding="utf-8")
        entries = catalog.scribbles(self.library)
        self.assertEqual(len(entries), 2)
        self.assertEqual([e.requires for e in entries], ["", ""])


class NotesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec_dir = write_library(Path(tmp.name))

    def test_no_evaluation_is_empty(self):
        self.assertEqual(catalog.notes(self.rec_dir), {})

    def test_notes_are_keyed_by_id(self):
        (self.rec_dir / "evaluation.json").write_text(json.dumps({
            "scribbles": [
                {"id": "explorer_open", "replay": "Clicks the taskbar button.", "caution": ""},
            ],
        }), encoding="utf-8")
        notes = catalog.notes(self.rec_dir)
        self.assertEqual(notes["explorer_open"]["replay"], "Clicks the taskbar button.")

    def test_corrupt_evaluation_is_empty(self):
        (self.rec_dir / "evaluation.json").write_text("{", encoding="utf-8")
        self.assertEqual(catalog.notes(self.rec_dir), {})


if __name__ == "__main__":
    unittest.main()