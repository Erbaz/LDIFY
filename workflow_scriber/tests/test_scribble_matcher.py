import json
import tempfile
import unittest
from pathlib import Path

from workflow_scriber.scribble_matcher import (
    Match, chain_match, descriptions_differ, match, matches, section,
)

WINDOW = {"title": "Docs - File Explorer", "pid": 100, "process": "explorer.exe"}


class FakeEntry:
    """The parts of ``catalog.Scribble`` the matcher reads."""

    def __init__(self, recording, sid, path, description="", start_state=None):
        self.recording = recording
        self.id = sid
        self.path = Path(path)
        self.description = description
        self.start_state = start_state or {}


def element(name, control_type="ButtonControl", **kw):
    return {"control_type": control_type, "name": name,
            "automation_id": kw.get("automation_id", ""),
            "class_name": kw.get("class_name", ""), "window_title": WINDOW["title"]}


def click(n, name, tool="click_element", title=None, text=None, key=None):
    args = {"selector": f"name:{name}"}
    if text is not None:
        args["text"] = text
    if key is not None:
        args["key"] = key
    window = {**WINDOW, "title": title or WINDOW["title"]}
    return {"n": n, "tool": tool, "args": args, "element": element(name),
            "window": window, "focus": element("Search", "EditControl")}


class MatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def entry(self, sid, actions, description="", start_state=None):
        path = self.root / f"{sid}.json"
        path.write_text(json.dumps({"actions": actions}), encoding="utf-8")
        return FakeEntry("case1", sid, path, description, start_state)

    def test_an_identical_run_scores_high_on_shared_controls(self):
        proposed = {"id": "again", "actions": [1, 2], "start_state": {}}
        flow = {"actions": [click(1, "New"), click(2, "Close", tool="press_key", key="{ESC}")]}
        entry = self.entry("open", flow["actions"])
        found = match(proposed, flow, entry)
        self.assertEqual(found.score, 1.0)
        self.assertIn("same controls: Close, New", " | ".join(found.reasons))
        self.assertIn("same window: Docs - File Explorer", found.reasons)

    def test_the_text_entered_is_reported_as_the_difference(self):
        entry = self.entry("search", [click(1, "Search", tool="type_text", text="receipt")])
        flow = {"actions": [click(1, "Search", tool="type_text", text="invoice")]}
        found = match({"id": "new", "actions": [1]}, flow, entry)
        self.assertGreater(found.score, 0.4, "same control, so the tools and identity agree")
        self.assertIn("the text entered differs: 'invoice' vs 'receipt'",
                      " | ".join(found.reasons))

    def test_an_unrelated_scribble_is_not_reported(self):
        entry = self.entry("vlc", [click(1, "Play", tool="press_key", key="p")])
        flow = {"actions": [click(1, "New"), click(2, "Close")]}
        self.assertEqual(matches({"id": "x", "actions": [1, 2]}, flow, [entry]), [])

    def test_closest_first_and_nothing_below_the_line(self):
        flow = {"actions": [click(1, "New"), click(2, "Close")]}
        near = self.entry("near", flow["actions"])
        partly = self.entry("partly", [click(1, "New")])
        other_app = self.entry("vlc", [click(1, "VLC", title="VLC media player")])
        found = matches({"id": "x", "actions": [1, 2]}, flow, [partly, other_app, near])
        self.assertEqual([item.name for item in found], ["case1/near", "case1/partly"])

    def test_the_section_lists_every_near_match(self):
        text = section({"x": [Match("case1/near", 0.8, ["same controls: New"])]})
        self.assertIn("ALREADY IN THE LIBRARY", text)
        self.assertIn("- proposed x:", text)
        self.assertIn("case1/near (match 0.80): same controls: New", text)

    def test_a_chain_is_matched_on_its_ordered_steps(self):
        path = self.root / "chain.json"
        path.write_text(json.dumps({"steps": [{"scribble": "a"}, {"scribble": "b"}]}),
                        encoding="utf-8")
        found = chain_match([{"scribble": "a"}, {"scribble": "b"}], [path])
        self.assertEqual([item.score for item in found], [1.0])
        self.assertIn("step order 1.00: a -> b vs a -> b", found[0].reasons)

    def test_descriptions_differ(self):
        self.assertTrue(descriptions_differ("Opens Explorer", "Opens a folder"))
        self.assertFalse(descriptions_differ(" Opens Explorer ", "opens explorer"))


if __name__ == "__main__":
    unittest.main()
