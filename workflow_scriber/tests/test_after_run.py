"""A recorded agent run becomes a proposal, and a conversation a human can reopen."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from workflow_scriber import after_run, extract as extract_module
from workflow_scriber.tests._fixtures import flow, valid_response, write_library

DECISIONS = json.dumps({"decisions": [
    {"scribble": "open_file_explorer", "reuse": "case1/explorer_open"}]})
#: A reuse of something the library does not hold, which validation refuses and dedup re-asks.
BAD_REUSE = json.dumps({"decisions": [
    {"scribble": "open_file_explorer", "reuse": "case1/nope"}]})


class FakeScribe:
    """A ScribeAgent double: real message objects, replies handed out in order."""

    model = "test-model"

    def __init__(self, *replies):
        self.messages = [SystemMessage(content="you write scribbles")]
        self.replies = list(replies)
        self.prompts = []

    def chat(self, text):
        self.prompts.append(text)
        self.messages.append(HumanMessage(content=text))
        reply = self.replies.pop(0) if self.replies else "{}"
        self.messages.append(AIMessage(content=reply))
        return reply


class AfterRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "library"
        self.root.mkdir(parents=True)
        self.journey = Path(self.tmp.name) / "agent_run.json"
        self.agent = None
        chains = patch.object(extract_module, "CHAINS_DIR", Path(self.tmp.name) / "chains")
        chains.start()
        self.addCleanup(chains.stop)

    def propose(self, *replies):
        self.journey.write_text(json.dumps(flow()), encoding="utf-8")
        self.agent = FakeScribe(valid_response_json(), *replies)
        return after_run.propose(self.journey, self.agent, library=self.root, chains=[])

    def bundle(self, proposal):
        path = proposal.out_dir / "scribbles.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_a_run_becomes_a_proposal_awaiting_a_human(self):
        proposal = self.propose(json.dumps({"decisions": []}))
        recorded = self.bundle(proposal)["proposal"]
        self.assertEqual(recorded["by"], "agent")
        self.assertFalse(recorded["reviewed"])
        self.assertEqual(sorted(proposal.scribbles),
                         ["explorer_create_folder", "open_file_explorer"])
        self.assertTrue((proposal.out_dir / "workflows" / "open_file_explorer.json").is_file())

    def test_the_conversation_survives_the_run(self):
        proposal = self.propose(json.dumps({"decisions": []}))
        stored = json.loads((proposal.out_dir / after_run.MESSAGES).read_text(encoding="utf-8"))
        self.assertEqual(len(stored), len(self.agent.messages))
        self.assertEqual([item["type"] for item in stored].count("ai"), len(self.agent.prompts))

    def test_reopening_hands_back_the_agent_that_wrote_the_proposal(self):
        proposal = self.propose(json.dumps({"decisions": []}))
        with patch.object(after_run, "make_chat_model", return_value=(object(), "test-model")):
            again = after_run.reopened(proposal.out_dir)
        self.assertEqual(again.model, "test-model")
        self.assertEqual(len(again.messages), len(self.agent.messages))
        self.assertIsNone(after_run.reopened(self.root / "not_written_yet"),
                          "a proposal with no conversation cannot be reopened")
        with patch.object(after_run, "make_chat_model", side_effect=RuntimeError("no key")):
            self.assertIsNone(after_run.reopened(proposal.out_dir))

    def test_pending_holds_a_proposal_until_a_human_looks_at_it(self):
        proposal = self.propose(json.dumps({"decisions": []}))
        self.assertEqual(after_run.pending(self.root), [proposal.out_dir])
        after_run.mark_reviewed(proposal.out_dir)
        self.assertEqual(after_run.pending(self.root), [])
        recorded = self.bundle(proposal)["proposal"]
        self.assertTrue(recorded["reviewed"])
        self.assertIn("reviewed_at", recorded)

    def test_the_agent_is_not_asked_about_duplicates_when_the_library_is_empty(self):
        self.propose(json.dumps({"decisions": []}))
        self.assertEqual([p for p in self.agent.prompts if "ALREADY IN THE LIBRARY" in p], [])

    def test_a_library_duplicate_is_shown_with_its_score_before_anything_is_written(self):
        write_library(self.root)
        proposal = self.propose(DECISIONS)
        asked = [p for p in self.agent.prompts if "ALREADY IN THE LIBRARY" in p]
        self.assertEqual(len(asked), 1)
        self.assertIn("case1/explorer_open (match 1.00)", asked[0])
        self.assertEqual(proposal.scribbles, ["explorer_create_folder"],
                         "a reused scribble writes no new workflow")
        self.assertFalse((proposal.out_dir / "workflows" / "open_file_explorer.json").exists())
        self.assertEqual(proposal.refused, [])

    def test_a_refused_dedup_answer_is_left_on_the_proposal_for_the_reviewer(self):
        write_library(self.root)
        proposal = self.propose(BAD_REUSE, BAD_REUSE)
        self.assertTrue(any("case1/nope" in error for error in proposal.refused),
                        "the reason reaches the reviewer, not just the conversation")
        self.assertEqual(self.bundle(proposal)["proposal"]["dedup_refused"], proposal.refused)
        self.assertIn("open_file_explorer", proposal.scribbles,
                      "a refusal must not silently delete the proposal it refused")
        replies = json.loads((proposal.out_dir / "llm_responses.json").read_text(encoding="utf-8"))
        self.assertEqual(replies.count(BAD_REUSE), 2)

    def test_reopening_rebuilds_the_extraction_the_review_needs(self):
        proposal = self.propose(DECISIONS)
        again = after_run.open_proposal(proposal.out_dir)
        self.assertEqual(again.recording_id, proposal.out_dir.name)
        self.assertEqual(sorted(again.workflows),
                         ["explorer_create_folder", "open_file_explorer"])
        self.assertEqual(len(again.responses), len(self.agent.prompts))
        self.assertEqual([a["n"] for a in again.normalized["actions"]], list(range(1, 11)),
                         "the recording is still there to ground a chain edit")
        self.assertEqual(again.bundle["proposal"]["reviewed"], False)

    def test_a_moved_flow_leaves_the_scribbles_readable(self):
        proposal = self.propose(DECISIONS)
        self.journey.unlink()
        again = after_run.open_proposal(proposal.out_dir)
        self.assertEqual([a["n"] for a in again.normalized["actions"]], [])
        self.assertEqual(len(again.bundle["scribbles"]), 2)

    def test_a_flow_that_cannot_be_read_writes_nothing(self):
        self.journey.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            after_run.propose(self.journey, FakeScribe(), library=self.root, chains=[])
        self.assertEqual(list(self.root.iterdir()), [])


def valid_response_json():
    return json.dumps(valid_response())


if __name__ == "__main__":
    unittest.main()
