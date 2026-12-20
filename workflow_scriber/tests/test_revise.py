import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import extract as extract_module
from workflow_scriber.extract import extract, write
from workflow_scriber.revise import proposal, set_chain
from workflow_scriber.tests._fixtures import FakeAgent, planned_flow, planned_response


def extraction():
    answer = json.dumps(planned_response())
    return extract(planned_flow(), "rec", "rec.json", FakeAgent(answer).chat)


CHAIN = [
    {"step": 1, "scribble": "open_file_explorer", "actions": [1], "wait_s": 3},
    {"step": 2, "scribble": "explorer_create_folder", "actions": [2, 4, 5, 6, 7, 8]},
]


class ProposalTest(unittest.TestCase):
    def test_no_block_means_no_change_asked_for(self):
        self.assertEqual(proposal("Step 1 only opens the window; nothing to change."),
                         (None, None))

    def test_the_chain_comes_out_of_the_fenced_block(self):
        reply = f"Swapped.\n```json\n{json.dumps({'chain': CHAIN[::-1]})}\n```"
        chain, error = proposal(reply)
        self.assertIsNone(error)
        self.assertEqual([entry["step"] for entry in chain], [2, 1])

    def test_a_block_without_a_chain_is_reported_not_applied(self):
        chain, error = proposal('ok:\n```json\n{"scribbles": []}\n```')
        self.assertIsNone(chain)
        self.assertIn("no \"chain\" list", error)

    def test_a_broken_block_is_reported(self):
        chain, error = proposal("```json\n{chain: oops}\n```")
        self.assertIsNone(chain)
        self.assertIn("not valid JSON", error)

    def test_only_the_proposed_block_is_read(self):
        prose = "I first tried ```json\n{\"chain\": [{\"step\": 9}]}\n```\nthen fixed it:\n"
        prose += "```json\n" + json.dumps({"chain": CHAIN}) + "\n```"
        chain, _ = proposal(prose)
        self.assertEqual([entry["step"] for entry in chain], [1, 2])


class SetChainTest(unittest.TestCase):
    def test_a_longer_wait_is_applied_to_both_views(self):
        slower = [dict(CHAIN[0]), dict(CHAIN[1], wait_s=8)]
        self.assertEqual(set_chain(extraction(), slower), [])

    def test_the_human_may_reorder_what_the_model_must_not(self):
        result = extraction()
        self.assertEqual(set_chain(result, CHAIN[::-1]), [])
        self.assertEqual([entry["step"] for entry in result.bundle["chain"]], [2, 1])
        self.assertEqual([step["scribble"] for step in result.chain["steps"]],
                         ["explorer_create_folder", "open_file_explorer"])
        self.assertEqual([step["n"] for step in result.chain["steps"]], [2, 1])

    def test_a_step_the_recording_does_not_support_is_refused(self):
        invented = [dict(CHAIN[0], actions=[1, 3]), CHAIN[1]]
        self.assertTrue(any("actions of scribble" in error
                            for error in set_chain(extraction(), invented)))

    def test_one_action_cannot_carry_two_steps(self):
        doubled = [dict(CHAIN[0], actions=[1, 2]), dict(CHAIN[1], actions=[2, 4, 5, 6, 7, 8])]
        self.assertTrue(any("already realize" in error
                            for error in set_chain(extraction(), doubled)))

    def test_a_gap_still_has_to_be_reported_as_one(self):
        self.assertTrue(set_chain(extraction(), [CHAIN[0]]))

    def test_an_applied_change_replaces_the_runnable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            chains = Path(tmp) / "chains"
            with patch.object(extract_module, "CHAINS_DIR", chains):
                result = extraction()
                write(result, Path(tmp) / "rec")
                self.assertEqual(set_chain(result, [dict(CHAIN[0], wait_s=30), CHAIN[1]]), [])
                write(result, Path(tmp) / "rec")
                data = json.loads((chains / "rec.json").read_text(encoding="utf-8"))
                self.assertEqual([step["delay_s"] for step in data["steps"]], [30.0, 1.0])

    def test_discarding_leaves_no_chain_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            chains = Path(tmp) / "chains"
            with patch.object(extract_module, "CHAINS_DIR", chains):
                result = extraction()
                write(result, Path(tmp) / "rec")
                self.assertEqual(set_chain(result, None), [])
                write(result, Path(tmp) / "rec")
                self.assertFalse((chains / "rec.json").exists())
                self.assertNotIn("chain", result.bundle)
                self.assertEqual(len(result.bundle["scribbles"]), 2)


if __name__ == "__main__":
    unittest.main()
