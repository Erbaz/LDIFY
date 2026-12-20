import unittest
from types import SimpleNamespace

from workflow_scriber.chain import chainable


def _scribble(summary="", elements=None, focus=None, windows=None):
    return SimpleNamespace(start_state={
        "summary": summary, "elements": elements or [],
        "focus": focus, "windows": windows or [],
    })


class ChainableTest(unittest.TestCase):
    def test_empty_start_matches_anything(self):
        ok, reason = chainable(_scribble(), {"elements": []})
        self.assertTrue(ok)
        self.assertEqual(reason, "starts from anywhere")

    def test_missing_end_state(self):
        ok, reason = chainable(_scribble("Needs Explorer"), {})
        self.assertFalse(ok)
        self.assertIn("no recorded end state", reason)

    def test_summary_without_anything_to_match_is_not_chainable(self):
        ok, reason = chainable(_scribble("Needs Explorer"), {"elements": []})
        self.assertFalse(ok)
        self.assertIn("nothing on screen to match", reason)
        self.assertIn("Needs Explorer", reason)

    def test_present_element_matches_by_id(self):
        start = _scribble(elements=[{
            "control_type": "EditControl", "name": "Search",
            "automation_id": "view_1012", "requirement": "present",
        }])
        end = {"elements": [{
            "control_type": "EditControl", "name": "Address and search bar",
            "automation_id": "view_1012",
        }]}
        ok, reason = chainable(start, end)
        self.assertTrue(ok)
        self.assertIn("matches 1", reason)

    def test_focused_requires_matching_focus(self):
        element = {
            "control_type": "ListItemControl", "name": "File",
            "automation_id": "item-1", "requirement": "focused",
        }
        end = {"elements": [element], "focus": {
            "control_type": "ButtonControl", "name": "Other", "automation_id": "btn",
        }}
        ok, reason = chainable(_scribble(elements=[element]), end)
        self.assertFalse(ok)
        self.assertIn("not focused", reason)

        end["focus"] = element
        ok, _ = chainable(_scribble(elements=[element]), end)
        self.assertTrue(ok)

    def test_window_can_satisfy_present(self):
        start = _scribble(elements=[{
            "control_type": "WindowControl", "name": "Notepad",
            "automation_id": "", "requirement": "present",
        }])
        end = {"windows": [{"control_type": "WindowControl", "name": "Notepad"}]}
        ok, _ = chainable(start, end)
        self.assertTrue(ok)

    def test_a_nameless_requirement_is_still_named_in_the_reason(self):
        start = _scribble(elements=[{"control_type": "PaneControl", "name": "",
                                     "automation_id": "", "class_name": "Chrome_WidgetWin_1"}])
        ok, reason = chainable(start, {"elements": []})
        self.assertFalse(ok)
        self.assertIn("missing present: 'Chrome_WidgetWin_1'", reason)


OMNIBOX = {"control_type": "EditControl", "name": "Address and search bar",
           "automation_id": "view_1", "class_name": "OmniboxViewViews"}
OTHER_FOCUS = {"control_type": "ButtonControl", "name": "New tab", "automation_id": "newTab"}


class StartFocusTest(unittest.TestCase):
    """An extraction that names the focused control says what has to be there."""

    def test_a_focused_start_needs_the_previous_run_to_leave_it_focused(self):
        start = _scribble("Chrome open, address bar focused", focus=OMNIBOX)
        ok, reason = chainable(start, {"elements": [OMNIBOX], "focus": OTHER_FOCUS})
        self.assertFalse(ok)
        self.assertIn("not focused", reason)

        ok, reason = chainable(start, {"elements": [OMNIBOX], "focus": OMNIBOX})
        self.assertTrue(ok)
        self.assertIn("matches 1", reason)

    def test_the_end_focus_is_on_screen_even_when_no_capture_listed_it(self):
        start = _scribble(elements=[dict(OMNIBOX, requirement="present")])
        ok, _ = chainable(start, {"elements": [], "focus": OMNIBOX})
        self.assertTrue(ok)

    def test_a_control_in_both_places_is_still_one_requirement(self):
        start = _scribble(elements=[dict(OMNIBOX, requirement="present")], focus=OMNIBOX)
        ok, reason = chainable(start, {"focus": OMNIBOX, "elements": [OMNIBOX]})
        self.assertTrue(ok)
        self.assertIn("matches 1 start", reason)

    def test_windows_are_chainable_without_elements(self):
        window = {"control_type": "WindowControl", "name": "Nisum - Google Chrome"}
        ok, _ = chainable(_scribble(windows=[window]), {"windows": [window]})
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
