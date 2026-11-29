import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workflow_scriber.discovery import (
    DiscoveredElement, DiscoveryIndex, SnapshotStats, _rank, _walk,
)
from workflow_scriber.events import EVENT_SYSTEM_MENUPOPUPSTART
from workflow_scriber.watcher import _worker
from workflow_scriber.fingerprint import Fingerprint, is_meaningful_name
from workflow_scriber.recorder import Recorder
from workflow_scriber.watcher import _write_session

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
        return _rank(matches)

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
            with patch("workflow_scriber.discovery._walk") as walk:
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
                with patch("workflow_scriber.discovery._walk") as walk:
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
        with patch("workflow_scriber.discovery._build_selector",
                   side_effect=[RuntimeError("COM error"), "name:OK"]):
            _walk(root, out, stats, depth=2, max_depth=10,
                  window_title="App", window_pid=1, window_area=10000)
        self.assertEqual(len(out), 1)
        self.assertEqual(stats.skipped_errors, 1)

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
        self.assertFalse(key.redacted)

    def test_password_text_is_redacted(self):
        self.focus = {"control_type": "EditControl", "name": "Password",
                      "is_password": True}
        lower = self.recorder.on_key("a", frozenset(), ts="ts")
        upper = self.recorder.on_key("a", frozenset({"shift"}), ts="ts")
        enter = self.recorder.on_key("enter", frozenset(), ts="ts")
        for record in (lower, upper):
            self.assertTrue(record.redacted)
            self.assertEqual(record.args["key"], "")
        self.assertFalse(enter.redacted)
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
