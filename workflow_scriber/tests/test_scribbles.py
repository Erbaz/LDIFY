import unittest

from workflow_scriber.card import context_card
from workflow_scriber.fingerprint import Fingerprint
from workflow_scriber.identity import identity_of
from workflow_scriber.materialize import describe_scribbles, workflow_flow
from workflow_scriber.normalize import normalize
from workflow_scriber.prompt import SYSTEM_PROMPT, render_user
from workflow_scriber.snapshot import DiscoveredElement
from workflow_scriber.tests._fixtures import (
    DECLARED, flow, planned_flow, planned_response, valid_response,
)
from workflow_scriber.validate import validate
from workflow_scriber.win32_input import chord_sendkeys, escape_sendkeys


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

    def test_a_typed_value_is_carried_through(self):
        self.assertEqual(self.scribbles[0]["steps"][2],
                         {"intent": "Name it", "actions": [4, 5, 6, 7], "typed": "Test"})

    def test_requires_is_carried_through(self):
        response = valid_response()
        response["scribbles"][0]["requires"] = "File Explorer open on a folder."
        self.assertEqual(
            describe_scribbles(response)[0]["requires"], "File Explorer open on a folder."
        )

    def test_workflow_is_renumbered_subset(self):
        wf = workflow_flow(self.scribbles[0], self.flow, "rec", "rec.json")
        self.assertEqual([a["n"] for a in wf["actions"]], list(range(1, 5)))
        self.assertEqual([a["source_n"] for a in wf["actions"]], [1, 2, [4, 5, 6, 7], 8])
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


OMNIBOX = {"control_type": "EditControl", "name": "Address and search bar",
           "automation_id": "view_1", "class_name": "OmniboxViewViews"}
URL_KEYS = (tuple("https") + ("+;",) + tuple("//mynisum.com")
            + ("{BACKSPACE}",) * 3 + tuple("okta.com"))
URL = "https://mynisum.okta.com"
TYPED_KEYS = ("{TAB}", "^a") + URL_KEYS + ("{ENTER}",)
URL_RUN = list(range(3, 3 + len(URL_KEYS)))
OPEN = 3 + len(URL_KEYS)


def typing_flow():
    """A login recording's centre: 33 keys and 3 corrections enter one address."""
    return {
        "session": {"id": "s_url", "started": "2026-12-20T09:00:00+00:00"},
        "actions": [
            {"n": i + 1, "ts": f"2026-12-20T09:00:{i:02d}+00:00", "tool": "press_key",
             "args": {"key": key}, "focus": OMNIBOX}
            for i, key in enumerate(TYPED_KEYS)
        ],
    }


def typing_response(*steps):
    return {
        "recording": {"title": "Open the company sign-in page",
                      "summary": "Typed an Okta address into Chrome's address bar."},
        "annotations": [{"action": n, "observed": "Pressed a key.", "purpose": ""}
                        for n in range(1, len(TYPED_KEYS) + 1)],
        "scribbles": [{
            "id": "chrome_type_url",
            "title": "Type an address in the Chrome address bar",
            "description": "With the address bar focused, selects it, types an address "
                           "and opens it.",
            "requires": "",
            "start_state": _STATE,
            "end_state": _STATE,
            "actions": list(range(1, len(TYPED_KEYS) + 1)),
            "identify": [],
            "steps": list(steps),
        }],
    }


def url_steps():
    return [
        {"intent": "Select the address bar", "actions": [1, 2]},
        {"intent": "Type the address", "actions": list(URL_RUN), "typed": URL},
        {"intent": "Open it", "actions": [OPEN]},
    ]


class TypedStepTest(unittest.TestCase):
    def setUp(self):
        self.flow = typing_flow()
        self.normalized = normalize(self.flow)

    def assertError(self, fragment, *steps):
        errors = validate(typing_response(*steps), self.normalized)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_the_url_is_one_typed_step(self):
        self.assertEqual(validate(typing_response(*url_steps()), self.normalized), [])

    def test_an_uncollapsed_run_is_rejected(self):
        self.assertError(
            f'give that run its own step with "typed": {URL!r}',
            {"intent": "Select the address bar", "actions": [1, 2]},
            {"intent": "Type the address", "actions": list(URL_RUN)},
            {"intent": "Open it", "actions": [OPEN]},
        )

    def test_a_value_the_keys_do_not_produce_is_rejected(self):
        self.assertError("but the recorded keys leave",
                         {"intent": "Type the address", "actions": list(URL_RUN),
                          "typed": "https://mynisum.com"})

    def test_a_command_key_cannot_be_inside_a_value(self):
        all_at_once = {"intent": "All of it", "actions": list(range(1, OPEN + 1)), "typed": URL}
        self.assertError("not one typing run", all_at_once)

    def test_a_single_key_is_not_a_value(self):
        self.assertError("not a single key",
                         {"intent": "Open it", "actions": [OPEN], "typed": "a"})

    def test_a_value_has_a_length_bound(self):
        self.assertError("at most 400 chars",
                         {"intent": "Type the address", "actions": list(URL_RUN),
                          "typed": URL * 20})

    def test_collapse_produces_one_press_key_per_step(self):
        scribble = typing_response(*url_steps())["scribbles"][0]
        actions = workflow_flow(scribble, self.flow, "url", "url.json")["actions"]
        self.assertEqual([a["args"]["key"] for a in actions],
                         ["{TAB}", "{Ctrl}a", URL, "{ENTER}"])
        self.assertEqual([a["source_n"] for a in actions], [1, 2, list(URL_RUN), OPEN])
        self.assertEqual(actions[2]["typed"], URL)
        self.assertEqual(actions[2]["focus"]["class_name"], "OmniboxViewViews")

    def test_a_literal_brace_in_a_value_stays_literal(self):
        scribble = typing_response(*url_steps())["scribbles"][0]
        scribble["steps"][1]["typed"] = "a{b}c"
        action = workflow_flow(scribble, self.flow, "url", "url.json")["actions"][2]
        self.assertEqual(action["args"]["key"], "a{{}b{}}c")


class SendKeysSyntaxTest(unittest.TestCase):
    def test_sendkeys_names_the_modifiers_the_recorder_wrote_as_prefixes(self):
        self.assertEqual(chord_sendkeys("^a"), "{Ctrl}a")
        self.assertEqual(chord_sendkeys("+;"), "{Shift};")
        self.assertEqual(chord_sendkeys("%{F4}"), "{Alt}{F4}")
        self.assertEqual(chord_sendkeys("^{DEL}"), "{Ctrl}{DEL}")

    def test_a_plain_key_and_a_lone_prefix_are_left_as_they_are(self):
        for key in ("a", "{ENTER}", "https", "^", "+"):
            self.assertEqual(chord_sendkeys(key), key)

    def test_only_a_doubled_brace_is_a_brace(self):
        self.assertEqual(escape_sendkeys("a{b}c"), "a{{}b{}}c")
        self.assertEqual(escape_sendkeys(URL), URL)


class DeclaredChainTest(unittest.TestCase):
    """The gate on a mapped plan: an answer must not be able to fill a step by invention."""

    def setUp(self):
        self.normalized = normalize(planned_flow())
        self.response = planned_response()

    def errors(self):
        return validate(self.response, self.normalized)

    def assertError(self, fragment):
        errors = self.errors()
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_a_plan_the_recording_supports_is_valid(self):
        self.assertEqual(self.errors(), [])

    def test_a_wait_of_zero_means_start_the_next_step_at_once(self):
        self.response["chain"][0]["wait_s"] = 0
        self.assertEqual(self.errors(), [])

    def test_a_wait_the_recording_cannot_explain_is_rejected(self):
        self.response["chain"][0]["wait_s"] = 3600
        self.assertError("wait_s must be between 0 and 60")

    def test_a_wait_has_to_be_a_number_of_seconds(self):
        self.response["chain"][0]["wait_s"] = "a couple"
        self.assertError("wait_s must be a number of seconds")

    def test_the_prompt_grounds_a_wait_in_the_pauses_the_user_made(self):
        section = SYSTEM_PROMPT.split("CHAINING WHAT THE USER DECLARED", 1)[1]
        section = section.split("WHAT TO PRODUCE", 1)[0]
        self.assertIn("wait_s", section)
        self.assertIn("gap_s", section)

    def test_the_plan_reaches_the_prompt_with_the_actions(self):
        card = context_card(self.normalized)
        self.assertEqual([step["intent"] for step in card["declared"]], DECLARED)
        user = render_user(card)
        self.assertIn("DECLARED STEPS", user)
        self.assertIn("2. Create a folder named Test", user)

    def test_an_undecomposed_recording_gets_no_plan_section(self):
        card = context_card(normalize(flow()))
        self.assertEqual(card["declared"], [])
        self.assertNotIn("DECLARED STEPS", render_user(card))

    def test_a_declared_step_left_unanswered_is_rejected(self):
        self.response["chain"].pop()
        self.assertError("missing [2]")

    def test_an_empty_chain_still_has_to_answer_the_plan(self):
        self.response["chain"] = []
        self.assertError("chain must hold one entry per declared step")

    def test_a_step_the_recording_does_not_support_is_reported_not_invented(self):
        self.response["chain"][1] = {
            "step": 2, "unobserved": "no folder was ever named; typing stopped at action 8",
        }
        self.assertEqual(self.errors(), [])

    def test_an_unobserved_step_has_to_say_why(self):
        self.response["chain"][1] = {"step": 2, "unobserved": "  "}
        self.assertError("unobserved must explain")

    def test_an_unobserved_step_cannot_also_claim_actions(self):
        self.response["chain"][1] = {
            "step": 2, "unobserved": "nothing named the folder", "actions": [4],
        }
        self.assertError("cannot be unobserved and claim actions too")

    def test_only_a_returned_scribble_can_carry_a_step(self):
        self.response["chain"][0]["scribble"] = "explorer_do_anything"
        self.assertError("is not one of the returned scribbles")

    def test_a_step_cannot_reach_outside_its_scribble(self):
        self.response["chain"][1]["actions"] = [4, 9]
        self.assertError("are not actions of scribble")

    def test_one_action_cannot_realize_two_steps(self):
        self.response["chain"][0]["actions"] = [1, 2]
        self.assertError("already realize declared step")

    def test_a_step_has_to_run_in_recording_order(self):
        self.response["chain"][1]["actions"] = [2, 8, 4]
        self.assertError("must be in recording order")

    def test_a_step_number_the_user_never_declared(self):
        self.response["chain"][0]["step"] = 5
        self.assertError("not declared [5]")

    def test_the_order_is_the_users_not_the_models(self):
        self.response["chain"].reverse()
        self.assertError("must follow the declared order [1, 2], not [2, 1]")

    def test_a_chain_without_a_declared_plan_is_rejected(self):
        self.assertEqual(
            validate(planned_response(), normalize(flow()))[0],
            'answer "scribbles" only: this recording has no declared steps to chain',
        )


if __name__ == "__main__":
    unittest.main()
