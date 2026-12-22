import unittest
from unittest.mock import patch

from workflow_scriber.shell import app
from workflow_scriber.tests._fixtures import scripted_console


class AppMenuTest(unittest.TestCase):
    def test_menu_includes_chain_options(self):
        self.assertIn("Chain scribbles", app.MENU)
        self.assertIn("Run a scribble chain", app.MENU)
        self.assertIn("Review what an agent proposed", app.MENU)

    def test_dispatches_chain_and_run(self):
        console, _ = scripted_console("1", "2", "3", "4", "5", "6")
        with patch.object(app, "Console", return_value=console), \
             patch.object(app.record_cycle, "run", return_value=None) as record, \
             patch.object(app.review_cycle, "run") as review, \
             patch.object(app.replay_cycle, "run") as replay, \
             patch.object(app.chain_cycle, "run") as build, \
             patch.object(app.chain_cycle, "run_chain") as run, \
             patch.object(app.proposal_cycle, "run") as proposals:
            self.assertEqual(app.main(), 0)
        record.assert_called_once_with(console)
        replay.assert_called_once_with(console)
        build.assert_called_once_with(console)
        run.assert_called_once_with(console)
        proposals.assert_called_once_with(console)
        review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
