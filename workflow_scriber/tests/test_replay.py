import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber import replay as replay_module
from workflow_scriber.identity import identity_of
from workflow_scriber.replay import _checkable, _reaches, _selectors, replay

WORK = "Open Work profile"
RIVAL_NAMES = ["Open Erbaz profile", "Open erbaz prog profile", "Open Personal profile",
               "Open Your Chrome profile"]
CARD_NAMES = RIVAL_NAMES[:3] + [WORK] + RIVAL_NAMES[3:]


class Card:
    """A live UIA control, read the way ``_live_attributes`` reads one."""

    def __init__(self, name, aid="profileCardButton", cls=""):
        self.Name, self.AutomationId, self.ClassName = name, aid, cls


def element(name=WORK, aid="profileCardButton", cls="", path=""):
    return {"control_type": "ButtonControl", "name": name, "automation_id": aid,
            "class_name": cls, "path": path,
            "rect": {"left": 0, "top": 0, "right": 9, "bottom": 9},
            "pid": 300, "is_password": False}


class Screen:
    """What ``find_element`` answers for each selector, and the order it was asked."""

    def __init__(self, **by_selector):
        self.by_selector = by_selector
        self.lookups = []

    def find(self, _root, selector):
        self.lookups.append(selector)
        return self.by_selector.get(selector)


class on_screen:
    def __init__(self, screen):
        self.screen = screen

    def __enter__(self):
        self._stack = ExitStack()
        self._stack.enter_context(patch.object(replay_module, "get_root", return_value=object()))
        self._stack.enter_context(
            patch.object(replay_module, "find_element", self.screen.find))
        return self

    def __exit__(self, *exc):
        self._stack.close()
        return False


class FakeTool:
    def __init__(self, output="Clicked element: 1/1"):
        self.args = {"selector": None, "double_click": None, "button": None, "key": None}
        self.output = output
        self.calls = []

    def invoke(self, call):
        self.calls.append(call)
        return self.output


def click_action(**over):
    """The recorded profile click, with the identity facts the recorder attaches."""
    tree = [element(name, path=f"/1/{i}") for i, name in enumerate(CARD_NAMES)]
    action = {
        "n": 1, "ts": "2026-12-18T09:00:01+00:00", "tool": "click_element",
        "args": {"double_click": False, "selector": "id:profileCardButton",
                 "selectors": ["id:profileCardButton", f"name:{WORK}"]},
        "point": {"x": 5, "y": 5}, "element": element(),
        "identity": identity_of(tree[3], tree),
    }
    action.update(over)
    return action


class SelectorOrderTest(unittest.TestCase):
    def test_identity_reorders_the_recorded_candidates(self):
        self.assertEqual(_selectors(click_action(), derive=True), [
            f"name:{WORK}", f"name:{WORK},id:profileCardButton", "id:profileCardButton",
        ])

    def test_pruned_file_is_taken_as_it_stands(self):
        action = click_action(args={"selector": "id:profileCardButton"})
        self.assertEqual(_selectors(action, derive=False), ["id:profileCardButton"])

    def test_file_without_identity_keeps_recorded_order(self):
        self.assertEqual(_selectors(click_action(identity=None), derive=True),
                         ["id:profileCardButton", f"name:{WORK}"])


class ReachesTest(unittest.TestCase):
    def test_wrong_sibling_is_reported(self):
        action = click_action()
        with on_screen(Screen(**{"id:profileCardButton": Card(RIVAL_NAMES[0])})):
            self.assertEqual(
                _reaches(action, "id:profileCardButton"),
                (False, f"Name='{RIVAL_NAMES[0]}', the recording saw '{WORK}'"),
            )

    def test_matching_control_is_accepted(self):
        with on_screen(Screen(**{f"name:{WORK}": Card(WORK)})):
            self.assertEqual(_reaches(click_action(), f"name:{WORK}"), (True, ""))

    def test_nothing_on_screen_answers(self):
        with on_screen(Screen()):
            self.assertEqual(_reaches(click_action(), "name:Gone"),
                             (False, "nothing on screen answers to it"))

    def test_unusable_selector(self):
        def explode(_root, _selector):
            raise TypeError("bad selector")

        with patch.object(replay_module, "get_root", return_value=object()):
            with patch.object(replay_module, "find_element", explode):
                self.assertEqual(_reaches(click_action(), "id:x"),
                                 (False, "selector cannot be read: bad selector"))

    def test_nothing_recorded_to_compare(self):
        self.assertEqual(_reaches({"element": None}, "name:New"), (True, ""))
        self.assertEqual(_reaches(click_action(), None), (True, ""))
        self.assertFalse(_checkable(click_action(element=element(name="", aid="")), "id:x"))


class ReplayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.tool = FakeTool()
        tools = patch.dict(replay_module.TOOLS, {"click_element": self.tool})
        tools.start()
        self.addCleanup(tools.stop)
        delay = patch.object(replay_module, "DELAY_S", 0)
        delay.start()
        self.addCleanup(delay.stop)

    def replay(self, actions, screen, session=None):
        flow = self.dir / "case.json"
        flow.write_text(json.dumps({"session": session or {"id": "case"},
                                    "actions": actions}), encoding="utf-8")
        with on_screen(screen):
            return replay(flow), flow

    def test_ambiguous_id_is_skipped_and_the_named_card_is_clicked(self):
        action = click_action(identity=None)  # recorded before identity facts existed
        screen = Screen(**{
            "id:profileCardButton": Card(RIVAL_NAMES[0]), f"name:{WORK}": Card(WORK)})
        code, flow = self.replay([action], screen)
        self.assertEqual(code, 0)
        self.assertEqual(screen.lookups, ["id:profileCardButton", f"name:{WORK}"])
        self.assertEqual(self.tool.calls, [{"selector": f"name:{WORK}", "double_click": False}])
        pruned = json.loads(_replayed(flow).read_text(encoding="utf-8"))
        self.assertEqual(pruned["actions"][0]["args"]["selector"], f"name:{WORK}")
        self.assertNotIn("selectors", pruned["actions"][0]["args"])
        self.assertTrue(pruned["session"]["pruned"])

    def test_stops_when_no_candidate_reaches_the_recorded_element(self):
        screen = Screen(**{
            "id:profileCardButton": Card(RIVAL_NAMES[0]), f"name:{WORK}": Card(RIVAL_NAMES[3])})
        code, flow = self.replay([click_action()], screen)
        self.assertEqual(code, 1)
        self.assertEqual(self.tool.calls, [])
        self.assertFalse(_replayed(flow).exists())

    def test_key_press_is_passed_through(self):
        tool = FakeTool("Pressed key: {ENTER}")
        action = {"n": 1, "tool": "press_key", "args": {"key": "{ENTER}"}}
        with patch.dict(replay_module.TOOLS, {"press_key": tool}):
            code, _ = self.replay([action], Screen())
        self.assertEqual(code, 0)
        self.assertEqual(tool.calls, [{"key": "{ENTER}"}])

    def test_pruned_copy_needs_a_comparable_identity(self):
        action = click_action(element=element(name="", aid=""), identity=None,
                             args={"selector": "xpath:/Window/Button"})
        screen = Screen(**{"xpath:/Window/Button": Card("anything")})
        code, flow = self.replay([action], screen,
                                session={"id": "case", "pruned": True})
        self.assertEqual(code, 0)
        self.assertEqual(self.tool.calls, [{"selector": "xpath:/Window/Button"}])
        self.assertFalse(_replayed(flow).exists())


def _replayed(flow):
    return flow.with_name(f"{flow.stem}.replayed{flow.suffix}")


class EndStateVerificationTest(unittest.TestCase):
    """What a completed run writes back into the scribble it came from."""

    OBSERVED = {
        "windows": [{"control_type": "WindowControl", "name": "Nisum - Google Chrome",
                     "class_name": "Chrome_WidgetWin_1", "pid": 300, "rect": [0, 0, 9, 9]}],
        "focus": {"control_type": "EditControl", "name": "Address and search bar",
                  "automation_id": "view_1", "class_name": "OmniboxViewViews"},
        "elements": [{"selector": "name:Sign in", "control_type": "ButtonControl",
                      "name": "Sign in", "automation_id": "btnSignin", "class_name": "",
                      "window_title": "Nisum - Google Chrome", "rect": [0, 0, 4, 4]}],
    }
    DESCRIBED = {"summary": "Chrome open with the profile list visible",
                 "windows": [], "focus": None,
                 "elements": [{"control_type": "ButtonControl", "name": "Sign in"}]}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.index = Mock()
        self.index_cls = Mock(return_value=self.index)
        for item in (patch.object(replay_module, "DiscoveryIndex", self.index_cls),
                     patch.object(replay_module, "state_summary",
                                  return_value=dict(self.OBSERVED)),
                     patch.object(replay_module, "DELAY_S", 0)):
            item.start()
            self.addCleanup(item.stop)

    def run_flow(self, workflow=None, **over):
        flow = self.dir / "chrome_open.json"
        payload = {"session": over.pop("session", {"id": "case/chrome_open"}),
                   "actions": over.pop("actions", [
                       {"n": 1, "tool": "press_key", "args": {"key": "{ENTER}"}}])}
        if workflow is not None:
            payload["workflow"] = workflow
        flow.write_text(json.dumps(payload), encoding="utf-8")
        tool = FakeTool("Pressed key: {ENTER}")
        with patch.dict(replay_module.TOOLS, {"press_key": tool}):
            code = replay(flow)
        return code, json.loads(flow.read_text(encoding="utf-8"))

    def test_a_verified_run_replaces_the_described_state(self):
        meta = {"id": "chrome_open", "end_state": dict(self.DESCRIBED)}
        code, payload = self.run_flow(meta)
        self.assertEqual(code, 0)
        end = payload["workflow"]["end_state"]
        self.assertEqual(end["elements"], self.OBSERVED["elements"])
        self.assertEqual(end["windows"], self.OBSERVED["windows"])
        self.assertEqual(end["focus"], self.OBSERVED["focus"])

    def test_the_sentence_the_model_wrote_survives(self):
        _, payload = self.run_flow({"id": "chrome_open", "end_state": dict(self.DESCRIBED)})
        self.assertEqual(payload["workflow"]["end_state"]["summary"],
                         "Chrome open with the profile list visible")

    def test_the_run_is_attributed(self):
        _, payload = self.run_flow({"id": "chrome_open", "end_state": dict(self.DESCRIBED)})
        verified = payload["workflow"]["end_state"]["verified"]
        self.assertEqual(sorted(verified), ["actions", "flow", "run"])
        self.assertEqual(verified["flow"], "chrome_open.json")
        self.assertEqual(verified["actions"], 1)
        self.assertRegex(verified["run"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")

    def test_the_actions_are_left_exactly_as_recorded(self):
        actions = [{"n": 1, "tool": "press_key", "args": {"key": "{ENTER}"}}]
        _, payload = self.run_flow({"id": "chrome_open"}, actions=actions)
        self.assertEqual(payload["actions"], actions)

    def test_a_plain_recording_has_no_end_state_to_verify(self):
        code, payload = self.run_flow()
        self.assertEqual(code, 0)
        self.assertNotIn("workflow", payload)
        self.index_cls.assert_not_called()

    def test_an_empty_capture_does_not_erase_the_description(self):
        empty = {"windows": [], "focus": None, "elements": []}
        meta = {"id": "chrome_open", "end_state": dict(self.DESCRIBED)}
        with patch.object(replay_module, "state_summary", return_value=empty):
            _, payload = self.run_flow(meta)
        self.assertEqual(payload["workflow"]["end_state"], self.DESCRIBED)

    def test_an_unverified_action_leaves_the_screen_alone(self):
        """A click nothing could confirm may not be recorded as what success looks like."""
        action = click_action(element=element(name="", aid=""), identity=None,
                              args={"selector": "xpath:/Window/Button"})
        tool = FakeTool()
        with patch.dict(replay_module.TOOLS, {"click_element": tool}):
            with on_screen(Screen(**{"xpath:/Window/Button": Card("anything")})):
                flow = self.dir / "chrome_open.json"
                flow.write_text(json.dumps({
                    "session": {"id": "case/chrome_open", "pruned": True},
                    "workflow": {"id": "chrome_open", "end_state": dict(self.DESCRIBED)},
                    "actions": [action],
                }), encoding="utf-8")
                code = replay(flow)
        self.assertEqual(code, 0)
        self.index_cls.assert_not_called()
        self.assertEqual(json.loads(flow.read_text(encoding="utf-8"))
                         ["workflow"]["end_state"], self.DESCRIBED)


if __name__ == "__main__":
    unittest.main()
