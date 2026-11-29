import unittest

from workflow_scriber.tests._fixtures import scripted_console as console

LABELS = ["open", "delete", "close"]


class AskTest(unittest.TestCase):
    def test_answer_is_stripped(self):
        ui, _ = console("  case1  ")
        self.assertEqual(ui.ask("name? "), "case1")

    def test_prompt_and_output_go_to_the_stream(self):
        ui, out = console("x")
        ui.say("hello")
        ui.ask("name? ")
        self.assertEqual(out.getvalue(), "hello\nname? ")


class ConfirmTest(unittest.TestCase):
    def test_empty_takes_the_default(self):
        ui, _ = console("")
        self.assertFalse(ui.confirm("Extract?"))
        ui, _ = console("")
        self.assertTrue(ui.confirm("Extract?", default=True))

    def test_yes_and_no(self):
        for answer, expected in (("y", True), ("yes", True), ("n", False), ("no", False)):
            ui, _ = console(answer)
            self.assertIs(ui.confirm("Extract?"), expected)

    def test_unknown_answer_asks_again(self):
        ui, out = console("maybe", "y")
        self.assertTrue(ui.confirm("Extract?"))
        self.assertIn("Answer y or n.", out.getvalue())


class ChooseTest(unittest.TestCase):
    def test_number_selects(self):
        ui, _ = console("2")
        self.assertEqual(ui.choose(LABELS, "pick: "), 1)

    def test_empty_cancels(self):
        ui, _ = console("")
        self.assertIsNone(ui.choose(LABELS, "pick: "))

    def test_out_of_range_asks_again(self):
        ui, out = console("9", "0", "1")
        self.assertEqual(ui.choose(LABELS, "pick: "), 0)
        self.assertIn("Enter a number from 1 to 3", out.getvalue())

    def test_labels_are_listed(self):
        ui, out = console("1")
        ui.choose(LABELS, "pick: ")
        self.assertIn("  2) delete", out.getvalue())


class ChooseManyTest(unittest.TestCase):
    def test_numbers(self):
        ui, _ = console("1,3")
        self.assertEqual(ui.choose_many(LABELS, "keep: "), [0, 2])

    def test_range(self):
        ui, _ = console("2-3")
        self.assertEqual(ui.choose_many(LABELS, "keep: "), [1, 2])

    def test_all_and_none(self):
        ui, _ = console("all")
        self.assertEqual(ui.choose_many(LABELS, "keep: "), [0, 1, 2])
        ui, _ = console("none")
        self.assertEqual(ui.choose_many(LABELS, "keep: "), [])

    def test_duplicates_collapse(self):
        ui, _ = console("3,1,3")
        self.assertEqual(ui.choose_many(LABELS, "keep: "), [0, 2])

    def test_empty_asks_again_there_is_no_default(self):
        ui, out = console("", "1")
        self.assertEqual(ui.choose_many(LABELS, "keep: "), [0])
        self.assertIn("all, or none", out.getvalue())

    def test_bad_token_asks_again(self):
        for answer in ("0", "4", "1-9", "3-1", "open"):
            ui, _ = console(answer, "all")
            self.assertEqual(ui.choose_many(LABELS, "keep: "), [0, 1, 2])


if __name__ == "__main__":
    unittest.main()