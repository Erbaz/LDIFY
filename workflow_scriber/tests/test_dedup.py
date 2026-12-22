import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from workflow_scriber.decisions import Decision, read, refusals
from workflow_scriber.dedup import apply, library_entries, run
from workflow_scriber.extract import Extraction
from workflow_scriber.shell.catalog import scribbles
from workflow_scriber.tests.test_scribble_matcher import WINDOW, click, element

REUSED = {"id": "open", "title": "Open File Explorer", "description": "Opens Explorer.",
          "workflow": "workflows/open.json", "start_state": {}, "end_state": {}}


class Chat:
    """A scribe agent double handing out answers, remembering what it was shown."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self, text):
        self.prompts.append(text)
        return self.replies.pop(0) if self.replies else "{}"


class DedupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "library"
        self.rec = self.root / "case1"
        (self.rec / "workflows").mkdir(parents=True)
        self.actions = [click(1, "New"), click(2, "Close", tool="press_key", key="{ESC}")]
        (self.rec / "workflows" / "open.json").write_text(
            json.dumps({"session": {}, "workflow": dict(REUSED), "actions": self.actions}),
            encoding="utf-8")
        bundle = {
            "recording_id": "case1",
            "scribbles": [dict(REUSED, actions=[1, 2], requires="",
                               start_state={}, end_state={}, steps=[])],
        }
        (self.rec / "scribbles.json").write_text(json.dumps(bundle), encoding="utf-8")
        self.entries = scribbles(self.root)

        self.flow = {"actions": self.actions}
        self.chain_file = {
            "chain": {"id": "chain_agent_run", "name": "again", "step_delay": 1.0},
            "steps": [{"n": 1, "recording": "agent_run", "scribble": "again",
                       "workflow": "workflows/again.json", "title": "Again",
                       "start_state": {}, "end_state": {}}],
        }
        self.extraction = Extraction(
            recording_id="agent_run", card={},
            bundle={"recording": {"title": "A run"}, "source_flow": "agent_run.json",
                    "scribbles": [{"id": "again", "title": "Again", "actions": [1, 2],
                                   "description": "Opens Explorer.", "requires": "",
                                   "start_state": {}, "end_state": {}}],
                    "chain": [{"step": 1, "intent": "open", "scribble": "again",
                               "actions": [1, 2]}]},
            workflows={"again": {"session": {}, "workflow": {"id": "again",
                                                             "description": "Opens Explorer."},
                                 "actions": self.actions}},
            responses=[], chain=self.chain_file, normalized={}, raw=self.flow)

    def test_the_library_the_agent_sees_excludes_the_recording_itself(self):
        named = library_entries(self.entries, "agent_run")
        self.assertEqual(list(named), ["case1/open"])
        self.assertEqual(library_entries(self.entries, "case1"), {})

    def test_reuse_writes_no_new_workflow_and_moves_the_chain_step(self):
        chat = Chat(json.dumps({"decisions": [
            {"scribble": "again", "reuse": "case1/open"}]}))
        errors = run(chat, self.extraction, self.entries)
        self.assertEqual(errors, [])
        self.assertEqual(self.extraction.bundle["scribbles"], [])
        self.assertEqual(self.extraction.workflows, {})
        step = self.extraction.chain["steps"][0]
        self.assertEqual((step["recording"], step["scribble"]), ("case1", "open"))
        self.assertEqual(step["workflow"], "workflows/open.json")
        self.assertEqual(step["title"], "Open File Explorer")
        self.assertEqual(self.extraction.bundle["chain"][0]["scribble"], "open")
        self.assertIn("ALREADY IN THE LIBRARY", chat.prompts[0])
        self.assertIn("case1/open (match 1.00)", chat.prompts[0])

    def test_keeping_both_without_a_difference_is_refused_then_applied(self):
        same = json.dumps({"decisions": [{"scribble": "again", "reuse": ""}]})
        fixed = json.dumps({"decisions": [{"scribble": "again", "reuse": "", "descriptions": {
            "again": "Opens Explorer from a desktop shortcut.",
            "case1/open": "Opens Explorer from the taskbar."}}]})
        chat = Chat(same, fixed)
        errors = run(chat, self.extraction, self.entries)
        self.assertEqual(errors, [])
        self.assertIn("the two descriptions say the same thing", chat.prompts[1])
        kept = self.extraction.bundle["scribbles"][0]
        self.assertEqual(kept["description"], "Opens Explorer from a desktop shortcut.")
        self.assertEqual(
            self.extraction.workflows["again"]["workflow"]["description"],
            "Opens Explorer from a desktop shortcut.")
        approved = json.loads((self.rec / "workflows" / "open.json").read_text(encoding="utf-8"))
        self.assertEqual(approved["workflow"]["description"], "Opens Explorer from the taskbar.")
        stored = json.loads((self.rec / "scribbles.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["scribbles"][0]["description"], "Opens Explorer from the taskbar.")
        history = json.loads((self.rec / "llm_responses.json").read_text(encoding="utf-8"))
        self.assertIn("dedup rewrite of case1/open", history[0])

    def test_an_answer_that_is_not_json_is_refused(self):
        chat = Chat("I think it is fine")
        errors = run(chat, self.extraction, self.entries)
        self.assertTrue(errors)
        self.assertIn("contains no JSON object", chat.prompts[1])
        self.assertEqual(len(self.extraction.bundle["scribbles"]), 1, "nothing was applied")

    def test_a_reuse_of_a_name_the_library_does_not_hold_is_refused(self):
        answer = json.dumps({"decisions": [{"scribble": "again", "reuse": "nowhere/ghost"}]})
        errors = run(Chat(answer, answer), self.extraction, self.entries)
        self.assertIn("which the library does not hold", errors[0])
        self.assertEqual(len(self.extraction.bundle["scribbles"]), 1)

    def test_an_empty_library_asks_nothing(self):
        chat = Mock(side_effect=AssertionError("the agent was asked for nothing"))
        self.assertEqual(run(chat, self.extraction, []), [])
        chat.assert_not_called()

    def test_read_reports_what_it_could_not_make_of(self):
        self.assertEqual(read('{"decisions": [{"reuse": "case1/open"}]}')
                         [1], "every decision needs a scribble id")
        self.assertEqual(read("{}")[1], 'the answer has no "decisions" list')

    def test_answering_for_a_scribble_that_was_not_proposed_is_refused(self):
        decisions = [Decision(scribble="ghost", reuse="case1/open")]
        errors = refusals(decisions, {}, {}, library_entries(self.entries, "agent_run"))
        self.assertIn("'ghost' is not one of the proposed scribbles", errors)


if __name__ == "__main__":
    unittest.main()
