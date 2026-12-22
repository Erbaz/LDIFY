import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import run as run_module
from workflow_scriber import service as service_module
from workflow_scriber.tests._fixtures import write_library

END_STATE = {
    "summary": "File Explorer open.",
    "windows": [{"name": "This PC - File Explorer", "control_type": "WindowControl"}],
    "focus": {"name": "Items row", "control_type": "ListControl"},
    "elements": [{"selector": "name:New"}, {"selector": "name:Up"}],
}


def step(n, tool="click_element", ok=True, checked=True, output="Clicked element: 1/1",
         tried=None, attempts=1):
    return {
        "n": n, "tool": tool, "ok": ok, "selector": "name:File Explorer" if ok else None,
        "checked": checked if tool != "press_key" else None,
        "tried": tried if tried is not None else [
            {"selector": "name:File Explorer", "outcome": "ok"} if ok else
            {"selector": "name:File Explorer", "outcome": "failed: Element not found"}
        ],
        "output": output, "attempts": attempts,
    }


def flow_result(ok=True, steps=None, end_state=END_STATE, reason=""):
    return {
        "flow": "x", "ok": ok, "steps": steps if steps is not None else [step(1)],
        "log": [], "stopped_at": None if ok else 1,
        "reason": reason or ("" if ok else "action 1 (click_element): none of the 1 candidate(s) "
                                           "reached the recorded element"),
        "unverified": [], "end_state": end_state if ok else None, "pruned_copy": None,
    }


class ServiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root / "library"
        self.chains = self.root / "chains"
        self.chains.mkdir()
        write_library(self.library)
        self.outcomes = []
        self.flow_results = []
        patches = [
            patch.object(service_module, "LIBRARY_DIR", self.library),
            patch.object(run_module, "LIBRARY_DIR", self.library),
            patch.object(run_module, "CHAINS_DIR", self.chains),
            patch.object(run_module.replay, "run_flow", self.run_flow),
            patch.object(run_module, "measure", lambda: END_STATE),
            patch.object(run_module.time, "sleep"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_flow(self, flow):
        self.outcomes.append(flow)
        return self.flow_results.pop(0) if self.flow_results else flow_result()

    def set_results(self, *results):
        self.flow_results = list(results)

    def write_chain(self, *steps, **chain):
        payload = {"chain": {"id": "c", "name": chain.get("name", "case1_chain"),
                             "step_delay": chain.get("step_delay", 1)},
                   "steps": [
            {"n": n, "recording": "case1", "scribble": sid, "title": title,
             "workflow": f"workflows/{sid}.json",
             "start_state": {"summary": "Explorer is open and focused."}}
            for n, (sid, title) in enumerate(steps, start=1)
        ]}
        if chain.get("end_state"):
            payload["steps"][-1]["end_state"] = chain["end_state"]
        (self.chains / "case1.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_describe_lists_what_each_one_does_and_needs(self):
        text = service_module.describe()
        self.assertIn("- explorer_open", text)
        self.assertIn("does: From any state, opens File Explorer from the taskbar.", text)
        self.assertIn("needs: File Explorer open and focused, with one file selected.", text)

    def test_describe_holds_back_the_mechanics(self):
        text = service_module.describe()
        for leak in ("selector", "workflows/", "name:File Explorer", "id:profileCardButton"):
            self.assertNotIn(leak, text)

    def test_describe_offers_chains_with_their_steps(self):
        self.write_chain(("explorer_open", "Open Explorer"), ("explorer_delete", "Delete it"))
        text = service_module.describe()
        self.assertIn("CHAINS", text)
        self.assertIn("- case1_chain: Open Explorer -> Delete it", text)
        self.assertIn("needs: Explorer is open and focused.", text)

    def test_an_empty_library_says_so(self):
        with patch.object(service_module, "LIBRARY_DIR", self.root / "nothing"), \
             patch.object(run_module, "CHAINS_DIR", self.root / "nothing"):
            self.assertIn("no scribbles or chains", service_module.describe())

    def test_calling_a_scribble_reports_each_action_and_the_measured_state(self):
        self.set_results(flow_result(steps=[step(1), step(2, tool="press_key",
                                                  output="Pressed key: {DELETE}")]))
        text = service_module.call("explorer_delete")
        self.assertIn("RAN explorer_delete (scribble, 2 actions).", text)
        self.assertIn("[1] click_element ok, candidate 1 of 1 (recorded element confirmed)", text)
        self.assertIn("[2] press_key ok", text)
        self.assertIn("focus 'Items row'", text)
        self.assertIn("2 identifiable element(s)", text)
        self.assertIn("A `differs:` line means", text)

    def test_a_chain_that_lands_elsewhere_says_how_it_differs(self):
        self.write_chain(("explorer_open", "Open Explorer"), end_state={
            "summary": "The folder is deleted.",
            "windows": [{"name": "Missing - File Explorer"}],
            "focus": {"name": "Recycle Bin"}, "elements": [],
        })
        text = service_module.call("case1")
        self.assertIn("end state the routine recorded: The folder is deleted.", text)
        self.assertIn('differs: the window "Missing - File Explorer" is not on screen', text)
        self.assertIn('differs: focus is on "Items row", not on "Recycle Bin"', text)

    def test_a_chain_that_lands_where_it_was_recorded_says_that_too(self):
        self.write_chain(("explorer_open", "Open Explorer"), end_state={
            "summary": "File Explorer open.", "windows": END_STATE["windows"],
            "focus": END_STATE["focus"], "elements": [],
        })
        self.assertIn("the screen holds every window, focused control and element",
                      service_module.call("case1"))

    def test_a_candidate_ladder_that_failed_says_so(self):
        self.set_results(flow_result(ok=False, steps=[step(
            1, ok=False, attempts=3, tried=[
                {"selector": "id:share", "outcome": "skipped: nothing on screen answers to it"},
                {"selector": "name:Share", "outcome": "failed: Element not found"},
            ])]))
        text = service_module.call("explorer_open")
        self.assertIn("FAILED after 2 of 3 candidate(s)", text)
        self.assertIn("nothing on screen answers to it", text)
        self.assertIn("end state NOT measured", text)

    def test_an_unconfirmed_element_is_flagged(self):
        self.set_results(flow_result(steps=[step(1, checked=False)]))
        self.assertIn("not confirmed, nothing recorded to compare against",
                      service_module.call("explorer_open"))

    def test_calling_a_chain_runs_its_steps_in_order(self):
        self.write_chain(("explorer_open", "Open Explorer"), ("explorer_delete", "Delete it"))
        self.set_results(flow_result(), flow_result())
        text = service_module.call("case1")
        self.assertIn("RAN case1_chain (chain, 2 of 2 steps attempted).", text)
        self.assertIn("step 1: Open Explorer - ok", text)
        self.assertIn("step 2: Delete it - ok", text)
        self.assertEqual(self.outcomes, [
            self.library / "case1" / "workflows/explorer_open.json",
            self.library / "case1" / "workflows/explorer_delete.json",
        ])

    def test_a_chain_that_stops_says_where(self):
        self.write_chain(("explorer_open", "Open Explorer"), ("explorer_delete", "Delete it"))
        self.set_results(flow_result(), flow_result(ok=False))
        text = service_module.call("case1")
        self.assertIn("2 of 2 steps attempted", text)
        self.assertIn("step 2: Delete it - FAILED", text)
        self.assertIn("stopped: step 2 (Delete it)", text)

    def test_a_name_the_library_does_not_have(self):
        text = service_module.call("make_me_a_coffee")
        self.assertIn("No scribble or chain is called 'make_me_a_coffee'", text)
        self.assertIn("explorer_open", text)

    def test_an_empty_name_asks_for_one(self):
        self.assertIn("Nothing to run", service_module.call("   "))

    def test_a_recording_prefixed_name_finds_the_scribble(self):
        self.set_results(flow_result())
        self.assertIn("RAN explorer_open", service_module.call("case1/explorer_open"))

    def test_exactly_two_tools_are_exposed(self):
        self.assertEqual([tool.name for tool in service_module.TOOLS],
                         ["get_scribbles_and_chains", "call_scribble_or_chain"])

    def test_the_tools_are_callable_objects(self):
        self.set_results(flow_result())
        text = service_module.call_scribble_or_chain.invoke({"name": "explorer_open"})
        self.assertIn("RAN explorer_open", text)
        self.assertIn("SCRIBBLES", service_module.get_scribbles_and_chains.invoke({}))


if __name__ == "__main__":
    unittest.main()
