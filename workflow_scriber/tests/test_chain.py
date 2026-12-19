import unittest
from types import SimpleNamespace

from workflow_scriber.chain import chainable


def _scribble(summary="", elements=None):
    return SimpleNamespace(start_state={"summary": summary, "elements": elements or []})


class ChainableTest(unittest.TestCase):
    def test_empty_start_matches_anything(self):
        ok, reason = chainable(_scribble(), {"elements": []})
        self.assertTrue(ok)
        self.assertEqual(reason, "starts from anywhere")

    def test_missing_end_state(self):
        ok, reason = chainable(_scribble("Needs Explorer"), {})
        self.assertFalse(ok)
        self.assertIn("no recorded end state", reason)

    def test_summary_without_elements_does_not_match(self):
        ok, reason = chainable(_scribble("Needs Explorer"), {"elements": []})
        self.assertFalse(ok)
        self.assertIn("no elements to match", reason)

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


if __name__ == "__main__":
    unittest.main()
