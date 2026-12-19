import unittest
from unittest.mock import patch

from workflow_scriber.shell import app
from workflow_scriber.tests._fixtures import scripted_console


class AppMenuTest(unittest.TestCase):
    def test_menu_includes_chain_options(self):
        self.assertIn("Chain scribbles", app.MENU)
        self.assertIn("Run a scribble chain", app.MENU)

    def test_dispatches_chain_and_run(self):
        console, _ = scripted_console("3", "4", "5")
        with patch.object(app, "Console", return_value=console), \
             patch.object(app.chain_cycle, "run") as build, \
             patch.object(app.chain_cycle, "run_chain") as run:
            self.assertEqual(app.main(), 0)
        build.assert_called_once_with(console)
        run.assert_called_once_with(console)


if __name__ == "__main__":
    unittest.main()
