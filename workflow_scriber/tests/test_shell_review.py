import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber.extract import Extraction
from workflow_scriber.shell import review_cycle
from workflow_scriber.tests._fixtures import (
    FakeCompleter, library_bundle, library_workflows, scripted_console, write_library,
)

JUDGE_REPLY = json.dumps({"scribbles": [
    {"id": "explorer_open", "replay": "Clicks the taskbar button.", "caution": ""},
    {"id": "explorer_delete", "replay": "Sends {DELETE}.", "caution": "Acts on focus."},
]})

TARGET = "workflow_scriber.shell.review_cycle"


class KeepScribblesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec_dir = write_library(Path(tmp.name))
        for name in ("context.json", "llm_responses.json", "evaluation.json"):
            (self.rec_dir / name).write_text("{}", encoding="utf-8")

    def bundle(self):
        return json.loads((self.rec_dir / "scribbles.json").read_text(encoding="utf-8"))

    def workflows(self):
        return sorted(path.name for path in (self.rec_dir / "workflows").iterdir())

    def test_keep_one_deletes_the_other(self):
        removed = review_cycle.keep_scribbles(self.rec_dir, ["explorer_open"])
        self.assertEqual(removed, ["explorer_delete"])
        self.assertEqual([s["id"] for s in self.bundle()["scribbles"]], ["explorer_open"])
        self.assertEqual(self.workflows(), ["explorer_open.json"])

    def test_keep_all_deletes_nothing(self):
        removed = review_cycle.keep_scribbles(
            self.rec_dir, ["explorer_open", "explorer_delete"]
        )
        self.assertEqual(removed, [])
        self.assertEqual(len(self.workflows()), 2)

    def test_keep_none_empties_the_bundle(self):
        removed = review_cycle.keep_scribbles(self.rec_dir, [])
        self.assertEqual(sorted(removed), ["explorer_delete", "explorer_open"])
        self.assertEqual(self.bundle()["scribbles"], [])
        self.assertEqual(self.workflows(), [])

    def test_other_artifacts_survive(self):
        review_cycle.keep_scribbles(self.rec_dir, [])
        for name in ("scribbles.json", "context.json", "llm_responses.json", "evaluation.json"):
            self.assertTrue((self.rec_dir / name).is_file(), name)

    def test_stale_replayed_copy_is_deleted_too(self):
        stale = self.rec_dir / "workflows" / "explorer_delete.replayed.json"
        stale.write_text("{}", encoding="utf-8")
        review_cycle.keep_scribbles(self.rec_dir, ["explorer_open"])
        self.assertEqual(self.workflows(), ["explorer_open.json"])

    def test_bundle_order_is_preserved(self):
        review_cycle.keep_scribbles(self.rec_dir, ["explorer_delete", "explorer_open"])
        self.assertEqual(
            [s["id"] for s in self.bundle()["scribbles"]],
            ["explorer_open", "explorer_delete"],
        )


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec_dir = write_library(Path(tmp.name))
        for name in ("context.json", "llm_responses.json"):
            (self.rec_dir / name).write_text("{}", encoding="utf-8")
        self.result = Extraction(
            recording_id="case1", card={}, bundle=library_bundle(),
            workflows=library_workflows(),
        )

    def run_cycle(self, answers, *replies):
        ui, out = scripted_console(*answers)
        with patch(f"{TARGET}.make_completer",
                   return_value=(FakeCompleter(*replies), "test-model")), \
             patch(f"{TARGET}.extract_file", return_value=(self.rec_dir, self.result)):
            review_cycle.run(ui, Path("case1.json"))
        return out.getvalue()

    def kept_ids(self):
        bundle = json.loads((self.rec_dir / "scribbles.json").read_text(encoding="utf-8"))
        return [s["id"] for s in bundle["scribbles"]]

    def test_lists_the_files_it_wrote(self):
        text = self.run_cycle(["all"], JUDGE_REPLY)
        for name in ("scribbles.json", "evaluation.json", "context.json"):
            self.assertIn(str(self.rec_dir / name), text)
        self.assertIn(str(self.rec_dir / "workflows" / "explorer_open.json"), text)

    def test_shows_the_judge_analysis_then_keeps_the_selection(self):
        text = self.run_cycle(["1"], JUDGE_REPLY)
        self.assertIn("Clicks the taskbar button.", text)
        self.assertIn("Acts on focus.", text)
        self.assertIn("Kept 1, deleted 1.", text)
        self.assertEqual(self.kept_ids(), ["explorer_open"])
        self.assertFalse((self.rec_dir / "workflows" / "explorer_delete.json").exists())

    def test_shows_the_state_a_scribble_needs(self):
        text = self.run_cycle(["all"], JUDGE_REPLY)
        self.assertIn(
            "needs:   File Explorer open and focused, with one file selected.", text
        )

    def test_none_discards_every_workflow(self):
        text = self.run_cycle(["none"], JUDGE_REPLY)
        self.assertIn("Kept 0, deleted 2.", text)
        self.assertEqual(self.kept_ids(), [])

    def test_unavailable_judge_does_not_block_approval(self):
        text = self.run_cycle(["all"], "{}", "{}")
        self.assertIn("Judge unavailable:", text)
        self.assertIn("Kept 2, deleted 0.", text)
        payload = json.loads((self.rec_dir / "evaluation.json").read_text(encoding="utf-8"))
        self.assertFalse(payload["available"])
        self.assertTrue(payload["error"])

    def test_failed_extraction_writes_nothing(self):
        ui, out = scripted_console()
        with patch(f"{TARGET}.make_completer",
                   return_value=(FakeCompleter(), "test-model")), \
             patch(f"{TARGET}.extract_file", side_effect=ValueError("no valid answer")):
            review_cycle.run(ui, Path("case1.json"))
        text = out.getvalue()
        self.assertIn("No scribbles written.", text)
        self.assertIn("no valid answer", text)
        self.assertFalse((self.rec_dir / "evaluation.json").exists())
        self.assertEqual(len(self.kept_ids()), 2)


if __name__ == "__main__":
    unittest.main()