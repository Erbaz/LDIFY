import unittest

from workflow_scriber.normalize import (
    declared_steps, key_text, normalize, typed_text,
)
from workflow_scriber.tests._fixtures import DECLARED, flow, planned_flow


class KeyTextTest(unittest.TestCase):
    def test_printable_and_shifted_letters(self):
        self.assertEqual(key_text("t"), "t")
        self.assertEqual(key_text("+t"), "T")
        self.assertEqual(key_text("1"), "1")
        self.assertEqual(key_text("{SPACE}"), " ")

    def test_shifted_punctuation_is_the_character_it_reaches(self):
        self.assertEqual(key_text("+;"), ":")
        self.assertEqual(key_text("+1"), "!")
        self.assertEqual(key_text("+9"), "(")

    def test_command_keys_are_not_text(self):
        keys = ("{ENTER}", "{TAB}", "^c", "%{F4}", "+", "{", "", "+}", "++", "^a")
        for key in keys:
            self.assertIsNone(key_text(key), key)


URL_KEYS = tuple("https") + ("+;",) + tuple("//mynisum.com") + (
    "{BACKSPACE}", "{BACKSPACE}", "{BACKSPACE}",
) + tuple("okta.com")
OMNIBOX = {"control_type": "EditControl", "name": "Address and search bar",
           "automation_id": "view_1", "class_name": "OmniboxViewViews"}


def keystrokes(*keys, focus=None):
    """A flow of press_key records, all into the omnibox unless an index overrides it."""
    overridden = focus or {}
    return {"actions": [
        {"n": i + 1, "ts": f"2026-12-20T10:00:{i:02d}+00:00", "tool": "press_key",
         "args": {"key": key}, "focus": overridden.get(i, OMNIBOX)}
        for i, key in enumerate(keys)
    ]}


class TypedRunTest(unittest.TestCase):
    def test_backspaces_are_applied_instead_of_breaking_the_run(self):
        spans = normalize(keystrokes(*URL_KEYS))["typing_spans"]
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["text"], "https://mynisum.okta.com")
        self.assertEqual(spans[0]["actions"], list(range(1, len(URL_KEYS) + 1)))
        self.assertEqual(spans[0]["edits"], 3)

    def test_a_command_key_ends_the_run(self):
        spans = normalize(keystrokes("h", "i", "{TAB}", "b"))["typing_spans"]
        self.assertEqual([(s["actions"], s["text"]) for s in spans],
                         [([1, 2], "hi"), ([4], "b")])

    def test_a_focus_change_starts_a_new_span(self):
        other = dict(OMNIBOX, class_name="Edit")
        spans = normalize(keystrokes("a", "b", "c", focus={2: other}))["typing_spans"]
        self.assertEqual([s["actions"] for s in spans], [[1, 2], [3]])

    def test_the_name_of_an_edit_is_not_its_identity(self):
        """An Edit's Name is its current text, so it grows with every key."""
        growing = {i: dict(OMNIBOX, name="abc"[:i + 1]) for i in range(3)}
        spans = normalize(keystrokes("a", "b", "c", focus=growing))["typing_spans"]
        self.assertEqual([s["actions"] for s in spans], [[1, 2, 3]])

    def test_a_password_field_is_typed_like_any_other(self):
        secret = {i: dict(OMNIBOX, name="Password", is_password=True) for i in (0, 1)}
        spans = normalize(keystrokes("a", "b", focus=secret))["typing_spans"]
        self.assertEqual([(s["actions"], s["text"]) for s in spans], [([1, 2], "ab")])

    def test_typed_text_covers_the_actions_it_is_given(self):
        actions = normalize(keystrokes(*URL_KEYS))["actions"]
        self.assertEqual(typed_text(actions[:6]), "https:")
        self.assertEqual(typed_text(actions[22:]), "okta.com")

    def test_typed_text_is_none_when_the_group_is_not_a_run(self):
        self.assertIsNone(typed_text(normalize(keystrokes("a", "{ENTER}"))["actions"]))
        self.assertIsNone(typed_text(normalize(keystrokes("{BACKSPACE}"))["actions"]))
        self.assertIsNone(typed_text([]))


class NormalizeTest(unittest.TestCase):
    def setUp(self):
        self.result = normalize(flow())
        self.by_n = {a["n"]: a for a in self.result["actions"]}

    def test_typing_span_breaks_on_command_key(self):
        spans = self.result["typing_spans"]
        self.assertEqual([s["actions"] for s in spans], [[4, 5, 6, 7], [10]])
        self.assertEqual(spans[0]["text"], "Test")
        self.assertEqual(spans[1]["text"], "s3cret")

    def test_typing_span_ignores_edit_name_changing_with_text(self):
        f = flow()
        for i, name in zip(range(3, 7), ("T", "Te", "Tes", "Test")):
            f["actions"][i]["focus"] = dict(f["actions"][i]["focus"], name=name)
        result = normalize(f)
        self.assertEqual([s["actions"] for s in result["typing_spans"]],
                         [[4, 5, 6, 7], [10]])
        self.assertIsNone(result["actions"][4]["focus_after"])

    def test_typing_span_breaks_on_focus_change(self):
        f = flow()
        f["actions"][5]["focus"] = dict(f["actions"][5]["focus"], class_name="Other")
        spans = normalize(f)["typing_spans"]
        self.assertEqual([s["actions"] for s in spans], [[4, 5], [6], [7], [10]])

    def test_identity_conflict_and_foreground_target(self):
        self.assertFalse(self.by_n[1]["identity_conflict"])
        self.assertTrue(self.by_n[2]["identity_conflict"])
        self.assertEqual(self.by_n[2]["foreground_target"]["name"], "New")

    def test_click_button_is_in_the_transcript(self):
        f = flow()
        f["actions"][0]["args"]["button"] = "right"
        result = normalize(f)
        self.assertEqual(result["actions"][0]["button"], "right")
        self.assertEqual(self.by_n[1]["button"], "left")

    def test_replayable(self):
        replayable = [n for n, a in self.by_n.items() if a["replayable"]]
        self.assertEqual(replayable, [1, 2, 4, 5, 6, 7, 8, 9])
        self.assertEqual(self.by_n[10]["tool"], "type_text")
        self.assertNotIn("key", self.by_n[10])

    def test_focus_after_only_when_changed(self):
        self.assertEqual(self.by_n[3]["focus_after"]["control_type"], "EditControl")
        self.assertIsNone(self.by_n[4]["focus_after"])
        self.assertEqual(self.by_n[9]["focus_after"]["name"], "Password")

    def test_window_change_and_gap(self):
        self.assertTrue(self.by_n[1]["window_changed"])
        self.assertFalse(self.by_n[2]["window_changed"])
        self.assertEqual(self.by_n[2]["gap_s"], 1.0)
        self.assertEqual(self.by_n[1]["gap_s"], 0.0)

    def test_old_recording_without_n_or_focus(self):
        old = {"actions": [{"tool": "press_key", "args": {"key": "a"}},
                           {"tool": "press_key", "args": {"key": "b"}}]}
        result = normalize(old)
        self.assertEqual([a["n"] for a in result["actions"]], [1, 2])
        self.assertEqual(result["typing_spans"][0]["text"], "ab")


class DeclaredStepsTest(unittest.TestCase):
    def test_plain_steps_number_in_the_order_given(self):
        self.assertEqual(
            declared_steps(["open chrome", "sign in"]),
            [{"n": 1, "intent": "open chrome"}, {"n": 2, "intent": "sign in"}],
        )

    def test_a_blank_step_ends_the_list_rather_than_becoming_an_answerable_gap(self):
        self.assertEqual(declared_steps(["", "  ", "sign in"]), [{"n": 1, "intent": "sign in"}])
        self.assertEqual(declared_steps(None), [])

    def test_the_numbers_stored_in_a_flow_are_recounted_not_trusted(self):
        self.assertEqual(
            declared_steps([{"n": 7, "intent": "open chrome"}, {"n": 8, "intent": "  "}]),
            [{"n": 1, "intent": "open chrome"}],
        )

    def test_normalize_carries_the_plan_onto_the_card(self):
        self.assertEqual(
            normalize(planned_flow())["declared"],
            [{"n": 1, "intent": DECLARED[0]}, {"n": 2, "intent": DECLARED[1]}],
        )

    def test_a_recording_without_a_plan_carries_none(self):
        self.assertEqual(normalize(flow())["declared"], [])


if __name__ == "__main__":
    unittest.main()
