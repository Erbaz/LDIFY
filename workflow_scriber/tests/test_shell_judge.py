import json
import unittest

from workflow_scriber.shell import judge
from workflow_scriber.tests._fixtures import (
    FakeCompleter, library_bundle, library_workflows,
)

IDS = ["explorer_open", "explorer_delete"]

GOOD_REPLY = json.dumps({"scribbles": [
    {"id": "explorer_open", "replay": "Clicks name:File Explorer on the taskbar.", "caution": ""},
    {"id": "explorer_delete", "replay": "Sends {DELETE} to the focused control.",
     "caution": "Acts on whatever is focused; nothing selects a file first."},
]})


class CardTest(unittest.TestCase):
    def setUp(self):
        self.card = judge.card(library_bundle(), library_workflows())

    def test_carries_the_arguments_replay_will_send(self):
        actions = self.card["scribbles"][0]["actions"]
        self.assertEqual(actions[0]["tool"], "click_element")
        self.assertEqual(actions[0]["args"]["selectors"], ["name:File Explorer"])
        self.assertEqual(self.card["scribbles"][1]["actions"][0]["args"]["key"], "{DELETE}")

    def test_carries_the_element_and_focus_names(self):
        self.assertEqual(self.card["scribbles"][0]["actions"][0]["element"], "File Explorer")
        self.assertEqual(self.card["scribbles"][1]["actions"][0]["focus"], "Name")

    def test_drops_recording_noise(self):
        action = self.card["scribbles"][0]["actions"][0]
        for key in ("ts", "point", "window", "visible"):
            self.assertNotIn(key, action)

    def test_redacted_action_is_flagged(self):
        workflows = library_workflows()
        workflows["explorer_delete"]["actions"][0]["redacted"] = True
        card = judge.card(library_bundle(), workflows)
        self.assertTrue(card["scribbles"][1]["actions"][0]["redacted"])

    def test_user_prompt_lists_every_scribble(self):
        text = judge.render_user(self.card)
        self.assertIn("Delete a file", text)
        for sid in IDS:
            self.assertIn(sid, text)
        self.assertIn("{DELETE}", text)


class ValidateTest(unittest.TestCase):
    def valid(self):
        return json.loads(GOOD_REPLY)

    def test_good_answer_has_no_errors(self):
        self.assertEqual(judge.validate(self.valid(), IDS), [])

    def test_caution_may_be_empty(self):
        self.assertEqual(judge.validate(self.valid(), IDS), [])

    def test_not_an_object(self):
        self.assertEqual(judge.validate([], IDS), ["the answer must be a JSON object"])

    def test_scribbles_must_be_a_list(self):
        self.assertEqual(judge.validate({"scribbles": {}}, IDS), ["scribbles must be a list"])

    def test_unknown_id(self):
        answer = self.valid()
        answer["scribbles"][0]["id"] = "invented"
        errors = judge.validate(answer, IDS)
        self.assertTrue(any("not one of the scribbles" in e for e in errors))
        self.assertTrue(any("not judged" in e for e in errors))

    def test_missing_id(self):
        answer = self.valid()
        answer["scribbles"].pop()
        self.assertTrue(any("not judged" in e for e in judge.validate(answer, IDS)))

    def test_duplicate_id(self):
        answer = self.valid()
        answer["scribbles"][1]["id"] = "explorer_open"
        self.assertTrue(any("more than once" in e for e in judge.validate(answer, IDS)))

    def test_replay_must_be_a_non_empty_string(self):
        for value in ("", "   ", None, 3):
            answer = self.valid()
            answer["scribbles"][0]["replay"] = value
            self.assertTrue(any("replay" in e for e in judge.validate(answer, IDS)))

    def test_caution_must_be_a_string(self):
        answer = self.valid()
        answer["scribbles"][0]["caution"] = ["not", "a", "string"]
        self.assertTrue(any("caution" in e for e in judge.validate(answer, IDS)))

    def test_lengths_are_capped(self):
        answer = self.valid()
        answer["scribbles"][0]["replay"] = "x" * (judge.MAX_REPLAY_LEN + 1)
        answer["scribbles"][1]["caution"] = "x" * (judge.MAX_CAUTION_LEN + 1)
        errors = judge.validate(answer, IDS)
        self.assertTrue(any("replay must be at most" in e for e in errors))
        self.assertTrue(any("caution must be at most" in e for e in errors))


class JudgeTest(unittest.TestCase):
    def test_good_answer_becomes_notes(self):
        complete = FakeCompleter(GOOD_REPLY)
        result = judge.judge(library_bundle(), library_workflows(), complete)
        self.assertTrue(result.available)
        self.assertEqual(result.error, "")
        self.assertEqual(set(result.notes), set(IDS))
        self.assertEqual(result.notes["explorer_open"]["caution"], "")
        self.assertEqual(len(complete.calls), 1)

    def test_one_repair_then_success(self):
        complete = FakeCompleter("{}", GOOD_REPLY)
        result = judge.judge(library_bundle(), library_workflows(), complete)
        self.assertTrue(result.available)
        self.assertEqual(len(result.responses), 2)
        self.assertIn("FAILED VALIDATION", complete.calls[1][1])

    def test_two_bad_answers_leave_it_unavailable_not_raised(self):
        complete = FakeCompleter("{}", "{}")
        result = judge.judge(library_bundle(), library_workflows(), complete)
        self.assertFalse(result.available)
        self.assertEqual(result.notes, {})
        self.assertTrue(result.error)
        self.assertEqual(len(result.responses), judge.MAX_ATTEMPTS)

    def test_no_scribbles_needs_no_call(self):
        complete = FakeCompleter()
        result = judge.judge({"scribbles": []}, {}, complete)
        self.assertTrue(result.available)
        self.assertEqual(complete.calls, [])

    def test_code_fences_are_tolerated(self):
        complete = FakeCompleter(f"```json\n{GOOD_REPLY}\n```")
        self.assertTrue(judge.judge(library_bundle(), library_workflows(), complete).available)


class PayloadTest(unittest.TestCase):
    def test_payload_records_the_verdicts_and_the_failure(self):
        ok = judge.judge(library_bundle(), library_workflows(), FakeCompleter(GOOD_REPLY))
        payload = judge.payload(ok, "test-model")
        self.assertEqual(payload["model"], "test-model")
        self.assertEqual(payload["prompt_version"], judge.PROMPT_VERSION)
        self.assertTrue(payload["available"])
        self.assertEqual({s["id"] for s in payload["scribbles"]}, set(IDS))

        bad = judge.judge(library_bundle(), library_workflows(), FakeCompleter("{}", "{}"))
        payload = judge.payload(bad, "test-model")
        self.assertFalse(payload["available"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["scribbles"], [])


if __name__ == "__main__":
    unittest.main()