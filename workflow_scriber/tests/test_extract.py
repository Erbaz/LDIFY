import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import extract as extract_module
from workflow_scriber.extract import (
    extract, parse_response, recording_id, write,
)
from workflow_scriber.schema import DEFAULT_STEP_DELAY
from workflow_scriber.tests._fixtures import (
    DECLARED, FakeAgent, flow, planned_flow, planned_response, valid_response,
)


class ParseResponseTest(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(parse_response('{"a": 1}'), ({"a": 1}, None))

    def test_code_fence(self):
        self.assertEqual(parse_response('```json\n{"a": 1}\n```'), ({"a": 1}, None))

    def test_surrounding_prose(self):
        self.assertEqual(parse_response('Here it is:\n{"a": 1}\nDone.'), ({"a": 1}, None))

    def test_invalid(self):
        value, error = parse_response("{not json}")
        self.assertIsNone(value)
        self.assertIn("not valid JSON", error)
        self.assertEqual(parse_response("nothing"), (None, "the answer contains no JSON object"))


class RecordingIdTest(unittest.TestCase):
    def test_strips_replayed_suffix(self):
        self.assertEqual(recording_id(Path("a/workflow_1.json")), "workflow_1")
        self.assertEqual(recording_id(Path("workflow_1.replayed.json")), "workflow_1")


class ExtractTest(unittest.TestCase):
    def run_extract(self, *replies):
        agent = FakeAgent(*replies)
        result = extract(flow(), "rec", "rec.json", agent.chat, model="fake")
        return result, agent

    def test_valid_first_answer(self):
        result, agent = self.run_extract(json.dumps(valid_response()))
        self.assertEqual(len(agent.messages), 1)
        self.assertIn("RECORDING: id=s_test", agent.messages[0])
        bundle = result.bundle
        self.assertEqual(bundle["provenance"]["attempts"], 1)
        self.assertEqual(bundle["provenance"]["model"], "fake")
        self.assertEqual(set(result.workflows), {"explorer_create_folder", "open_file_explorer"})
        self.assertEqual(len(bundle["annotations"]), 10)

    def test_repair_after_invalid_answer(self):
        bad = valid_response()
        bad["scribbles"][0]["actions"].append(3)
        result, agent = self.run_extract(json.dumps(bad), json.dumps(valid_response()))
        self.assertEqual(len(agent.messages), 2)
        repair = agent.messages[1]
        self.assertIn("YOUR LAST ANSWER FAILED VALIDATION", repair)
        self.assertIn("not replayable", repair)
        self.assertNotIn("RECORDING: id=s_test", repair)
        self.assertEqual(result.bundle["provenance"]["attempts"], 2)
        self.assertEqual(len(result.responses), 2)

    def test_fails_after_two_invalid_answers(self):
        agent = FakeAgent("not json", "{}")
        with self.assertRaises(ValueError) as caught:
            extract(flow(), "rec", "rec.json", agent.chat)
        self.assertEqual(len(agent.messages), 2)
        message = str(caught.exception)
        self.assertIn("no valid answer in 2 attempts", message)
        self.assertIn("scribbles must be a non-empty list", message)


class WriteTest(unittest.TestCase):
    def test_writes_library_and_replaces_old_workflows(self):
        result = extract(flow(), "rec", "rec.json", FakeAgent(json.dumps(valid_response())).chat)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rec"
            write(result, out)
            for name in ("context.json", "scribbles.json", "llm_responses.json"):
                self.assertTrue((out / name).is_file(), name)
            workflow = json.loads(
                (out / "workflows" / "explorer_create_folder.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(workflow["actions"]), 4)
            self.assertEqual(workflow["actions"][2]["source_n"], [4, 5, 6, 7])

            stale = out / "workflows" / "stale.json"
            stale.write_text("{}", encoding="utf-8")
            write(result, out)
            self.assertFalse(stale.exists())
            self.assertTrue((out / "workflows" / "open_file_explorer.json").is_file())


class DeclaredChainTest(unittest.TestCase):
    """The chain a declared plan produces: the record in the bundle, the runnable file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.chains = Path(self.tmp.name) / "chains"
        self.library = Path(self.tmp.name) / "library" / "rec"
        self.patch = patch.object(extract_module, "CHAINS_DIR", self.chains)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def run_planned(self, response=None):
        answer = planned_response() if response is None else response
        result = extract(
            planned_flow(), "rec", "rec.json",
            FakeAgent(json.dumps(answer)).chat, model="fake",
        )
        write(result, self.library)
        return result

    def test_the_plan_is_kept_with_the_intents_it_answered(self):
        result = self.run_planned()
        self.assertEqual(
            result.bundle["chain"],
            [
                {"step": 1, "intent": DECLARED[0], "scribble": "open_file_explorer",
                 "actions": [1], "wait_s": 3},
                {"step": 2, "intent": DECLARED[1], "scribble": "explorer_create_folder",
                 "actions": [2, 4, 5, 6, 7, 8]},
            ],
        )

    def test_the_chain_file_runs_the_scribbles_in_declared_order(self):
        result = self.run_planned()
        self.assertTrue(result.chain)
        data = json.loads((self.chains / "rec.json").read_text(encoding="utf-8"))
        self.assertEqual(data["chain"]["name"], "Create a folder")
        self.assertEqual(data["chain"]["source_flow"], "rec.json")
        self.assertEqual([step["n"] for step in data["steps"]], [1, 2])
        self.assertEqual(
            [step["scribble"] for step in data["steps"]],
            ["open_file_explorer", "explorer_create_folder"],
        )
        self.assertEqual(data["steps"][0]["intent"], DECLARED[0])
        for step in data["steps"]:
            self.assertTrue((self.library / step["workflow"]).is_file(), step["workflow"])

    def test_each_step_carries_its_own_settle_time(self):
        result = self.run_planned()
        delays = [step["delay_s"] for step in result.chain["steps"]]
        self.assertEqual(delays, [3.0, DEFAULT_STEP_DELAY])

    def test_a_wait_of_zero_is_kept_as_zero(self):
        answer = planned_response()
        answer["chain"][0]["wait_s"] = 0
        self.assertEqual(self.run_planned(answer).chain["steps"][0]["delay_s"], 0.0)

    def test_a_step_the_recording_misses_stays_out_of_the_runnable_chain(self):
        answer = planned_response()
        answer["chain"][1] = {"step": 2, "unobserved": "the folder was never named"}
        result = self.run_planned(answer)
        self.assertEqual(
            [step["scribble"] for step in result.chain["steps"]], ["open_file_explorer"]
        )
        self.assertEqual(result.bundle["chain"][1]["unobserved"],
                         "the folder was never named")

    def test_a_plan_with_nothing_behind_it_writes_no_chain(self):
        answer = planned_response()
        answer["chain"] = [{"step": 1, "unobserved": "nothing"},
                           {"step": 2, "unobserved": "nothing either"}]
        result = extract(
            planned_flow(), "rec", "rec.json", FakeAgent(json.dumps(answer)).chat
        )
        self.assertIsNone(result.chain)
        write(result, self.library)
        self.assertFalse((self.chains / "rec.json").exists())

    def test_re_extracting_without_a_plan_leaves_no_chain_behind(self):
        self.run_planned()
        self.assertTrue((self.chains / "rec.json").is_file())
        plain = extract(flow(), "rec", "rec.json",
                        FakeAgent(json.dumps(valid_response())).chat)
        write(plain, self.library)
        self.assertFalse((self.chains / "rec.json").exists())


if __name__ == "__main__":
    unittest.main()
