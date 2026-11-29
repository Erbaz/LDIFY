"""The worker's event plumbing: hook tuples reach the recorder with the window."""

import queue
import unittest
from unittest.mock import patch

from workflow_scriber import watcher

WINDOW = {"hwnd": 1, "title": "Docs - File Explorer", "class": "CabinetWClass", "pid": 100}
WITH_PROCESS = {**WINDOW, "process": "explorer.exe"}


class FakeRecorder:
    def __init__(self):
        self.calls = []
        self.records = []

    def on_mouse_down(self, *args):
        self.calls.append(("mouse_down", args))

    def on_mouse_up(self, *args):
        self.calls.append(("mouse_up", args))
        return None

    def on_scroll(self, *args):
        self.calls.append(("scroll", args))
        return None

    def on_key(self, *args):
        self.calls.append(("key", args))
        return None


class WorkerTest(unittest.TestCase):
    def run_events(self, *events):
        recorder = FakeRecorder()
        q = queue.Queue()
        for event in events:
            q.put(event)
        q.put(None)
        with patch.dict(watcher._PROCESS_NAMES, {100: "explorer.exe"}, clear=True):
            watcher._worker(q, recorder, quiet=True)
        return dict(recorder.calls)

    def test_key_event_carries_the_foreground_window(self):
        calls = self.run_events(("key", "a", frozenset(), "ts", WINDOW))
        self.assertEqual(calls["key"], ("a", frozenset(), "ts", WITH_PROCESS))

    def test_scroll_event_carries_the_foreground_window(self):
        calls = self.run_events(("scroll", 5, 6, -120, False, "ts", WINDOW))
        self.assertEqual(calls["scroll"], (5, 6, -120, False, "ts", WITH_PROCESS))

    def test_horizontal_scroll_carries_it_too(self):
        calls = self.run_events(("scroll", 5, 6, 120, True, "ts", WINDOW))
        self.assertEqual(calls["scroll"], (5, 6, 120, True, "ts", WITH_PROCESS))

    def test_mouse_up_still_carries_the_foreground_window(self):
        calls = self.run_events(("mouse_up", 5, 6, "left", 1.0, "ts", WINDOW))
        self.assertEqual(calls["mouse_up"], (5, 6, "left", 1.0, "ts", WITH_PROCESS))


if __name__ == "__main__":
    unittest.main()