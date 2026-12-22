"""The grammars that turn recorded text back into an action, tested from the scriber.

``agent_capture`` records the selector an agent used and ``replay`` resolves it again, both through
``gui_agent.windows.uia.locator.parse_selector``; typed text reaches the screen through
``uiautomation.SendKeys``, which has its own syntax. What those functions read is a contract between
the two packages, so a break in it belongs in the suite that runs.
"""

import unittest

from gui_agent.windows.uia.locator import parse_selector
from gui_agent.windows.uia.patterns import literal_for_sendkeys


class SelectorGrammarTest(unittest.TestCase):
    def test_a_comma_in_a_title_is_part_of_the_name(self):
        self.assertEqual(
            parse_selector("name:Nisum Technologies, Inc. - Sign In - Google Chrome"),
            {"Name": "Nisum Technologies, Inc. - Sign In - Google Chrome"},
        )

    def test_a_comma_still_separates_criteria_when_a_prefix_follows(self):
        self.assertEqual(parse_selector("name:Login,class:Button"),
                         {"Name": "Login", "ClassName": "Button"})
        self.assertEqual(parse_selector("name:Submit, id:btnGo, index:2"),
                         {"Name": "Submit", "AutomationId": "btnGo", "index": "2"})

    def test_a_class_narrows_a_name_that_holds_a_comma(self):
        self.assertEqual(
            parse_selector("class:Chrome_WidgetWin_1,name:Nisum Technologies, Inc."),
            {"ClassName": "Chrome_WidgetWin_1", "Name": "Nisum Technologies, Inc."},
        )

    def test_automation_id_is_not_read_as_id(self):
        self.assertEqual(parse_selector("name:A,automation_id:b"),
                         {"Name": "A", "AutomationId": "b"})

    def test_a_bare_value_keeps_its_commas(self):
        self.assertEqual(parse_selector("Nisum Technologies, Inc."),
                         {"Name": "Nisum Technologies, Inc."})

    def test_a_colon_inside_a_value_is_literal(self):
        self.assertEqual(parse_selector("name:Time: 3:00,class:Edit"),
                         {"Name": "Time: 3:00", "ClassName": "Edit"})

    def test_a_word_after_a_comma_that_is_not_a_prefix_belongs_to_the_name(self):
        self.assertEqual(parse_selector("name:Hey, what now?"), {"Name": "Hey, what now?"})

    def test_a_criterion_without_a_value_is_nothing_to_search_by(self):
        for selector in ("name:", "name:,class:", ":"):
            with self.subTest(selector=selector):
                with self.assertRaises(ValueError):
                    parse_selector(selector)

    def test_an_empty_selector_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_selector("   ")


class TypedTextLiteralTest(unittest.TestCase):
    def test_a_brace_in_the_value_is_typed_not_read_as_a_key_name(self):
        self.assertEqual(literal_for_sendkeys("report {draft}.txt"),
                         "report {{draft}}.txt")
        self.assertEqual(literal_for_sendkeys("https://hcc.mynisum.com"),
                         "https://hcc.mynisum.com")
        self.assertEqual(literal_for_sendkeys("Muhammad Erbaz (Work)"),
                         "Muhammad Erbaz (Work)")


if __name__ == "__main__":
    unittest.main()
