import unittest

from workflow_scriber.__main__ import build_parser


class ParserTest(unittest.TestCase):
    def test_flow_argument_is_optional(self):
        self.assertIsNone(build_parser().parse_args(["extract"]).flow)
        self.assertEqual(build_parser().parse_args(["extract", "a.json"]).flow, "a.json")


if __name__ == "__main__":
    unittest.main()