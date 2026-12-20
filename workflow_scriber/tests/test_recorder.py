import io
import json
import queue
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber.discovery import DiscoveryIndex
from workflow_scriber.snapshot import (
    DiscoveredElement, SnapshotStats, rank, walk,
)
from workflow_scriber.events import EVENT_SYSTEM_MENUPOPUPSTART
from workflow_scriber.fingerprint import Fingerprint, is_meaningful_name
from workflow_scriber.recorder import Recorder
from workflow_scriber.watcher import _print_record, _write_session, _worker

EXPLORER_TITLE = "Docs - File Explorer"
EXPLORER = {"title": EXPLORER_TITLE, "pid": 100, "process": "explorer.exe"}


def _el(name, control_type, rect, pid, title):
    fp = Fingerprint(control_type=control_type, name=name, automation_id="",
                     class_name="", rect=rect, pid=pid, is_password=False)
    return DiscoveredElement(selector=f"name:{name}", rect=rect, fingerprint=fp,
                             control_type=control_type, depth=3,
                             window_title=title, window_pid=pid)


class StaticIndex(DiscoveryIndex):
    """A live-discovery stand-in backed by a fixed element list for tests."""

    def __init__(self, elements):
        super().__init__()
        self._elements = elements
        self.lookups = 0
        self.capture_count = 0

    @property
    def elements(self):
        """The recorder reads the whole snapshot off this name."""
        return self._elements

    @elements.setter
    def elements(self, value):
        self._elements = value

    def capture(self, label=""):
        self.capture_count += 1
        return len(self._elements)

    def candidates_at(self, x, y, pid=None):
        self.lookups += 1
        matches = [
            element for element in self._elements
            if (pid is None or element.fingerprint.pid == pid)
            and element.rect[0] <= x <= element.rect[2]
            and element.rect[1] <= y <= element.rect[3]
        ]
        return rank(matches)

    def find_at(self, x, y, pid=None):
        candidates = self.candidates_at(x, y, pid)
        return candidates[0] if candidates else None

    def visible(self, title, limit=40):
        names = sorted(
            (element for element in self._elements
             if element.window_title == title
             and is_meaningful_name(element.fingerprint.name)),
            key=lambda element: (element.rect[1], element.rect[0]),
        )
        out = []
        seen = set()
        for element in names:
            key = (element.control_type, element.fingerprint.name)
            if key in seen:
                continue
            seen.add(key)
            out.append({"control_type": element.control_type,
                        "name": element.fingerprint.name,
                        "selector": element.selector})
            if len(out) >= limit:
                break
        return out


def _elements():
    return [
        _el("Separator", "ButtonControl", (0, 0, 10, 10), 200, "Chrome"),
        _el("Address", "EditControl", (0, 30, 200, 50), 100, EXPLORER_TITLE),
        _el("New", "ButtonControl", (0, 0, 50, 20), 100, EXPLORER_TITLE),
        _el("New", "ButtonControl", (60, 0, 90, 20), 100, EXPLORER_TITLE),
    ]


class DiscoveryIndexTest(unittest.TestCase):
    def setUp(self):
        self.index = StaticIndex(_elements())

    def test_find_at_pid_filter(self):
        self.assertEqual(self.index.find_at(5, 5).fingerprint.name, "Separator")
        self.assertEqual(self.index.find_at(5, 5, pid=100).fingerprint.name, "New")
        self.assertIsNone(self.index.find_at(5, 5, pid=999))

    def test_visible_sorted_and_deduplicated(self):
        visible = self.index.visible(EXPLORER_TITLE)
        self.assertEqual([v["name"] for v in visible], ["New", "Address"])
        self.assertEqual(visible[0]["selector"], "name:New")
        self.assertEqual(len(self.index.visible(EXPLORER_TITLE, limit=1)), 1)

    def test_capture_stores_full_tree_for_next_click(self):
        elements = self.index._elements
        index = DiscoveryIndex()
        with patch("workflow_scriber.discovery.auto.GetRootControl",
                   return_value=object()) as root:
            with patch("workflow_scriber.discovery.walk") as walk:
                def append(_parent, out, _stats, **_kwargs):
                    out.extend(elements)

                walk.side_effect = append
                count = index.capture()
        self.assertEqual(count, len(elements))
        self.assertEqual(root.call_count, 1)
        self.assertEqual(index.find_at(5, 5).fingerprint.name, "Separator")

    def test_capture_writes_entire_tree_to_state_log(self):
        elements = self.index._elements
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "state.log"
            index = DiscoveryIndex(log_path=log_path)
            with patch("workflow_scriber.discovery.auto.GetRootControl",
                       return_value=object()):
                with patch("workflow_scriber.discovery.walk") as walk:
                    walk.side_effect = lambda parent, out, stats, **kwargs: out.extend(
                        elements
                    )
                    index.capture("test capture")
            text = log_path.read_text(encoding="utf-8")
        self.assertIn("test capture", text)
        self.assertIn("tree (one line per captured element):", text)
        self.assertIn("name='Separator'", text)
        self.assertIn("name='Address'", text)

    def test_walk_skips_element_when_selector_raises(self):
        class Rect:
            left, top, right, bottom = 0, 0, 10, 10

            def width(self):
                return self.right - self.left

            def height(self):
                return self.bottom - self.top

        class Child:
            def __init__(self):
                self.BoundingRectangle = Rect()
                self.ControlTypeName = "ButtonControl"
                self.Name = "OK"
                self.AutomationId = ""
                self.ClassName = ""
                self.ProcessId = 1
                self.IsOffscreen = False
                self.IsEnabled = True
                self.IsPassword = False

            def GetChildren(self):
                return []

        root = Child()
        root.GetChildren = lambda: [Child(), Child()]
        stats = SnapshotStats()
        out = []
        with patch("workflow_scriber.snapshot._build_selector",
                   side_effect=[RuntimeError("COM error"), "name:OK"]):
            walk(root, out, stats, depth=2, max_depth=10,
                  window_title="App", window_pid=1, window_area=10000)
        self.assertEqual(len(out), 1)
        self.assertEqual(stats.skipped_errors, 1)

    def test_walk_numbers_children_so_siblings_are_knowable(self):
        row = _UiaButton([_UiaButton(), _UiaButton(), _UiaButton()])
        out, stats = [], SnapshotStats()
        walk(_UiaButton([row, _UiaButton()]), out, stats, depth=2, max_depth=10,
              window_title="App", window_pid=1, window_area=100000)
        self.assertEqual([element.path for element in out],
                         ["/0", "/0/0", "/0/1", "/0/2", "/1"])

    def test_visible_skips_icon_font_glyphs(self):
        self.index._elements += [
            _el(name, "TextControl", (0, 60 + i, 10, 70 + i), 100, EXPLORER_TITLE)
            for i, name in enumerate(["\ue72b", "\ue72a", " \ue72c ", "\u0000"])
        ]
        names = [v["name"] for v in self.index.visible(EXPLORER_TITLE)]
        self.assertEqual(names, ["New", "Address"])


class RecorderContextTest(unittest.TestCase):
    def setUp(self):
        self.index = StaticIndex(_elements())
        self.focus = None
        self.recorder = Recorder(self.index, focus=lambda: self.focus)
        self.t = 0.0

    def click(self, x, y, window):
        self.t += 10.0
        self.recorder.on_mouse_down(x, y, t=self.t, ts="ts", window=window)
        return self.recorder.on_mouse_up(x, y, t=self.t, ts="ts", window=window)

    def click_button(self, x, y, window, button):
        self.t += 10.0
        self.recorder.on_mouse_down(x, y, button=button, t=self.t, ts="ts",
                                   window=window)
        return self.recorder.on_mouse_up(
            x, y, button=button, t=self.t, ts="ts", window=window,
        )

    def test_foreground_alternative_on_process_conflict(self):
        record = self.click(5, 5, EXPLORER)
        self.assertEqual(record.args["selector"], "name:Separator")
        self.assertEqual(record.foreground["element"]["name"], "New")
        self.assertEqual(record.foreground["selectors"][0], "name:New")

    def test_no_alternative_without_conflict(self):
        record = self.click(100, 40, EXPLORER)
        self.assertEqual(record.args["selector"], "name:Address")
        self.assertIsNone(record.foreground)

    def test_right_click_is_a_selector_based_click_element(self):
        record = self.click_button(5, 5, EXPLORER, button="right")
        self.assertEqual(record.tool, "click_element")
        self.assertEqual(record.args["button"], "right")
        self.assertEqual(record.args["selector"], "name:Separator")
        self.assertEqual(record.args["selectors"][0], "name:Separator")
        self.assertFalse(record.args["double_click"])
        self.assertEqual(record.note, "")
        self.assertEqual(record.point, {"x": 5, "y": 5})

    def test_click_records_state_before_and_after(self):
        summary = {"summary": "state", "windows": [], "focus": None, "elements": []}
        recorder = Recorder(self.index)
        with patch("workflow_scriber.recorder.state_summary", return_value=summary):
            recorder.on_mouse_down(100, 40, t=self.t, ts="ts", window=EXPLORER)
            record = recorder.on_mouse_up(
                100, 40, t=self.t, ts="ts", window=EXPLORER,
            )
            recorder.capture_state("final")
        self.assertEqual(record.state_before, summary)
        self.assertEqual(record.state_after, summary)
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "flow.json"
            _write_session([record], out, "s_test", "ts")
            data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["actions"][0]["state_after"], summary)

    def test_mouse_up_captures_state_for_next_click(self):
        self.assertEqual(self.index.capture_count, 0)
        self.click(100, 40, EXPLORER)
        self.assertEqual(self.index.capture_count, 1)
        self.click(100, 40, EXPLORER)
        self.assertEqual(self.index.capture_count, 2)

    def test_target_is_captured_on_mouse_down(self):
        recorder = Recorder(self.index)
        recorder.on_mouse_down(5, 5, t=self.t, ts="ts", window=EXPLORER)
        self.index._elements = [
            _el("Changed", "ButtonControl", (5, 5, 15, 15), 100, EXPLORER_TITLE)
        ]
        record = recorder.on_mouse_up(
            5, 5, t=self.t + 0.1, ts="ts", window=EXPLORER,
        )
        self.assertEqual(record.args["selector"], "name:Separator")
        self.assertEqual(record.element["name"], "Separator")

    def test_document_hit_is_logged(self):
        document = _el("Page", "DocumentControl", (0, 0, 100, 100), 100,
                       EXPLORER_TITLE)
        index = StaticIndex([document])
        recorder = Recorder(index)
        recorder.on_mouse_down(10, 10, t=self.t, ts="ts", window=EXPLORER)
        record = recorder.on_mouse_up(10, 10, t=self.t, ts="ts", window=EXPLORER)
        self.assertEqual(record.args["selector"], "name:Page")
        self.assertEqual(
            record.diagnostics["candidates"][0]["control_type"], "DocumentControl",
        )

    def test_lag_and_candidates_are_written_to_flow(self):
        document = _el("Page", "DocumentControl", (0, 0, 100, 100), 100,
                       EXPLORER_TITLE)
        index = StaticIndex([document])
        recorder = Recorder(index)
        recorder.on_mouse_down(10, 10, t=self.t, ts="ts", window=EXPLORER)
        record = recorder.on_mouse_up(10, 10, t=self.t, ts="ts", window=EXPLORER)
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "flow.json"
            _write_session([record], out, "s_test", "ts")
            data = json.loads(out.read_text(encoding="utf-8"))
        item = data["actions"][0]
        self.assertIn("lag_ms", item)
        self.assertEqual(
            item["diagnostics"]["candidates"][0]["control_type"], "DocumentControl",
        )

    def test_right_double_click_upgrades_the_first_record(self):
        self.t += 10.0
        self.recorder.on_mouse_down(5, 5, button="right", t=self.t, ts="ts",
                                    window=EXPLORER)
        first = self.recorder.on_mouse_up(
            5, 5, button="right", t=self.t, ts="ts", window=EXPLORER,
        )
        self.recorder.on_mouse_down(5, 5, button="right", t=self.t + 0.1, ts="ts",
                                    window=EXPLORER)
        second = self.recorder.on_mouse_up(
            5, 5, button="right", t=self.t + 0.1, ts="ts", window=EXPLORER,
        )
        self.assertIs(second, first)
        self.assertTrue(first.args["double_click"])
        self.assertEqual(first.args["button"], "right")

    def test_visible_once_per_window_change(self):
        first = self.click(100, 40, EXPLORER)
        second = self.click(100, 40, EXPLORER)
        self.assertEqual([v["name"] for v in first.visible], ["New", "Address"])
        self.assertIsNone(second.visible)

    def test_unknown_window_is_still_visible_context(self):
        record = self.click(100, 40, {"title": "Other", "pid": 100})
        self.assertIsNone(record.visible)

    def test_focus_recorded_on_clicks_and_keys(self):
        self.focus = {"control_type": "EditControl", "name": "Address",
                      "is_password": False}
        record = self.click(100, 40, EXPLORER)
        key = self.recorder.on_key("a", frozenset(), ts="ts")
        self.assertEqual(record.focus["name"], "Address")
        self.assertEqual(key.focus["name"], "Address")
        self.assertEqual(key.args["key"], "a")

    def test_password_text_is_recorded(self):
        self.focus = {"control_type": "EditControl", "name": "Password",
                      "is_password": True}
        lower = self.recorder.on_key("a", frozenset(), ts="ts")
        upper = self.recorder.on_key("a", frozenset({"shift"}), ts="ts")
        punct = self.recorder.on_key(";", frozenset({"shift"}), ts="ts")
        enter = self.recorder.on_key("enter", frozenset(), ts="ts")
        for record, key in zip((lower, upper, punct), ("a", "+a", "+;")):
            self.assertEqual(record.args["key"], key)
            self.assertEqual(record.note, "")
        self.assertEqual(enter.args["key"], "{ENTER}")

    def test_failing_focus_provider(self):
        def boom():
            raise RuntimeError("uia")

        recorder = Recorder(self.index, focus=boom)
        self.assertIsNone(recorder.on_key("a", frozenset(), ts="ts").focus)

    def test_window_recorded_on_keys_and_scrolls(self):
        key = self.recorder.on_key("a", frozenset(), ts="ts", window=EXPLORER)
        scroll = self.recorder.on_scroll(100, 40, -1, ts="ts", window=EXPLORER)
        self.assertEqual(key.window, EXPLORER)
        self.assertEqual(scroll.window, EXPLORER)

    def test_scroll_has_no_index_state(self):
        self.recorder.on_scroll(100, 40, -1, ts="ts")
        first = self.click(100, 40, EXPLORER)
        second = self.click(100, 40, EXPLORER)
        self.assertEqual(first.args["selector"], "name:Address")
        self.assertEqual(second.args["selector"], "name:Address")


class _UiaRect:
    left, top, right, bottom = 0, 0, 10, 10

    def width(self):
        return self.right - self.left

    def height(self):
        return self.bottom - self.top


class _UiaButton:
    """A control ``snapshot.walk`` can read, with the children it reports."""

    ControlTypeName = "ButtonControl"
    Name = "OK"
    AutomationId = ""
    ClassName = ""
    ProcessId = 1
    IsOffscreen = False
    IsEnabled = True
    IsPassword = False
    BoundingRectangle = _UiaRect()

    def __init__(self, children=()):
        self._children = list(children)

    def GetChildren(self):
        return self._children


def _cards():
    """Chrome's profile chooser: identical ids and classes, only the Name differs."""
    out = []
    for i, name in enumerate(["Open A profile", "Open B profile", "Open Work profile"]):
        fp = Fingerprint(control_type="ButtonControl", name=name,
                         automation_id="profileCardButton", class_name="",
                         rect=(i * 20, 0, i * 20 + 9, 9), pid=300, is_password=False)
        out.append(DiscoveredElement(selector="id:profileCardButton",
                                     rect=(i * 20, 0, i * 20 + 9, 9),
                                     fingerprint=fp, control_type="ButtonControl",
                                     depth=3, window_title="Google Chrome",
                                     window_pid=300, path=f"/1/{i}"))
    return out


WORK_CARD = (45, 5)
CHROME = {"title": "Google Chrome", "pid": 300, "process": "chrome.exe"}


class IdentityCaptureTest(unittest.TestCase):
    def setUp(self):
        self.cards = _cards()
        self.index = StaticIndex(self.cards)
        self.recorder = Recorder(self.index)

    def click(self, x, y):
        self.recorder.on_mouse_down(x, y, t=1.0, ts="ts", window=CHROME)
        return self.recorder.on_mouse_up(x, y, t=1.0, ts="ts", window=CHROME)

    def test_shared_attributes_are_recorded_with_the_click(self):
        record = self.click(*WORK_CARD)
        self.assertEqual(record.element["name"], "Open Work profile")
        self.assertEqual(record.args["selector"], "id:profileCardButton")
        self.assertEqual(record.identity["shared"], {"automation_id": 3})
        self.assertEqual(record.identity["unique"], ["name"])

    def test_position_in_the_sibling_group(self):
        record = self.click(*WORK_CARD)
        self.assertEqual(record.identity["siblings"], 3)
        self.assertEqual(record.identity["position"], 2)

    def test_rivals_show_what_else_the_id_reaches(self):
        record = self.click(*WORK_CARD)
        self.assertEqual([r["name"] for r in record.identity["rivals"]],
                         ["Open A profile", "Open B profile"])
        self.assertTrue(all(r["same_parent"] for r in record.identity["rivals"]))

    def test_written_to_the_flow(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "flow.json"
            _write_session([self.click(*WORK_CARD)], out, "s_test", "ts")
            data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["actions"][0]["identity"]["shared"], {"automation_id": 3})

    def test_scroll_carries_the_same_facts(self):
        record = self.recorder.on_scroll(*WORK_CARD, -1, ts="ts", window=CHROME)
        self.assertEqual(record.identity["shared"], {"automation_id": 3})

    def test_unresolved_click_has_no_identity(self):
        self.index.elements = []
        record = self.click(500, 500)
        self.assertIsNone(record.identity)

    def test_the_collision_is_shown_while_recording(self):
        out = io.StringIO()
        with patch("sys.stdout", out):
            _print_record(self.click(*WORK_CARD), 1)
        self.assertIn("automation_id also matches 2", out.getvalue())

    def test_unique_element_prints_no_flag(self):
        self.index.elements = [_el("Address", "EditControl", (0, 0, 9, 9), 100, "Docs")]
        out = io.StringIO()
        with patch("sys.stdout", out):
            _print_record(self.click(5, 5), 1)
        self.assertNotIn("also matches", out.getvalue())


class PollingTest(unittest.TestCase):
    def test_poller_updates_state_memory_on_change(self):
        index = Mock()
        index.capture.return_value = 1
        summaries = [{"value": 1}, {"value": 2}, {"value": 2}]
        with patch("workflow_scriber.recorder.state_summary", side_effect=summaries):
            recorder = Recorder(index, poll_interval=0.01)
            recorder.start_polling()
            time.sleep(0.08)
            recorder.stop_polling()
        self.assertGreater(index.capture.call_count, 1)
        self.assertEqual([state["value"] for state in recorder.state_history], [1, 2])


class WinEventRefreshTest(unittest.TestCase):
    def test_menu_popup_refreshes_state_memory(self):
        q = queue.Queue()
        recorder = Mock()
        q.put(("winevent", EVENT_SYSTEM_MENUPOPUPSTART, 1, 0, 0, 0.0, 0))
        q.put(None)
        _worker(q, recorder, True)
        recorder.capture_state.assert_called_once()
        self.assertIn("MENUPOPUPSTART", recorder.capture_state.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
