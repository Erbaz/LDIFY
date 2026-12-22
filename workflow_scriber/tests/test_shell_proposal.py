"""Reviewing a proposal an agent left: read it, ask about it, keep what stands."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import after_run, extract as extract_module
from workflow_scriber.shell import chat_cycle, proposal_cycle
from workflow_scriber.tests._fixtures import (
    FakeAgent, scripted_console, write_library,
)

REFUSAL = "explorer_open is kept beside case1/explorer_delete but the descriptions agree"


class ProposalReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rec_dir = write_library(self.root)
        (self.rec_dir / "llm_responses.json").write_text("[]", encoding="utf-8")
        self.chains = self.root / "chains"
        self.chains.mkdir()
        self.asks = []
        patches = [
            patch.object(extract_module, "CHAINS_DIR", self.chains),
            patch.object(after_run, "LIBRARY_DIR", self.root),
            patch.object(after_run, "reopened", return_value=FakeAgent()),
            patch.object(chat_cycle, "converse", self.converse),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def converse(self, console, agent, extraction, out_dir):
        self.asks.append((agent, extraction, out_dir))
        console.say("(asked about the proposal)")

    def propose(self, **proposal):
        marked = {"by": "agent", "at": "2026-12-20T10:00:00", "reviewed": False, **proposal}
        path = self.rec_dir / "scribbles.json"
        bundle = json.loads(path.read_text(encoding="utf-8"))
        bundle["proposal"] = marked
        path.write_text(json.dumps(bundle), encoding="utf-8")
        return bundle

    def recorded(self):
        return json.loads((self.rec_dir / "scribbles.json").read_text(encoding="utf-8"))

    def review(self, *answers):
        ui, out = scripted_console(*answers)
        proposal_cycle.run(ui)
        return out.getvalue()

    def test_an_empty_queue_says_so_and_prompts_nothing(self):
        self.propose(reviewed=True)
        self.assertIn("No agent run is waiting for review.", self.review())

    def test_the_proposal_is_shown_with_the_library_answer_it_never_got(self):
        self.propose(dedup_refused=[REFUSAL])
        text = self.review("1", "all")
        self.assertIn("Delete a file  (2026-12-20T10:00:00)", text)
        self.assertIn("case1 - Delete a file", text)
        self.assertIn(f"- {REFUSAL}", text)
        self.assertIn("Open File Explorer", text)

    def test_the_agent_that_wrote_it_is_the_one_asked(self):
        self.propose()
        self.review("1", "all")
        agent, extraction, out_dir = self.asks[0]
        self.assertIsInstance(agent, FakeAgent)
        self.assertEqual(out_dir, self.rec_dir)
        self.assertEqual(extraction.recording_id, "case1")
        self.assertEqual(sorted(extraction.workflows), ["explorer_delete", "explorer_open"])

    def test_keeping_one_deletes_the_other_and_leaves_the_queue(self):
        self.propose()
        text = self.review("1", "1")
        self.assertIn("Kept 1, deleted 1.", text)
        self.assertEqual([s["id"] for s in self.recorded()["scribbles"]], ["explorer_open"])
        self.assertFalse((self.rec_dir / "workflows" / "explorer_delete.json").exists())
        self.assertEqual(after_run.pending(self.root), [])
        self.assertTrue(self.recorded()["proposal"]["reviewed"])

    def test_a_conversation_that_cannot_be_reopened_does_not_stop_the_review(self):
        self.propose()
        with patch.object(after_run, "reopened", return_value=None):
            text = self.review("1", "all")
        self.assertIn("cannot be reopened", text)
        self.assertEqual(self.asks, [])
        self.assertTrue(self.recorded()["proposal"]["reviewed"])

    def test_a_deletion_shortens_the_saved_chain(self):
        self.propose()
        (self.chains / "case1.json").write_text(json.dumps({
            "chain": {"id": "chain_case1"},
            "steps": [
                {"n": 1, "recording": "case1", "scribble": "explorer_open",
                 "workflow": "workflows/explorer_open.json"},
                {"n": 2, "recording": "case1", "scribble": "explorer_delete",
                 "workflow": "workflows/explorer_delete.json"},
            ],
        }), encoding="utf-8")
        text = self.review("1", "1")
        self.assertIn("Chain shortened by 1 deleted step(s).", text)
        data = json.loads((self.chains / "case1.json").read_text(encoding="utf-8"))
        self.assertEqual([step["scribble"] for step in data["steps"]], ["explorer_open"])

    def test_a_folder_with_nothing_in_it_stays_for_a_human_to_delete(self):
        self.propose()
        bundle = self.recorded()
        bundle["scribbles"] = []
        (self.rec_dir / "scribbles.json").write_text(json.dumps(bundle), encoding="utf-8")
        self.assertIn("Nothing readable in case1", self.review("1"))
        self.assertEqual(after_run.pending(self.root), [self.rec_dir])

    def test_cancelling_the_menu_leaves_the_proposal_pending(self):
        self.propose()
        ui, out = scripted_console("")
        proposal_cycle.run(ui)
        self.assertIn("Review which?", out.getvalue())
        self.assertEqual(self.asks, [])
        self.assertEqual(after_run.pending(self.root), [self.rec_dir])


if __name__ == "__main__":
    unittest.main()
