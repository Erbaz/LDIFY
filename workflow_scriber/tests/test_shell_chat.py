import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import extract as extract_module
from workflow_scriber.extract import extract, write
from workflow_scriber.shell import chat_cycle
from workflow_scriber.tests._fixtures import (
    FakeAgent, planned_flow, planned_response, scripted_console,
)

REVISION = (
    "Longer settle after the first click.\n```json\n"
    + json.dumps({"chain": [
        {"step": 1, "scribble": "open_file_explorer", "actions": [1], "wait_s": 20},
        {"step": 2, "scribble": "explorer_create_folder", "actions": [2, 4, 5, 6, 7, 8]},
    ]})
    + "\n```"
)
INVENTED = (
    "```json\n"
    + json.dumps({"chain": [
        {"step": 1, "scribble": "open_file_explorer", "actions": [1, 9]},
        {"step": 2, "scribble": "explorer_create_folder", "actions": [2, 4, 5, 6, 7, 8]},
    ]})
    + "\n```"
)


class ChainMenuTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.chains = self.root / "chains"
        self.out = self.root / "library" / "rec"
        patcher = patch.object(extract_module, "CHAINS_DIR", self.chains)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.result = extract(
            planned_flow(), "rec", "rec.json",
            FakeAgent(json.dumps(planned_response())).chat,
        )
        write(self.result, self.out)

    def ask(self, answers, *replies):
        self.agent = FakeAgent(*replies)
        ui, out = scripted_console(*answers)
        chat_cycle.review(ui, self.agent, self.result, self.out)
        return out.getvalue()

    def delays(self):
        data = json.loads((self.chains / "rec.json").read_text(encoding="utf-8"))
        return [step["delay_s"] for step in data["steps"]]

    def scribbles(self):
        bundle = json.loads((self.out / "scribbles.json").read_text(encoding="utf-8"))
        return [s["id"] for s in bundle["scribbles"]]

    def test_it_offers_exactly_the_three_options(self):
        text = self.ask(["3"])
        self.assertIn("1) discard chain", text)
        self.assertIn("2) converse with agent", text)
        self.assertIn("3) approve", text)

    def test_approve_leaves_the_written_chain_alone(self):
        before = (self.chains / "rec.json").read_text(encoding="utf-8")
        self.ask(["3"])
        self.assertEqual((self.chains / "rec.json").read_text(encoding="utf-8"), before)

    def test_discard_removes_the_chain_and_keeps_the_scribbles(self):
        text = self.ask(["1"])
        self.assertFalse((self.chains / "rec.json").exists())
        self.assertEqual(len(self.scribbles()), 2)
        self.assertIn("Chain discarded", text)

    def test_an_answer_that_is_not_a_number_asks_again(self):
        text = self.ask(["9", "3"])
        self.assertIn("Enter a number from 1 to 3", text)

    def test_conversing_keeps_the_same_session(self):
        text = self.ask(["2", "why 3 seconds after the first step?", "", "3"],
                        "Because you paused that long while recording.")
        self.assertIn("Because you paused that long while recording.", text)
        self.assertIn("why 3 seconds after the first step?", self.agent.messages[0])
        self.assertNotIn("RECORDING: id=", self.agent.messages[0])

    def test_a_blank_line_returns_to_the_menu(self):
        self.ask(["2", "what does step 2 do?", "", "3"], "It types the folder name.")
        self.assertEqual(len(self.agent.messages), 1)

    def test_a_change_it_proposes_is_written(self):
        text = self.ask(["2", "wait 20s after step 1", "", "3"], REVISION)
        self.assertEqual(self.delays(), [20.0, 1.0])
        self.assertIn("Chain updated.", text)
        self.assertIn("20s", text)

    def test_an_ungrounded_change_is_refused_and_said_back(self):
        before = self.delays()
        text = self.ask(["2", "add a click on Save", "then just the 20s", "", "3"],
                        INVENTED, REVISION)
        self.assertIn("Validation refused the change:", text)
        self.assertIn("not actions of scribble", text)
        self.assertIn("YOUR LAST PROPOSAL WAS REFUSED", self.agent.messages[1])
        self.assertEqual(self.delays(), [20.0, 1.0])
        self.assertNotIn("click on Save", str(self.scribbles()))

    def test_the_chat_replies_are_stored_with_the_extraction(self):
        self.ask(["2", "why?", "", "3"], "Because the recording shows two acts.")
        stored = json.loads((self.out / "llm_responses.json").read_text(encoding="utf-8"))
        self.assertIn("Because the recording shows two acts.", stored)

    def test_the_first_answer_is_still_the_first_reply(self):
        stored = json.loads((self.out / "llm_responses.json").read_text(encoding="utf-8"))
        self.assertEqual(len(stored), 1)


if __name__ == "__main__":
    unittest.main()
