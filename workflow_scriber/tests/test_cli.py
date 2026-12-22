"""The command line, including ``scribe``: the post-run proposal without the agent."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber import __main__ as cli
from workflow_scriber import after_run, llm
from workflow_scriber.extract import Extraction

SCRIBBLE = {"id": "notepad_open", "title": "Open Notepad", "actions": [1],
            "description": "Opens Notepad from the Windows search box.", "requires": ""}


class FakeAgent:
    model = "test-model"

    def chat(self, text):
        return "{}"


class ParserTest(unittest.TestCase):
    def test_flow_argument_is_optional(self):
        self.assertIsNone(cli.build_parser().parse_args(["extract"]).flow)
        self.assertEqual(cli.build_parser().parse_args(["extract", "a.json"]).flow, "a.json")

    def test_scribe_names_a_flow_but_defaults_to_the_newest(self):
        self.assertIsNone(cli.build_parser().parse_args(["scribe"]).flow)
        self.assertEqual(cli.build_parser().parse_args(["scribe", "agent_1.json"]).flow,
                         "agent_1.json")

    def test_watch_still_takes_its_own_options(self):
        self.assertTrue(cli.build_parser().parse_args(["watch", "--events"]).events)


class ScribeCommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out_dir = Path(tmp.name) / "library" / "agent_1"
        self.journey = Path(tmp.name) / "agent_1.json"
        self.journey.write_text(json.dumps({"session": {"id": "a_1"}, "actions": []}),
                                encoding="utf-8")

    def scribe(self, refused=(), error=None, scribbles=(SCRIBBLE,)):
        """Run the command with the model's answer stood in for; returns code, output, calls."""
        bundle = {"scribbles": [dict(item) for item in scribbles],
                  "recording": {"title": "Open Notepad"}}
        extraction = Extraction("agent_1", {}, bundle, {}, [], None, {}, {})
        proposal = after_run.Proposal(self.out_dir, extraction, list(refused))
        called = Mock(return_value=proposal, side_effect=error)
        out = io.StringIO()
        with patch.object(after_run, "propose", called), \
             patch.object(cli, "flow_path", return_value=self.journey), \
             patch.object(llm, "make_agent", return_value=FakeAgent()), redirect_stdout(out):
            code = cli.main(["scribe", "agent_1.json"])
        return code, out.getvalue(), called

    def test_it_scribes_the_named_run_and_points_at_the_review(self):
        code, text, called = self.scribe()
        self.assertEqual(code, 0)
        self.assertEqual(called.call_args[0][0], self.journey)
        self.assertIn("Asking test-model for scribbles in agent_1.json", text)
        self.assertIn("Proposal awaiting review", text)
        self.assertIn("Open Notepad  [1 actions]", text)
        self.assertIn("needs: nothing on screen to start", text)
        self.assertIn("5) Review what an agent proposed", text)

    def test_nothing_new_to_keep_says_so(self):
        code, text, _ = self.scribe(scribbles=[])
        self.assertEqual(code, 0)
        self.assertIn("The library already does everything this run did", text)
        self.assertIn("Proposal awaiting review", text)

    def test_a_refused_library_check_is_said_loudly(self):
        code, text, _ = self.scribe(refused=["open_file_explorer reuses 'case1/nope'"])
        self.assertEqual(code, 0)
        self.assertIn("library check left unanswered: open_file_explorer reuses", text)

    def test_a_missing_recording_is_reported_before_the_model_is_asked(self):
        out = io.StringIO()
        with patch.object(after_run, "propose") as propose, \
             patch.object(cli, "flow_path", return_value=self.journey.parent / "gone.json"), \
             redirect_stdout(out):
            code = cli.main(["scribe", "gone.json"])
        self.assertEqual(code, 1)
        propose.assert_not_called()
        self.assertIn("No recorded run to read", out.getvalue())

    def test_the_answer_the_model_refused_to_give_is_reported(self):
        code, text, _ = self.scribe(error=ValueError("the LLM returned no valid answer"))
        self.assertEqual(code, 1)
        self.assertIn("No proposal written.\nthe LLM returned no valid answer", text)


if __name__ == "__main__":
    unittest.main()
