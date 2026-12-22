import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber.agent_capture import AgentRunRecorder
from workflow_scriber.fingerprint import Fingerprint
from workflow_scriber.normalize import normalize
from workflow_scriber.snapshot import DiscoveredElement

WINDOW = {"title": "Docs - File Explorer", "pid": 100, "process": "explorer.exe"}
FOCUS = {"control_type": "EditControl", "name": "Search box", "automation_id": "",
         "class_name": "Edit", "pid": 100, "is_password": False}


def _el(name, control_type="ButtonControl", **kw):
    rect = kw.get("rect", (0, 0, 20, 20))
    fingerprint = Fingerprint(
        control_type=control_type, name=name,
        automation_id=kw.get("automation_id", ""), class_name=kw.get("class_name", ""),
        rect=rect, pid=kw.get("pid", 100), is_password=False,
    )
    return DiscoveredElement(
        selector=f"name:{name}", rect=rect, fingerprint=fingerprint,
        control_type=control_type, depth=3, window_title=WINDOW["title"], window_pid=100,
    )


class FakeIndex:
    """A state memory that never touches UIA: a fixed element list and counted captures."""

    def __init__(self, elements):
        self.elements = list(elements)
        self.captures = 0

    def capture(self, label=""):
        self.captures += 1
        return len(self.elements)


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "agent_run.json"
        self.index = FakeIndex([_el("New"), _el("New", rect=(30, 0, 50, 20)),
                                _el("Settings", control_type="EditControl")])
        patches = [
            patch("workflow_scriber.agent_capture._foreground", return_value=WINDOW),
            patch("workflow_scriber.agent_capture._with_process", return_value=WINDOW),
            patch("workflow_scriber.agent_capture.focused_element", return_value=FOCUS),
            patch("workflow_scriber.state.focused_element", return_value=FOCUS),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def recorder(self):
        return AgentRunRecorder(out=self.out, index=self.index, task="make a folder")

    def start(self, recorder, name, args):
        recorder.on_tool_start({"name": name}, json.dumps(args), inputs=args)

    def end(self, recorder, name):
        recorder.on_tool_end("ok", name=name)

    def test_a_click_is_recorded_with_the_screen_on_both_sides(self):
        recorder = self.recorder()
        self.start(recorder, "click_element", {"selector": "name:New", "double_click": True})
        self.assertEqual(recorder.records, [], "the record waits for the after-state")
        self.assertEqual(self.index.captures, 1, "the aim is captured before the tool runs")
        self.end(recorder, "click_element")
        action = json.loads(self._written(recorder))["actions"][0]
        self.assertEqual(action["tool"], "click_element")
        self.assertTrue(action["args"]["double_click"])
        self.assertEqual(action["args"]["selector"], "name:New")
        self.assertEqual(action["element"]["name"], "New")
        self.assertEqual(action["focus"], FOCUS)
        self.assertEqual(action["state_before"]["elements"][0]["name"], "New")
        self.assertEqual(action["state_after"]["focus"], FOCUS)
        self.assertEqual(self.index.captures, 2)

    def _written(self, recorder):
        path = recorder.finish()
        self.assertEqual(path, self.out)
        return path.read_text(encoding="utf-8")

    def test_the_agent_s_own_selector_leads_the_ladder(self):
        recorder = self.recorder()
        self.start(recorder, "click_element", {"selector": "name:New"})
        self.end(recorder, "click_element")
        selectors = recorder.records[0].args["selectors"]
        self.assertEqual(selectors[0], "name:New")
        self.assertIn("name:New", selectors)

    def test_the_tool_s_own_reply_is_kept_as_the_action_s_result(self):
        recorder = self.recorder()
        self.start(recorder, "click_element", {"selector": "name:New"})
        recorder.on_tool_end(
            "Selector is not correct: element not found for 'name:New'.\n"
            "Try exploring the accessibility tree\nFOCUSED: ...",
            name="click_element",
        )
        action = json.loads(self._written(recorder))["actions"][0]
        self.assertEqual(action["result"],
                         "Selector is not correct: element not found for 'name:New'.")
        self.assertEqual(normalize({"actions": [action]})["actions"][0]["result"], action["result"])

    def test_only_the_sentence_about_the_action_survives_the_screen_dump_after_it(self):
        recorder = self.recorder()
        self.start(recorder, "click_element", {"selector": "name:New"})
        recorder.on_tool_end("Clicked element: name:New\n" + "interactable: name:New\n" * 40,
                             name="click_element")
        self.assertEqual(recorder.records[0].result, "Clicked element: name:New")

    def test_index_selector_resolves_the_nth_element_of_its_kind(self):
        recorder = self.recorder()
        self.start(recorder, "click_element", {"selector": "name:New,index:1"})
        self.end(recorder, "click_element")
        self.assertEqual(recorder.records[0].element["rect"]["left"], 30)

    def test_typed_text_is_kept_as_one_action_with_its_text(self):
        recorder = self.recorder()
        self.start(recorder, "type_text", {"selector": "name:Settings", "text": "invoice"})
        self.end(recorder, "type_text")
        action = recorder.records[0]
        self.assertEqual(action.args["text"], "invoice")
        self.assertEqual(action.element["control_type"], "EditControl")
        spans = normalize({"actions": [vars(action)]})["typing_spans"]
        self.assertEqual([span["text"] for span in spans], ["invoice"])

    def test_a_key_press_needs_no_element(self):
        recorder = self.recorder()
        self.start(recorder, "press_key", {"key": "{ENTER}"})
        self.end(recorder, "press_key")
        self.assertEqual(recorder.records[0].args, {"key": "{ENTER}"})
        self.assertIsNone(recorder.records[0].element)

    def test_reading_tools_are_not_actions(self):
        recorder = self.recorder()
        self.start(recorder, "get_interactable_elements", {"scope": "desktop"})
        self.end(recorder, "get_interactable_elements")
        self.assertEqual(self.index.captures, 0)
        self.assertIsNone(recorder.finish())

    def test_a_library_call_is_one_replay_action_and_hides_its_verbs(self):
        recorder = self.recorder()
        self.start(recorder, "call_scribble_or_chain", {"name": "explorer_open"})
        self.start(recorder, "click_element", {"selector": "name:New"})
        self.end(recorder, "click_element")
        self.end(recorder, "call_scribble_or_chain")
        self.assertEqual([r.tool for r in recorder.records], ["call_scribble_or_chain"])
        self.assertEqual(recorder.records[0].source, "replay")
        self.assertEqual(recorder.records[0].args, {"name": "explorer_open"})

    def test_a_failed_capture_does_not_stop_the_agent(self):
        self.index.capture = Mock(side_effect=RuntimeError("uia is busy"))
        recorder = self.recorder()
        self.start(recorder, "click_element", {"selector": "name:New"})
        self.assertIsNone(recorder._pending)
        self.end(recorder, "click_element")
        self.assertEqual(recorder.records, [])

    def test_the_session_says_an_agent_ran_it(self):
        recorder = self.recorder()
        self.start(recorder, "press_key", {"key": "a"})
        self.end(recorder, "press_key")
        data = json.loads(self._written(recorder))
        self.assertEqual(data["session"]["source"], "agent")
        self.assertEqual(data["session"]["task"], "make a folder")
        self.assertEqual(data["session"]["library_calls"], 0)
        self.assertTrue(data["session"]["id"].startswith("a_"))


if __name__ == "__main__":
    unittest.main()
