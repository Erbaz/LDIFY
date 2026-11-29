import unittest
from unittest.mock import patch

import win32con

from workflow_scriber import desktop

# hwnd: (visible, already minimized, title)
WINDOWS = {
    10: (True, False, "Documents - File Explorer"),
    20: (True, True, "Already minimized"),
    30: (False, False, "Hidden"),
    40: (True, False, ""),
}


class MinimizeAllTest(unittest.TestCase):
    def minimize(self, windows):
        with patch("workflow_scriber.desktop.win32gui") as gui:
            gui.IsWindowVisible.side_effect = lambda h: windows[h][0]
            gui.IsIconic.side_effect = lambda h: windows[h][1]
            gui.GetWindowText.side_effect = lambda h: windows[h][2]
            gui.EnumWindows.side_effect = lambda cb, extra: [cb(h, extra) for h in windows]
            handles = desktop.minimize_all()
            shown = [call.args[0] for call in gui.ShowWindow.call_args_list]
            modes = {call.args[0]: call.args[1] for call in gui.ShowWindow.call_args_list}
        return handles, shown, modes

    def test_visible_titled_window_is_minimized(self):
        handles, shown, modes = self.minimize(WINDOWS)
        self.assertEqual(handles, [10])
        self.assertEqual(shown, [10])
        self.assertEqual(modes[10], win32con.SW_MINIMIZE)

    def test_minimized_hidden_and_untitled_are_left_alone(self):
        handles, shown, _ = self.minimize(WINDOWS)
        self.assertEqual(shown, [10])
        for hwnd in (20, 30, 40):
            self.assertNotIn(hwnd, handles)

    def test_desktop_itself_is_never_minimized(self):
        self.assertEqual(self.minimize({40: (True, False, "")})[0], [])

    def test_no_windows(self):
        self.assertEqual(self.minimize({})[0], [])


class RestoreTest(unittest.TestCase):
    def test_restore_brings_the_window_back(self):
        with patch("workflow_scriber.desktop.win32gui") as gui:
            desktop.restore(42)
            gui.ShowWindow.assert_called_once_with(42, win32con.SW_RESTORE)

    def test_no_console_is_a_no_op(self):
        with patch("workflow_scriber.desktop.win32gui") as gui:
            desktop.restore(0)
            gui.ShowWindow.assert_not_called()


class ConsoleWindowTest(unittest.TestCase):
    def test_returns_a_handle(self):
        self.assertIsInstance(desktop.console_window(), int)


if __name__ == "__main__":
    unittest.main()