import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import extract as extract_module
from workflow_scriber.extract import Extraction
from workflow_scriber.shell import review_cycle
from workflow_scriber.tests._fixtures import (
    FakeAgent, FakeCompleter, library_bundle, library_workflows, planned_flow,
    scripted_console, write_library,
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


class ChainPruningTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.chains = Path(tmp.name) / "chains"
        self.chains.mkdir()
        self.rec_dir = Path(tmp.name) / "case1"
        patcher = patch.object(extract_module, "CHAINS_DIR", self.chains)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_chain(self, *scribbles):
        payload = {
            "chain": {"id": "chain_case1", "name": "case1"},
            "steps": [
                {"n": n, "recording": "case1", "scribble": sid,
                 "workflow": f"workflows/{sid}.json"}
                for n, sid in enumerate(scribbles, start=1)
            ],
        }
        (self.chains / "case1.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )
        return payload

    def steps(self):
        data = json.loads((self.chains / "case1.json").read_text(encoding="utf-8"))
        return [step["scribble"] for step in data["steps"]]

    def test_a_deleted_scribble_is_removed_from_the_chain(self):
        self.write_chain("explorer_open", "explorer_delete", "explorer_close")
        dropped = review_cycle.prune_chain(self.rec_dir, ["explorer_delete"])
        self.assertEqual(dropped, 1)
        self.assertEqual(self.steps(), ["explorer_open", "explorer_close"])

    def test_a_chain_that_nothing_left_runs_is_deleted(self):
        self.write_chain("explorer_open")
        self.assertEqual(review_cycle.prune_chain(self.rec_dir, ["explorer_open"]), 1)
        self.assertFalse((self.chains / "case1.json").exists())

    def test_a_recording_that_declared_nothing_has_no_chain_to_prune(self):
        self.assertEqual(review_cycle.prune_chain(self.rec_dir, ["explorer_open"]), 0)
        self.assertEqual(list(self.chains.iterdir()), [])

    def test_approving_everything_leaves_the_chain_as_written(self):
        self.write_chain("explorer_open", "explorer_delete")
        self.assertEqual(review_cycle.prune_chain(self.rec_dir, []), 0)
        self.assertEqual(self.steps(), ["explorer_open", "explorer_delete"])


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec_dir = write_library(Path(tmp.name))
        for name in ("context.json", "llm_responses.json"):
            (self.rec_dir / name).write_text("{}", encoding="utf-8")
        self.chains = Path(tmp.name) / "chains"
        self.chains.mkdir()
        patcher = patch.object(extract_module, "CHAINS_DIR", self.chains)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.result = Extraction(
            recording_id="case1", card={}, bundle=library_bundle(),
            workflows=library_workflows(),
        )

    def run_cycle(self, answers, *replies):
        ui, out = scripted_console(*answers)
        with patch(f"{TARGET}.make_agent", return_value=FakeAgent(*replies)), \
             patch(f"{TARGET}.make_completer",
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


    def test_a_declared_plan_is_shown_with_the_step_it_could_not_find(self):
        self.result.bundle["chain"] = [
            {"step": 1, "intent": "open explorer", "scribble": "explorer_open",
             "actions": [1], "wait_s": 4},
            {"step": 2, "intent": "sign in",
             "unobserved": "no password was ever typed"},
        ]
        text = self.run_cycle(["3", "all"], JUDGE_REPLY)
        self.assertIn("1. open explorer -> explorer_open (then 4s)", text)
        self.assertIn("2. sign in -> NOT OBSERVED: no password was ever typed", text)

    def test_deleting_a_step_narrows_the_saved_chain(self):
        (self.chains / "case1.json").write_text(json.dumps({
            "chain": {"id": "chain_case1"},
            "steps": [
                {"n": 1, "recording": "case1", "scribble": "explorer_open",
                 "workflow": "workflows/explorer_open.json"},
                {"n": 2, "recording": "case1", "scribble": "explorer_delete",
                 "workflow": "workflows/explorer_delete.json"},
            ],
        }), encoding="utf-8")
        text = self.run_cycle(["1"], JUDGE_REPLY)
        self.assertIn("Chain shortened by 1 deleted step(s).", text)
        data = json.loads((self.chains / "case1.json").read_text(encoding="utf-8"))
        self.assertEqual([s["scribble"] for s in data["steps"]], ["explorer_open"])


if __name__ == "__main__":
    unittest.main()