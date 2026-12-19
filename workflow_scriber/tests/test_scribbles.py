import unittest

from workflow_scriber.card import context_card
from workflow_scriber.fingerprint import Fingerprint
from workflow_scriber.identity import identity_of
from workflow_scriber.materialize import describe_scribbles, workflow_flow
from workflow_scriber.normalize import normalize
from workflow_scriber.snapshot import DiscoveredElement
from workflow_scriber.tests._fixtures import flow, valid_response
from workflow_scriber.validate import validate


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.normalized = normalize(flow())
        self.response = valid_response()
        self.first = self.response["scribbles"][0]

    def errors(self):
        return validate(self.response, self.normalized)

    def assertError(self, fragment):
        errors = self.errors()
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_valid_response(self):
        self.assertEqual(self.errors(), [])

    def test_not_an_object(self):
        self.assertEqual(validate([], self.normalized), ["the answer must be a JSON object"])

    def test_missing_recording_summary(self):
        self.response["recording"]["summary"] = ""
        self.assertError("recording.title and recording.summary")

    def test_missing_annotation(self):
        self.response["annotations"].pop()
        self.assertError("actions not annotated: [10]")

    def test_duplicate_annotation(self):
        self.response["annotations"].append(dict(self.response["annotations"][0]))
        self.assertError("action 1 is annotated more than once")

    def test_annotation_unknown_action(self):
        self.response["annotations"][0]["action"] = 99
        self.assertError("99 is not a recorded action")

    def test_no_scribbles(self):
        self.response["scribbles"] = []
        self.assertError("scribbles must be a non-empty list")

    def test_bad_and_duplicate_ids(self):
        self.response["scribbles"][1]["id"] = "Bad Id"
        self.assertError("id must be snake_case")
        self.response["scribbles"][1]["id"] = "explorer_create_folder"
        self.assertError("is duplicated")

    def test_unknown_action(self):
        self.first["actions"].append(42)
        self.assertError("unknown action ids [42]")

    def test_out_of_order_actions(self):
        self.first["actions"] = [2, 1, 4, 5, 6, 7, 8]
        self.assertError("recording order")

    def test_unreplayable_action(self):
        self.first["actions"] = [1, 2, 3, 4, 5, 6, 7, 8]
        self.first["steps"][1]["actions"] = [2, 3]
        self.assertError("[3] are not replayable")

    def test_duplicate_action_set(self):
        self.response["scribbles"][1]["actions"] = list(self.first["actions"])
        self.response["scribbles"][1]["steps"] = [
            {"intent": "all", "actions": list(self.first["actions"])},
        ]
        self.assertError("has the same actions as scribble 'explorer_create_folder'")

    def test_steps_must_cover_actions_in_order(self):
        self.first["steps"].pop()
        self.assertError("steps must split")
        self.first["steps"] = [
            {"intent": "x", "actions": [2]},
            {"intent": "y", "actions": [1, 4, 5, 6, 7, 8]},
        ]
        self.assertError("steps must split")

    def test_step_without_intent(self):
        self.first["steps"][0]["intent"] = ""
        self.assertError("needs a non-empty intent")

    def test_long_description(self):
        self.first["description"] = "x" * 601
        self.assertError("at most 600 chars")

    def test_missing_requires(self):
        del self.first["requires"]
        self.assertError("requires must be a string")

    def test_non_string_requires(self):
        self.first["requires"] = ["File Explorer open"]
        self.assertError("requires must be a string")

    def test_long_requires(self):
        self.first["requires"] = "x" * 201
        self.assertError("at most 200 chars")

    def test_empty_requires_is_valid(self):
        self.first["requires"] = ""
        self.assertEqual(self.errors(), [])


class ContextCardTest(unittest.TestCase):
    def test_drops_empty_fields_and_marks_unreplayable(self):
        card = context_card(normalize(flow()))
        by_n = {a["n"]: a for a in card["actions"]}
        self.assertEqual(card["recording"]["id"], "s_test")
        self.assertNotIn("replayable", by_n[1])
        self.assertIs(by_n[3]["replayable"], False)
        self.assertNotIn("identity_conflict", by_n[1])
        self.assertTrue(by_n[2]["identity_conflict"])
        self.assertEqual(by_n[1]["visible"], ["New [Button]"])
        self.assertEqual(card["typing_spans"][0]["text"], "Test")


class MaterializeTest(unittest.TestCase):
    def setUp(self):
        self.flow = flow()
        self.scribbles = describe_scribbles(valid_response())

    def test_describe_points_at_workflow_file(self):
        first, second = self.scribbles
        self.assertEqual(first["workflow"], "workflows/explorer_create_folder.json")
        self.assertEqual(second["workflow"], "workflows/open_file_explorer.json")

    def test_no_extra_fields(self):
        self.assertEqual(set(self.scribbles[0]), {
            "id", "title", "description", "requires", "start_state", "end_state",
            "actions", "identify", "steps", "workflow",
        })
        self.assertEqual(set(self.scribbles[0]["steps"][0]), {"intent", "actions"})

    def test_requires_is_carried_through(self):
        response = valid_response()
        response["scribbles"][0]["requires"] = "File Explorer open on a folder."
        self.assertEqual(
            describe_scribbles(response)[0]["requires"], "File Explorer open on a folder."
        )

    def test_workflow_is_renumbered_subset(self):
        wf = workflow_flow(self.scribbles[0], self.flow, "rec", "rec.json")
        self.assertEqual([a["n"] for a in wf["actions"]], list(range(1, 8)))
        self.assertEqual([a["source_n"] for a in wf["actions"]], [1, 2, 4, 5, 6, 7, 8])
        self.assertEqual(wf["session"]["id"], "rec/explorer_create_folder")
        self.assertEqual(wf["session"]["source_flow"], "rec.json")
        self.assertEqual(wf["workflow"], {
            "id": "explorer_create_folder",
            "title": "Create a folder in File Explorer",
            "description": "Opens File Explorer and creates a named folder.",
            "prerequisite": "",
            "start_state": self.scribbles[0]["start_state"],
            "end_state": self.scribbles[0]["end_state"],
        })
        self.assertNotIn("visible", wf["actions"][0])
        self.assertNotIn("pruned", wf["session"])

    def test_foreground_selectors_go_first(self):
        wf = workflow_flow(self.scribbles[0], self.flow, "rec", "rec.json")
        args = wf["actions"][1]["args"]
        self.assertEqual(args["selectors"], ["name:New", "class:Button", "name:Separator"])
        self.assertEqual(args["selector"], "name:New")

    def test_source_flow_untouched(self):
        workflow_flow(self.scribbles[0], self.flow, "rec", "rec.json")
        self.assertEqual(self.flow["actions"][1]["args"]["selector"], "name:Separator")
        self.assertIn("visible", self.flow["actions"][0])

    def test_pruned_source_stays_pruned(self):
        self.flow["session"]["pruned"] = True
        wf = workflow_flow(self.scribbles[1], self.flow, "rec", "rec.replayed.json")
        self.assertTrue(wf["session"]["pruned"])


class IdentifyTest(unittest.TestCase):
    """The property the LLM chooses for an ambiguous click decides the selector."""

    def setUp(self):
        self.normalized = normalize(profile_flow())
        self.by_n = {a["n"]: a for a in self.normalized["actions"]}
        self.response = _profile_response(identify=[{"action": 1, "by": ["name"]}])

    def errors(self):
        return validate(self.response, self.normalized)

    def assertError(self, fragment):
        found = self.errors()
        self.assertTrue(any(fragment in e for e in found), found)

    def test_card_click_is_reported_as_ambiguous(self):
        identity = self.by_n[1]["identity"]
        self.assertEqual(identity["shared"], {"automation_id": 5})
        self.assertEqual(identity["unique"], ["name"])

    def test_values_reach_the_prompt_in_full(self):
        self.assertEqual(self.by_n[1]["identity"]["values"]["name"], WORK)
        self.assertEqual(self.by_n[1]["selector"], "id:profileCardButton")

    def test_choice_that_is_valid(self):
        self.assertEqual(self.errors(), [])

    def test_missing_choice_is_rejected(self):
        self.response["scribbles"][0]["identify"] = []
        self.assertError("identify must name the properties that distinguish action(s) [1]")

    def test_key_press_needs_no_choice(self):
        self.response["scribbles"][0]["actions"] = [2]
        self.response["scribbles"][0]["steps"] = [{"intent": "Confirm", "actions": [2]}]
        self.response["scribbles"][0]["identify"] = []
        self.assertEqual(self.errors(), [])

    def test_choice_for_another_action_is_rejected(self):
        self.response["scribbles"][0]["identify"] = [{"action": 7, "by": ["name"]}]
        self.assertError("is not an action of this scribble")

    def test_duplicate_choice_is_rejected(self):
        self.response["scribbles"][0]["identify"].append({"action": 1, "by": ["name"]})
        self.assertError("for action 1 twice")

    def test_choice_on_a_key_press_is_rejected(self):
        self.response["scribbles"][0]["identify"] = [{"action": 2, "by": ["name"]}]
        self.assertError("it reaches no element")

    def test_shared_attribute_alone_is_rejected(self):
        self.response["scribbles"][0]["identify"] = [{"action": 1, "by": ["automation_id"]}]
        self.assertError("still matches 5 recorded elements")

    def test_unknown_property_is_rejected(self):
        self.response["scribbles"][0]["identify"] = [{"action": 1, "by": ["title"]}]
        self.assertError("unknown properties")

    def test_materialized_selector_leads_with_the_choice(self):
        scribble = describe_scribbles(self.response)[0]
        self.assertEqual(scribble["identify"], [{"action": 1, "by": ["name"]}])
        wf = workflow_flow(scribble, profile_flow(), "rec", "rec.json")
        args = wf["actions"][0]["args"]
        self.assertEqual(args["selector"], f"name:{WORK}")
        self.assertEqual(args["selectors"], [
            f"name:{WORK}", f"name:{WORK},id:profileCardButton", "id:profileCardButton",
        ])
        self.assertEqual(args["identify_by"], ["name"])

    def test_evidence_is_dropped_from_the_workflow(self):
        wf = workflow_flow(describe_scribbles(self.response)[0], profile_flow(), "rec", "rec.json")
        identity = wf["actions"][0]["identity"]
        self.assertNotIn("rivals", identity)
        self.assertNotIn("values", identity)
        self.assertEqual(identity["shared"], {"automation_id": 5})

    def test_recorded_evidence_ranks_candidates_without_a_choice(self):
        """An older bundle with no identify block still gets the ambiguity re-ranked."""
        response = _profile_response(identify=[])
        scribble = describe_scribbles(response)[0]
        self.assertEqual(scribble["identify"], [])
        args = workflow_flow(scribble, profile_flow(), "rec", "rec.json")["actions"][0]["args"]
        self.assertEqual(args["selector"], f"name:{WORK}")

    def test_source_flow_untouched(self):
        workflow_flow(describe_scribbles(self.response)[0], profile_flow(), "rec", "rec.json")
        source = profile_flow()["actions"][0]["args"]
        self.assertEqual(source["selector"], "id:profileCardButton")


CARDS = [
    DiscoveredElement(
        selector="id:profileCardButton", rect=(0, 0, 9, 9), depth=3,
        fingerprint=Fingerprint("ButtonControl", f"Open {who} profile",
                                "profileCardButton", "", (0, 0, 9, 9), 300, False),
        control_type="ButtonControl", window_title="Google Chrome", window_pid=300,
        path=f"/1/{i}",
    )
    for i, who in enumerate(["Erbaz", "erbaz prog", "Personal", "Work", "Your Chrome"])
]
WORK = "Open Work profile"
_STATE = {"summary": "Chrome profile chooser.", "windows": [], "focus": None, "elements": []}


def profile_flow():
    """The action a recorder writes for the Work card: element dict, facts from the tree."""
    work = CARDS[3]
    return {
        "session": {"id": "s_profiles", "started": "2026-12-18T09:00:00+00:00"},
        "actions": [
            {"n": 1, "ts": "2026-12-18T09:00:01+00:00", "tool": "click_element",
             "args": {"double_click": False, "selector": "id:profileCardButton",
                      "selectors": ["id:profileCardButton", f"name:{WORK}"]},
             "point": {"x": 5, "y": 5}, "element": work.fingerprint.to_dict(),
             "identity": identity_of(work, CARDS), "state_before": _STATE,
             "state_after": _STATE},
            {"n": 2, "ts": "2026-12-18T09:00:02+00:00", "tool": "press_key",
             "args": {"key": "{ENTER}"}},
        ],
    }


def _profile_response(identify):
    return {
        "recording": {"title": "Open a Chrome profile", "summary": "Picked the Work profile."},
        "annotations": [
            {"action": 1, "observed": "Clicked the Work profile card.", "purpose": "Choose it."},
            {"action": 2, "observed": "Pressed Enter.", "purpose": ""},
        ],
        "scribbles": [{
            "id": "chrome_open_work_profile",
            "title": "Open the Work Chrome profile",
            "description": "From the profile chooser, opens the Work profile window.",
            "requires": "",
            "start_state": _STATE,
            "end_state": _STATE,
            "actions": [1, 2],
            "identify": identify,
            "steps": [
                {"intent": "Choose the profile", "actions": [1]},
                {"intent": "Confirm", "actions": [2]},
            ],
        }],
    }


if __name__ == "__main__":
    unittest.main()
