import unittest

from workflow_scriber.identity import (
    candidates_from_record, identity_of, is_ambiguous, is_valid_choice,
    matches, matching_count, recorded_values, selector_for,
)


def card(name, path, aid="profileCardButton", cls=""):
    return {"control_type": "ButtonControl", "name": name, "automation_id": aid,
            "class_name": cls, "path": path,
            "rect": {"left": 0, "top": 0, "right": 9, "bottom": 9}}


def chooser():
    """Five profile cards that differ only by Name, as Chrome lays them out."""
    return [card(f"Open {who} profile", f"/1/{i}")
            for i, who in enumerate(["Erbaz", "erbaz prog", "Personal", "Work", "Your Chrome"])]


WORK = "Open Work profile"


def live(element, **over):
    """The UIA attributes a replayed selector would read back for ``element``."""
    return {"Name": element["name"], "ClassName": element["class_name"],
            "AutomationId": element["automation_id"], **over}


class IdentityOfTest(unittest.TestCase):
    def setUp(self):
        self.tree = chooser()
        self.work = self.tree[3]

    def test_shared_and_unique_attributes(self):
        identity = identity_of(self.work, self.tree)
        self.assertEqual(identity["matches"], {"name": 1, "automation_id": 5})
        self.assertEqual(identity["unique"], ["name"])
        self.assertEqual(identity["shared"], {"automation_id": 5})
        self.assertTrue(is_ambiguous(identity))

    def test_sibling_group_and_position(self):
        identity = identity_of(self.work, self.tree)
        self.assertEqual(identity["siblings"], 5)
        self.assertEqual(identity["position"], 3)

    def test_rivals_are_the_other_cards(self):
        rivals = identity_of(self.work, self.tree)["rivals"]
        self.assertEqual([r["name"] for r in rivals], [
            "Open Erbaz profile", "Open erbaz prog profile",
            "Open Personal profile", "Open Your Chrome profile",
        ])
        self.assertTrue(all(r["same_parent"] for r in rivals))
        self.assertTrue(all(r["automation_id"] == "profileCardButton" for r in rivals))

    def test_rivals_capped(self):
        tree = [card(f"row {i}", f"/1/{i}") for i in range(20)]
        identity = identity_of(tree[0], tree)
        self.assertEqual(len(identity["rivals"]), 12)
        self.assertTrue(identity["truncated"])

    def test_element_outside_a_captured_group_has_no_position(self):
        lone = card("Alone", "")
        identity = identity_of(lone, [lone, *self.tree])
        self.assertNotIn("siblings", identity)
        self.assertNotIn("position", identity)

    def test_values_a_selector_cannot_carry_are_not_attributes(self):
        """A comma splits criteria in the locator grammar, so it is not an identity."""
        comma = card("Open, Work", "/1/3")
        identity = identity_of(comma, [comma, card("Other", "/1/4")])
        self.assertEqual(identity["matches"], {"automation_id": 2})
        self.assertEqual(identity["unique"], [])
        self.assertTrue(is_ambiguous(identity))

    def test_no_attributes_only_a_place_in_the_tree(self):
        plain = card("", "/1/0", aid="")
        self.assertEqual(identity_of(plain, [plain]), {"siblings": 1, "position": 0})
        self.assertFalse(is_ambiguous(identity_of(plain, [plain])))

    def test_only_child_is_not_ambiguous(self):
        self.assertFalse(is_ambiguous(identity_of(self.work, [self.work])))


class SelectorForTest(unittest.TestCase):
    def setUp(self):
        self.values = recorded_values(card(WORK, "/1/3", cls="ChromeWidget"))

    def test_prefixes_in_requested_order(self):
        self.assertEqual(selector_for(self.values, ["name"]), f"name:{WORK}")
        self.assertEqual(
            selector_for(self.values, ["name", "automation_id", "class_name"]),
            f"name:{WORK},id:profileCardButton,class:ChromeWidget",
        )

    def test_missing_value_is_dropped(self):
        self.assertEqual(selector_for({"name": "New"}, ["name", "class_name"]), "name:New")

    def test_index_needs_a_position(self):
        self.assertEqual(selector_for(self.values, ["name", "index"], 3), f"name:{WORK},index:3")
        self.assertEqual(selector_for(self.values, ["index"], -1), "")

    def test_recorded_values_keep_only_usable(self):
        self.assertEqual(recorded_values(card("  New ", "/1/0", aid="")), {})
        self.assertEqual(recorded_values(card("Open, Work", "/1/0", aid="")), {})


class ValidChoiceTest(unittest.TestCase):
    def setUp(self):
        self.tree = chooser()
        self.values = recorded_values(self.tree[3])
        self.identity = identity_of(self.tree[3], self.tree)

    def choice(self, props):
        return is_valid_choice(props, self.values, self.identity)

    def test_unique_attribute_alone(self):
        self.assertEqual(self.choice(["name"]), (True, ""))

    def test_shared_attribute_alone_is_rejected(self):
        ok, reason = self.choice(["automation_id"])
        self.assertFalse(ok)
        self.assertIn("still matches 5 recorded elements", reason)
        self.assertIn("Open Erbaz profile", reason)

    def test_empty_list(self):
        self.assertIn("at least one property", self.choice([])[1])

    def test_unknown_property(self):
        self.assertIn("unknown properties ['title']", self.choice(["title"])[1])

    def test_property_the_element_lacks(self):
        self.assertIn("has no class_name", self.choice(["class_name"])[1])

    def test_index_alone(self):
        self.assertIn("add a property", self.choice(["index"])[1])

    def test_index_resolves_the_siblings_of_a_shared_attribute(self):
        self.assertEqual(self.choice(["automation_id", "index"]), (True, ""))
        self.assertEqual(
            matching_count(self.values, self.identity["rivals"], ["automation_id", "index"]), 1
        )

    def test_index_leaves_rivals_outside_the_group(self):
        tree = [*self.tree, card("Open Work profile", "/9/0")]
        identity = identity_of(self.tree[3], tree)
        ok, reason = is_valid_choice(["automation_id", "index"], self.values, identity)
        self.assertFalse(ok)
        self.assertIn("still matches 2 recorded elements", reason)


class CandidatesFromRecordTest(unittest.TestCase):
    def setUp(self):
        self.tree = chooser()
        self.work = self.tree[3]
        self.identity = identity_of(self.work, self.tree)

    def test_discriminating_sets_first_then_shortest(self):
        self.assertEqual(candidates_from_record(self.work, self.identity), [
            f"name:{WORK}", f"name:{WORK},id:profileCardButton", "id:profileCardButton",
        ])

    def test_without_facts_shorter_sets_come_first(self):
        out = candidates_from_record(self.work)
        self.assertEqual(out[:2], [f"name:{WORK}", "id:profileCardButton"])
        self.assertIn(f"name:{WORK},id:profileCardButton", out)

    def test_no_usable_values(self):
        self.assertEqual(candidates_from_record(card("", "/1/0", aid="")), [])
        self.assertEqual(candidates_from_record(None), [])


class MatchesTest(unittest.TestCase):
    def setUp(self):
        self.work = card(WORK, "/1/3", cls="ChromeWidget")

    def test_every_recorded_attribute_must_agree(self):
        self.assertEqual(matches(self.work, live(self.work)), (True, ""))
        ok, reason = matches(self.work, live(self.work, Name="Open Erbaz profile"))
        self.assertFalse(ok)
        self.assertEqual(reason, f"Name='Open Erbaz profile', the recording saw '{WORK}'")
        self.assertFalse(matches(self.work, live(self.work, AutomationId="other"))[0])

    def test_attributes_the_recording_never_saw_are_ignored(self):
        blank = card("New", "/1/3", aid="")
        self.assertEqual(matches(blank, live(blank, AutomationId="whatever")), (True, ""))

    def test_surrounding_whitespace_is_not_a_difference(self):
        self.assertEqual(matches(self.work, live(self.work, Name=f"  {WORK} ")), (True, ""))

    def test_comparison_covers_what_a_selector_can_carry(self):
        long = "N" * 130
        element = card(long, "/1/3", aid="")
        self.assertEqual(matches(element, live(element, Name=long + "tail")), (True, ""))
        self.assertFalse(matches(element, live(element, Name="O" * 130))[0])


if __name__ == "__main__":
    unittest.main()
