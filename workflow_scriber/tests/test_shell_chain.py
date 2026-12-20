import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber.extract import LIBRARY_DIR
from workflow_scriber.shell import chain_cycle
from workflow_scriber.shell.catalog import Scribble
from workflow_scriber.tests._fixtures import scripted_console


def _scribble(sid, start_elements, end_elements):
    path = LIBRARY_DIR / "case1" / "workflows" / f"{sid}.json"
    return Scribble(
        recording="case1", id=sid, title=sid.replace("_", " ").title(),
        description="", actions=1, path=path, requires="",
        start_state={"summary": "", "elements": start_elements},
        end_state={"summary": "after", "elements": end_elements},
    )


def _element(name, requirement="present"):
    return {
        "control_type": "ListItemControl", "name": name,
        "automation_id": f"id-{name}", "window_title": "App",
        "requirement": requirement,
    }


class BuildChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.entries = [
            _scribble("start", [_element("taskbar")], [_element("open")]),
            _scribble("next", [_element("open")], [_element("profile")]),
            _scribble("anywhere", [], []),
            _scribble("needs_elsewhere", [_element("elsewhere")], []),
        ]
        self.patches = [
            patch.object(chain_cycle, "CHAINS_DIR", self.dir),
            patch("workflow_scriber.shell.catalog.scribbles", return_value=self.entries),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_build_save_and_decline_run(self):
        ui, out = scripted_console("1", "1", "", "2", "my_chain", "n")
        chain_cycle.run(ui)
        self.assertIn("Make sure the screen is initially set to", out.getvalue())
        self.assertIn("Not chainable from here:", out.getvalue())
        self.assertIn("needs_elsewhere", out.getvalue())
        self.assertIn("missing present: 'elsewhere'", out.getvalue())
        files = list(self.dir.glob("*.json"))
        self.assertEqual(len(files), 1)
        data = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(data["chain"]["name"], "my_chain")
        self.assertEqual(data["chain"]["step_delay"], 2.0)
        self.assertEqual([s["scribble"] for s in data["steps"]], ["start", "next"])

    def test_pop_last_scribble(self):
        ui, _ = scripted_console("1", "1", "p", "", "", "popped", "n")
        chain_cycle.run(ui)
        data = json.loads(next(self.dir.glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual([s["scribble"] for s in data["steps"]], ["start"])

    def test_delay_prompt_validates_input(self):
        ui, out = scripted_console("1", "", "abc", "-1", "3", "timed", "n")
        chain_cycle.run(ui)
        self.assertIn("Enter a number of seconds.", out.getvalue())
        self.assertIn("Delay cannot be negative.", out.getvalue())
        data = json.loads(next(self.dir.glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(data["chain"]["step_delay"], 3.0)

    def test_invalid_choice_is_rejected(self):
        ui, out = scripted_console("1", "99", "", "", "x", "n")
        chain_cycle.run(ui)
        self.assertIn("Enter 1–", out.getvalue())
        data = json.loads(next(self.dir.glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(len(data["steps"]), 1)


class RunChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.library = Path(self.tmp.name) / "library"
        self.chain = {
            "chain": {"id": "c", "name": "c", "created": "now", "scriber": "0.8.0",
                      "step_delay": 0.5},
            "steps": [
                {"n": 1, "recording": "r", "scribble": "a", "workflow": "workflows/a.json",
                 "title": "A", "start_state": {"summary": "initial", "elements": []},
                 "end_state": {}},
                {"n": 2, "recording": "r", "scribble": "b", "workflow": "workflows/b.json",
                 "title": "B", "start_state": {}, "end_state": {}},
            ],
        }
        (self.dir / "chain.json").write_text(json.dumps(self.chain), encoding="utf-8")
        self.sleep_patch = patch.object(chain_cycle.time, "sleep")
        self.replay_patch = patch.object(chain_cycle.replay, "replay")
        self.patches = [
            patch.object(chain_cycle, "CHAINS_DIR", self.dir),
            patch.object(chain_cycle, "LIBRARY_DIR", self.library),
            self.sleep_patch,
            self.replay_patch,
        ]
        for item in self.patches[:2]:
            item.start()
            self.addCleanup(item.stop)
        self.sleep = self.sleep_patch.start()
        self.addCleanup(self.sleep_patch.stop)
        self.replay = self.replay_patch.start()
        self.addCleanup(self.replay_patch.stop)

    def test_runs_steps_with_countdown_and_gap(self):
        self.replay.return_value = 0
        ui, out = scripted_console("1", "y")
        chain_cycle.run_chain(ui)
        self.assertIn("5...", out.getvalue())
        self.assertEqual(self.replay.call_count, 2)
        self.assertEqual(
            [call.args[0] for call in self.replay.call_args_list],
            [self.library / "r" / "workflows/a.json",
             self.library / "r" / "workflows/b.json"],
        )
        self.assertEqual(self.sleep.call_count, 6)
        self.assertEqual(self.sleep.call_args_list[-1].args, (0.5,))

    def test_stops_immediately_on_failure(self):
        self.replay.side_effect = [0, 1]
        ui, out = scripted_console("1", "y")
        chain_cycle.run_chain(ui)
        self.assertIn("Chain stopped at step 2", out.getvalue())
        self.assertEqual(self.replay.call_count, 2)
        self.assertEqual(self.sleep.call_count, 6)

    def test_cancelled_before_start(self):
        ui, _ = scripted_console("1", "n")
        chain_cycle.run_chain(ui)
        self.replay.assert_not_called()


    def step(self, n, sid, **extra):
        return {
            "n": n, "recording": "r", "scribble": sid, "workflow": f"workflows/{sid}.json",
            "title": sid.upper(), "start_state": {}, "end_state": {}, **extra,
        }

    def written(self, *steps):
        path = self.dir / "authored.json"
        payload = {"chain": {"id": "c", "name": "c", "step_delay": 0.5}, "steps": list(steps)}
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def waits(self):
        """The sleeps that are step gaps, not the five-second countdown."""
        return [call.args[0] for call in self.sleep.call_args_list if call.args != (1,)]

    def test_each_step_waits_the_time_it_asked_for(self):
        self.replay.return_value = 0
        path = self.written(self.step(1, "a", delay_s=4), self.step(2, "b"))
        ui, out = scripted_console("y")
        chain_cycle.run_chain(ui, path)
        self.assertEqual(self.waits(), [4.0])
        self.assertIn("settling 4s before the next step", out.getvalue())

    def test_a_step_that_said_nothing_uses_the_chain_default(self):
        self.replay.return_value = 0
        path = self.written(self.step(1, "a"), self.step(2, "b", delay_s=0))
        ui, _ = scripted_console("y")
        chain_cycle.run_chain(ui, path)
        self.assertEqual(self.waits(), [0.5])

    def test_a_wait_that_is_not_a_number_falls_back(self):
        self.replay.return_value = 0
        path = self.written(self.step(1, "a", delay_s="until it loads"), self.step(2, "b"))
        ui, _ = scripted_console("y")
        chain_cycle.run_chain(ui, path)
        self.assertEqual(self.waits(), [0.5])


if __name__ == "__main__":
    unittest.main()
