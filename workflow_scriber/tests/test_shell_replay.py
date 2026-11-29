import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber.shell import catalog, replay_cycle
from workflow_scriber.tests._fixtures import scripted_console, write_library

TARGET = "workflow_scriber.shell.replay_cycle"


class ResolveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = Path(tmp.name)
        self.rec_dir = write_library(self.library)
        self.entries = catalog.scribbles(self.library)

    def resolve(self, answer, *follow_up):
        ui, out = scripted_console(answer, *follow_up)
        return replay_cycle._resolve(ui, answer, self.entries), out.getvalue()

    def test_number(self):
        entry, _ = self.resolve("2")
        self.assertEqual(entry.id, "explorer_delete")

    def test_id(self):
        entry, _ = self.resolve("explorer_open")
        self.assertEqual(entry.path, self.rec_dir / "workflows" / "explorer_open.json")

    def test_number_out_of_range(self):
        entry, text = self.resolve("9")
        self.assertIsNone(entry)
        self.assertIn("No scribble 9.", text)

    def test_unknown_name(self):
        entry, text = self.resolve("nope")
        self.assertIsNone(entry)
        self.assertIn("No scribble or file named", text)

    def test_path_outside_the_library(self):
        other = self.library / "loose.json"
        other.write_text("{}", encoding="utf-8")
        entry, _ = self.resolve(str(other))
        self.assertEqual(entry.path, other)
        self.assertEqual(entry.title, "loose")

    def test_ambiguous_id_asks_which_recording(self):
        write_library(self.library, "case2")
        entries = catalog.scribbles(self.library)
        ui, out = scripted_console("explorer_open", "2")
        entry = replay_cycle._resolve(ui, "explorer_open", entries)
        self.assertEqual(entry.recording, "case2")
        self.assertIn("matches more than one recording", out.getvalue())


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = Path(tmp.name)
        self.rec_dir = write_library(self.library)

    def run_cycle(self, *answers):
        ui, out = scripted_console(*answers)
        with patch(f"{TARGET}.catalog.scribbles",
                   return_value=catalog.scribbles(self.library)):
            replay_cycle.run(ui)
        return out.getvalue()

    def test_empty_library_says_so(self):
        ui, out = scripted_console()
        with patch(f"{TARGET}.catalog.scribbles", return_value=[]):
            replay_cycle.run(ui)
        self.assertIn("No scribbles to replay yet.", out.getvalue())

    def test_empty_answer_cancels(self):
        text = self.run_cycle("")
        self.assertIn("case1/explorer_open", text)
        self.assertNotIn("Replay finished.", text)

    def test_declining_the_confirmation_does_not_replay(self):
        text = self.run_cycle("1", "n")
        self.assertIn("From any state, opens File Explorer", text)
        self.assertIn("Replay Open File Explorer?", text)
        self.assertNotIn("Replay finished.", text)

    def test_shows_the_stored_judge_note(self):
        (self.rec_dir / "evaluation.json").write_text(json.dumps({"scribbles": [
            {"id": "explorer_open", "replay": "Clicks the taskbar button.",
             "caution": "The taskbar button must be pinned."},
        ]}), encoding="utf-8")
        text = self.run_cycle("1", "n")
        self.assertIn("Clicks the taskbar button.", text)
        self.assertIn("The taskbar button must be pinned.", text)

    def run_with_stub(self, *answers):
        """Replay is stubbed in sys.modules so the suite never imports UIA."""
        stub = types.ModuleType("workflow_scriber.replay")
        stub.replay = Mock(return_value=0)
        with patch.dict(sys.modules, {"workflow_scriber.replay": stub}):
            text = self.run_cycle(*answers)
        return text, stub.replay

    def test_required_state_is_shown_and_asked_about(self):
        text, replay = self.run_with_stub("2", "n")
        self.assertIn("Needs: File Explorer open and focused, with one file selected.", text)
        self.assertIn("Is that state on screen now?", text)
        self.assertIn("Not replaying. Set that state up first.", text)
        replay.assert_not_called()

    def test_confirming_the_required_state_replays(self):
        text, replay = self.run_with_stub("2", "y")
        replay.assert_called_once_with(
            self.rec_dir / "workflows" / "explorer_delete.json"
        )
        self.assertIn("Replay finished.", text)

    def test_a_scribble_that_needs_nothing_keeps_the_plain_confirm(self):
        text, replay = self.run_with_stub("1", "y")
        self.assertNotIn("Needs:", text)
        self.assertIn("Replay Open File Explorer?", text)
        replay.assert_called_once()


if __name__ == "__main__":
    unittest.main()