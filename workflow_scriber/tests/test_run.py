import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import run as run_module
from workflow_scriber.tests._fixtures import _click, _key


def result(ok=True, end_state=None, reason="", steps=None):
    return {
        "flow": "x", "ok": ok, "steps": steps if steps is not None else [], "log": ["ran"],
        "stopped_at": None if ok else 1, "reason": reason, "unverified": [],
        "end_state": end_state, "pruned_copy": None,
    }


#: The screen the chain finds when it looks after its last step.
MEASURED = {
    "summary": "", "windows": [{"name": "Explorer"}], "focus": {"name": "File list"},
    "elements": [{"selector": "name:New", "name": "New", "automation_id": "idNew"}],
}


class DelayTest(unittest.TestCase):
    def test_chain_default_and_step_override(self):
        self.assertEqual(run_module.chain_delay({}), 1.0)
        self.assertEqual(run_module.chain_delay({"chain": {"step_delay": 4}}), 4.0)
        self.assertEqual(run_module.chain_delay({"chain": {"step_delay": "soon"}}), 1.0)
        self.assertEqual(run_module.step_delay({"delay_s": 9}, 1.0), 9.0)
        self.assertEqual(run_module.step_delay({"delay_s": None}, 2.0), 2.0)
        self.assertEqual(run_module.step_delay({"delay_s": -3}, 2.0), 0.0)


class ChainFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.chains = Path(tmp.name) / "chains"
        self.chains.mkdir()
        patcher = patch.object(run_module, "CHAINS_DIR", self.chains)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.write("authored.json", "login_then_open")

    def write(self, name, inner_name, *steps):
        payload = {"chain": {"id": "c", "name": inner_name}, "steps": [
            {"n": n, "recording": "case1", "scribble": sid,
             "workflow": f"workflows/{sid}.json", "title": sid.upper()}
            for n, sid in enumerate(steps, start=1)
        ]}
        path = self.chains / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_found_by_file_stem(self):
        self.assertEqual(run_module.chain_file("authored"), self.chains / "authored.json")

    def test_found_by_the_name_written_in_it(self):
        self.assertEqual(run_module.chain_file("login_then_open"), self.chains / "authored.json")

    def test_found_by_absolute_path(self):
        self.assertEqual(
            run_module.chain_file(str(self.chains / "authored.json")),
            self.chains / "authored.json",
        )

    def test_an_unknown_name_is_not_a_chain(self):
        self.assertIsNone(run_module.chain_file("nothing_like_it"))

    def test_a_broken_file_is_readable_as_nothing(self):
        (self.chains / "broken.json").write_text("{", encoding="utf-8")
        self.assertEqual(run_module.read_json(self.chains / "broken.json"), {})


class RunChainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.chains = self.root / "chains"
        self.chains.mkdir()
        self.library = self.root / "library"
        for sid in ("a", "b"):
            path = self.library / "case1" / "workflows" / f"{sid}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"actions": []}), encoding="utf-8")
        self.steps = []
        patches = [
            patch.object(run_module, "CHAINS_DIR", self.chains),
            patch.object(run_module, "LIBRARY_DIR", self.library),
            patch.object(run_module.replay, "run_flow", self.record),
            patch.object(run_module, "measure", lambda: dict(MEASURED)),
            patch.object(run_module.time, "sleep", self.note_delay),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, flow):
        self.steps.append(flow)
        return getattr(self, f"outcome{len(self.steps)}", result(end_state={
            "summary": "", "windows": [{"name": "Explorer"}], "focus": {"name": "File list"},
            "elements": [{"selector": "name:New"}],
        }))

    def note_delay(self, seconds):
        self.steps.append(f"sleep {seconds}")

    def write_chain(self, *step_dicts, **chain_fields):
        payload = {"chain": {"id": "c", "name": "c", **chain_fields}, "steps": list(step_dicts)}
        path = self.chains / "case.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def step(self, n, sid, **extra):
        return {"n": n, "recording": "case1", "scribble": sid,
                "workflow": f"workflows/{sid}.json", "title": sid.upper(), **extra}

    def test_every_step_runs_in_order_with_a_settle_between(self):
        path = self.write_chain(self.step(1, "a", delay_s=3), self.step(2, "b"), step_delay=0.5)
        report = run_module.run_chain(path)
        self.assertTrue(report["ok"])
        self.assertEqual(report["total"], 2)
        self.assertEqual(self.steps, [
            self.library / "case1" / "workflows/a.json", "sleep 3.0",
            self.library / "case1" / "workflows/b.json", "sleep 0.5",
        ])
        self.assertEqual(report["end_state"]["focus"]["name"], "File list")

    def test_the_chain_end_state_is_measured_after_the_run(self):
        path = self.write_chain(self.step(1, "a"), self.step(2, "b"))
        self.outcome1 = result(end_state={"summary": "", "windows": [], "focus": None,
                                          "elements": [{"selector": "name:One"}]})
        report = run_module.run_chain(path, settle=False)
        self.assertEqual(report["steps"][0]["result"]["end_state"]["elements"][0]["selector"],
                         "name:One")
        self.assertEqual(report["end_state"]["elements"][0]["selector"], "name:New")

    def test_a_failing_step_stops_the_chain_and_says_why(self):
        path = self.write_chain(self.step(1, "a"), self.step(2, "b"))
        self.outcome2 = result(ok=False, reason="action 1 (click_element): no candidate reached",
                               end_state=None)
        report = run_module.run_chain(path, settle=False)
        self.assertFalse(report["ok"])
        self.assertEqual(report["stopped_at"], 2)
        self.assertIn("step 2 (B)", report["reason"])
        self.assertIn("no candidate reached", report["reason"])
        self.assertEqual(len(report["steps"]), 2)
        self.assertEqual(report["end_state"], MEASURED, "the stopped screen is still measured")

    def test_the_screen_is_compared_with_the_end_state_the_step_recorded(self):
        path = self.write_chain(self.step(1, "a", end_state={
            "summary": "Explorer at the Desktop folder.",
            "windows": [{"name": "Desktop - File Explorer"}],
            "focus": {"name": "Items row"},
            "elements": [{"name": "New"}, {"name": "This PC"}],
        }))
        diff = run_module.run_chain(path, settle=False)["diff"]
        self.assertEqual(diff, [
            'the window "Desktop - File Explorer" is not on screen',
            'focus is on "File list", not on "Items row"',
            '1 of 2 recorded controls not on screen: "This PC"',
        ])

    def test_a_screen_that_holds_the_recorded_end_state_reports_no_difference(self):
        path = self.write_chain(self.step(1, "a", end_state={
            "summary": "Explorer open.", "windows": [{"name": "Explorer"}],
            "focus": {"name": "File list"}, "elements": [{"name": "New"}],
        }))
        report = run_module.run_chain(path, settle=False)
        self.assertEqual(report["diff"], [])
        self.assertEqual(report["expected"]["summary"], "Explorer open.")

    def test_a_step_with_nothing_recorded_cannot_be_checked(self):
        report = run_module.run_chain(self.write_chain(self.step(1, "a")), settle=False)
        self.assertEqual(report["diff"], [
            "the recorded end state names no window, focus or control, so it cannot be checked"])

    def test_a_desktop_too_busy_to_read_still_reports_the_run(self):
        def blocked():
            raise RuntimeError("uia is busy")

        with patch.object(run_module, "measure", blocked):
            report = run_module.run_chain(self.write_chain(self.step(1, "a")), settle=False)
        self.assertTrue(report["ok"])
        self.assertEqual(report["diff"], ["the end state could not be measured"])

    def test_a_missing_workflow_is_reported_not_run(self):
        path = self.write_chain({"n": 1, "recording": "case1", "scribble": "gone",
                                 "workflow": "workflows/gone.json"})
        report = run_module.run_chain(path, settle=False)
        self.assertFalse(report["ok"])
        self.assertIn("workflow is missing", report["reason"])
        self.assertEqual(self.steps, [])

    def test_an_empty_chain_reports_itself(self):
        report = run_module.run_chain(self.write_chain(), settle=False)
        self.assertFalse(report["ok"])
        self.assertEqual(report["reason"], "the chain has no steps")

    def test_callbacks_see_each_step_and_each_wait(self):
        path = self.write_chain(self.step(1, "a", delay_s=2), self.step(2, "b"), step_delay=0.5)
        seen, waits = [], []
        run_module.run_chain(path, on_step=lambda s, i, t: seen.append((i, t, s["title"])),
                             on_settle=waits.append)
        self.assertEqual(seen, [(1, 2, "A"), (2, 2, "B")])
        self.assertEqual(waits, [2.0, 0.5], "the last step settles before the screen is measured")


class RunScribbleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.flow = Path(tmp.name) / "explorer_open.json"
        self.flow.write_text(json.dumps({
            "session": {"id": "case1/explorer_open"},
            "workflow": {"id": "explorer_open", "title": "Open File Explorer"},
            "actions": [_click(1, "File Explorer"), _key(2, "{ENTER}")],
        }), encoding="utf-8")
        patcher = patch.object(run_module.replay, "run_flow", return_value=result(steps=[
            {"n": 1, "tool": "click_element", "ok": True, "selector": "name:File Explorer",
             "checked": True, "tried": [{"selector": "name:File Explorer", "outcome": "ok"}],
             "output": "Clicked element: 1/1", "attempts": 1},
        ]))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reports_what_it_ran(self):
        report = run_module.run_scribble(self.flow)
        self.assertEqual(report["kind"], "scribble")
        self.assertEqual(report["name"], "explorer_open")
        self.assertTrue(report["ok"])

    def test_a_workflow_without_metadata_falls_back_to_the_file_name(self):
        plain = self.flow.with_name("plain.json")
        plain.write_text(json.dumps({"actions": []}), encoding="utf-8")
        self.assertEqual(run_module.run_scribble(plain)["name"], "plain")


if __name__ == "__main__":
    unittest.main()
