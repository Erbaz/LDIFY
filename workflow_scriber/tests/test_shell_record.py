import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber.shell import record_cycle
from workflow_scriber.tests._fixtures import scripted_console

TARGET = "workflow_scriber.shell.record_cycle"
ONE_ACTION = [{"n": 1, "tool": "press_key", "args": {"key": "a"}}]


class RecordCycleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.declared = None
        patcher = patch("workflow_scriber.flows.RECORDED_FLOWS_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []

    def run_cycle(self, answers, actions=None, watch=None):
        ui, out = scripted_console(*answers)
        recorded = ONE_ACTION if actions is None else actions

        def default_watch(path, **kwargs):
            self.calls.append("watch")
            self.declared = kwargs.get("declared")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"session": {}, "actions": recorded}), encoding="utf-8"
            )
            return 0

        with patch(f"{TARGET}.console_window", return_value=42), \
             patch(f"{TARGET}.minimize_all",
                   side_effect=lambda: self.calls.append("minimize")), \
             patch(f"{TARGET}.restore",
                   side_effect=lambda hwnd: self.calls.append(("restore", hwnd))), \
             patch("workflow_scriber.watcher.watch", watch or default_watch):
            result = record_cycle.run(ui)
        return result, out.getvalue()

    def test_desktop_cleared_before_watching_terminal_restored_after(self):
        path, _ = self.run_cycle(["case9", "", "y"])
        self.assertEqual(self.calls, ["minimize", "watch", ("restore", 42)])
        self.assertEqual(path, self.dir / "case9.json")

    def test_terminal_restored_when_watch_fails(self):
        def boom(path, **kwargs):
            self.calls.append("watch")
            raise OSError("hook failed")

        with self.assertRaises(OSError):
            self.run_cycle(["case9", ""], watch=boom)
        self.assertEqual(self.calls, ["minimize", "watch", ("restore", 42)])

    def test_bare_name_gets_the_json_suffix(self):
        path, _ = self.run_cycle(["case9", "", "y"])
        self.assertEqual(path.name, "case9.json")

    def test_empty_name_is_stamped(self):
        path, _ = self.run_cycle(["", "", "y"])
        self.assertRegex(path.name, r"^workflow_\d{8}_\d{6}\.json$")

    def test_no_actions_offers_no_extraction(self):
        result, text = self.run_cycle(["case9", "", "y"], actions=[])
        self.assertIsNone(result)
        self.assertIn("No actions recorded", text)

    def test_declining_extraction_keeps_the_recording(self):
        result, _ = self.run_cycle(["case9", "", "n"])
        self.assertIsNone(result)
        self.assertTrue((self.dir / "case9.json").is_file())

    def test_accepting_extraction_returns_the_recording(self):
        result, _ = self.run_cycle(["case9", "", "y"])
        self.assertEqual(result, self.dir / "case9.json")

    def test_the_plan_is_collected_before_the_desktop_is_cleared(self):
        ui_out = self.run_cycle(["case9", "open the profile", "sign in", "", "y"])[1]
        self.assertIn("What are you going to do?", ui_out)
        self.assertEqual(self.declared, ["open the profile", "sign in"])

    def test_an_undeclared_recording_passes_nothing(self):
        self.run_cycle(["case9", "", "y"])
        self.assertEqual(self.declared, [])


class WatchSessionTest(unittest.TestCase):
    def test_declared_steps_are_written_into_the_session_block(self):
        from workflow_scriber.watcher import _write_session

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "flow.json"
            _write_session([], path, "s_1", "now",
                           [{"n": 1, "intent": "open chrome"},
                            {"n": 2, "intent": "  "}])
            session = json.loads(path.read_text(encoding="utf-8"))["session"]
        self.assertEqual(session["declared"], [{"n": 1, "intent": "open chrome"}])


if __name__ == "__main__":
    unittest.main()