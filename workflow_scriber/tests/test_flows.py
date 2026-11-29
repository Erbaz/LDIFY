import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_scriber import RECORDED_FLOWS_DIR
from workflow_scriber.flows import flow_path, latest_flow


class LatestFlowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = patch("workflow_scriber.flows.RECORDED_FLOWS_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, mtime):
        path = self.dir / name
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (mtime, mtime))
        return path

    def test_no_recordings(self):
        self.assertIsNone(latest_flow())

    def test_newest_recording_wins(self):
        self.write("workflow_old.json", 100)
        newest = self.write("workflow_new.json", 200)
        self.assertEqual(latest_flow(), newest)

    def test_replayed_copies_are_not_recordings(self):
        recording = self.write("workflow_1.json", 100)
        self.write("workflow_1.replayed.json", 200)
        self.assertEqual(latest_flow(), recording)


class FlowPathTest(unittest.TestCase):
    def test_empty_name_is_stamped(self):
        path = flow_path(None)
        self.assertEqual(path.parent, RECORDED_FLOWS_DIR)
        self.assertRegex(path.name, r"^workflow_\d{8}_\d{6}\.json$")

    def test_bare_name_resolves_in_recorded_flows(self):
        self.assertEqual(flow_path("case1.json"), RECORDED_FLOWS_DIR / "case1.json")

    def test_relative_path_is_kept(self):
        self.assertEqual(flow_path("other/case1.json"), Path("other/case1.json"))

    def test_absolute_path_is_kept(self):
        path = Path(tempfile.gettempdir()) / "case1.json"
        self.assertEqual(flow_path(str(path)), path)


if __name__ == "__main__":
    unittest.main()