"""A small recorded flow covering every normalization case."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any, Dict, List

from workflow_scriber.shell.ui import Console

EXPLORER = {"hwnd": 1, "title": "Documents - File Explorer", "class": "CabinetWClass",
            "pid": 100, "process": "explorer.exe"}
EDIT_FOCUS = {"control_type": "EditControl", "name": "Name", "automation_id": "",
              "class_name": "Edit", "pid": 100, "is_password": False}


def _element(name: str, control_type: str = "ButtonControl", pid: int = 100) -> Dict[str, Any]:
    return {"control_type": control_type, "name": name, "automation_id": "",
            "class_name": "", "rect": [0, 0, 10, 10], "pid": pid, "is_password": False}


def _click(n: int, name: str, pid: int = 100, **extra) -> Dict[str, Any]:
    action = {
        "n": n, "ts": f"2026-11-15T10:00:{n:02d}+00:00", "tool": "click_element",
        "args": {"double_click": False, "selector": f"name:{name}",
                 "selectors": [f"name:{name}"]},
        "point": {"x": 5, "y": 5}, "element": _element(name, pid=pid), "window": EXPLORER,
    }
    action.update(extra)
    return action


def _key(n: int, key: str, focus=EDIT_FOCUS, **extra) -> Dict[str, Any]:
    action = {"n": n, "ts": f"2026-11-15T10:00:{n:02d}+00:00", "tool": "press_key",
              "args": {"key": key}, "focus": focus}
    action.update(extra)
    return action


def flow() -> Dict[str, Any]:
    """1 open, 2 conflict with foreground alt, 3 no selector, 4-7 "Test",
    8 ENTER, 9 Close, 10 a tool replay has no implementation for."""
    actions: List[Dict[str, Any]] = [
        _click(1, "File Explorer", visible=[
            {"control_type": "ButtonControl", "name": "New", "selector": "name:New"},
        ]),
        _click(2, "Separator", pid=200, foreground={
            "element": _element("New"), "selectors": ["name:New", "class:Button"],
        }),
        {"n": 3, "ts": "2026-11-15T10:00:03+00:00", "tool": "click_element",
         "args": {"double_click": False}, "note": "no interactable element under cursor",
         "point": {"x": 1, "y": 1}, "window": EXPLORER},
        _key(4, "+t"),
        _key(5, "e"),
        _key(6, "s"),
        _key(7, "t"),
        _key(8, "{ENTER}"),
        _click(9, "Close"),
        {"n": 10, "ts": "2026-11-15T10:00:10+00:00", "tool": "type_text",
         "args": {"text": "s3cret"},
         "focus": dict(EDIT_FOCUS, name="Password", is_password=True)},
    ]
    return {"session": {"id": "s_test", "started": "2026-11-15T10:00:00+00:00",
                        "scriber": "0.6.0"},
            "actions": actions}


def _state(summary: str = "", elements=None, focus=None) -> Dict[str, Any]:
    return {"summary": summary, "windows": [], "focus": focus or None,
            "elements": elements or []}


VALID_RESPONSE: Dict[str, Any] = {
    "recording": {"title": "Create a folder", "summary": "Created a folder named Test."},
    "annotations": [
        {"action": n, "observed": f"action {n}", "purpose": ""}
        for n in range(1, 11)
    ],
    "scribbles": [
        {
            "id": "explorer_create_folder",
            "title": "Create a folder in File Explorer",
            "description": "Opens File Explorer and creates a named folder.",
            "requires": "",
            "start_state": _state(),
            "end_state": _state("File Explorer open with a named folder created."),
            "actions": [1, 2, 4, 5, 6, 7, 8],
            "steps": [
                {"intent": "Open File Explorer", "actions": [1]},
                {"intent": "Create a new folder", "actions": [2]},
                {"intent": "Name it", "actions": [4, 5, 6, 7], "typed": "Test"},
                {"intent": "Accept the name", "actions": [8]},
            ],
        },
        {
            "id": "open_file_explorer",
            "title": "Open File Explorer",
            "description": "Opens File Explorer from the taskbar.",
            "requires": "",
            "start_state": _state(),
            "end_state": _state("File Explorer open."),
            "actions": [1],
            "steps": [{"intent": "Open File Explorer", "actions": [1]}],
        },
    ],
}


def valid_response() -> Dict[str, Any]:
    return copy.deepcopy(VALID_RESPONSE)


#: What the user said they intended, before pressing record.
DECLARED = ["Open File Explorer", "Create a folder named Test"]


def planned_flow() -> Dict[str, Any]:
    """The same recording, declared as a two-step chain."""
    data = flow()
    data["session"]["declared"] = [
        {"n": n, "intent": intent} for n, intent in enumerate(DECLARED, start=1)
    ]
    return data


def planned_response() -> Dict[str, Any]:
    """The answer that maps those steps: step 2 reuses a subset of its scribble."""
    data = valid_response()
    data["chain"] = [
        {"step": 1, "scribble": "open_file_explorer", "actions": [1], "wait_s": 3},
        {"step": 2, "scribble": "explorer_create_folder", "actions": [2, 4, 5, 6, 7, 8]},
    ]
    return data


# --- an extracted library, as extract.write leaves it -------------------------

def library_bundle() -> Dict[str, Any]:
    return {
        "schema_version": 5,
        "recording_id": "case1",
        "source_flow": "case1.json",
        "recording": {"title": "Delete a file", "summary": "Opened Explorer, deleted a file."},
        "annotations": [],
        "scribbles": [
            {
                "id": "explorer_open", "title": "Open File Explorer",
                "description": "From any state, opens File Explorer from the taskbar.",
                "requires": "",
                "start_state": _state(),
                "end_state": _state("File Explorer open."),
                "actions": [1], "steps": [{"intent": "Open", "actions": [1]}],
                "workflow": "workflows/explorer_open.json",
            },
            {
                "id": "explorer_delete", "title": "Delete the selected file",
                "description": "With a file focused in File Explorer, deletes it.",
                "requires": "File Explorer open and focused, with one file selected.",
                "start_state": _state("One file focused in File Explorer.", focus={
                    "control_type": "ListItemControl", "name": "Test.txt",
                    "automation_id": "",
                }),
                "end_state": _state("File Explorer open with the file removed."),
                "actions": [2], "steps": [{"intent": "Delete", "actions": [2]}],
                "workflow": "workflows/explorer_delete.json",
            },
        ],
    }


def library_workflows() -> Dict[str, Dict[str, Any]]:
    return {
        "explorer_open": {
            "session": {"id": "case1/explorer_open"},
            "workflow": {
                "id": "explorer_open",
                "title": "Open File Explorer",
                "description": "From any state, opens File Explorer from the taskbar.",
                "prerequisite": "",
                "start_state": _state(),
                "end_state": _state("File Explorer open."),
            },
            "actions": [_click(1, "File Explorer")],
        },
        "explorer_delete": {
            "session": {"id": "case1/explorer_delete"},
            "workflow": {
                "id": "explorer_delete",
                "title": "Delete the selected file",
                "description": "With a file focused in File Explorer, deletes it.",
                "prerequisite": "File Explorer open and focused, with one file selected.",
                "start_state": _state("One file focused in File Explorer.", focus={
                    "control_type": "ListItemControl", "name": "Test.txt",
                    "automation_id": "",
                }),
                "end_state": _state("File Explorer open with the file removed."),
            },
            "actions": [_key(2, "{DELETE}")],
        },
    }


def write_library(root: Path, rec_id: str = "case1") -> Path:
    """A recording folder with a bundle and both workflow files on disk."""
    rec_dir = root / rec_id
    (rec_dir / "workflows").mkdir(parents=True)
    (rec_dir / "scribbles.json").write_text(
        json.dumps(library_bundle()), encoding="utf-8"
    )
    for sid, flow_data in library_workflows().items():
        (rec_dir / "workflows" / f"{sid}.json").write_text(
            json.dumps(flow_data), encoding="utf-8"
        )
    return rec_dir


# --- test doubles for the two things a cycle must not really touch ------------

class FakeCompleter:
    """Replies in order and records the prompts it was given."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, system, user):
        self.calls.append((system, user))
        return self.replies.pop(0) if self.replies else "{}"


class FakeAgent:
    """A ScribeAgent double: one remembered conversation, replies handed out in order."""

    model = "test-model"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.messages = []

    def chat(self, text):
        self.messages.append(text)
        return self.replies.pop(0) if self.replies else "{}"


def scripted_console(*answers):
    """A Console fed fixed answers, plus the stream it writes to."""
    remaining = list(answers)
    out = io.StringIO()

    def input_fn(_prompt):
        if not remaining:
            raise AssertionError("asked for more input than the test supplied")
        return remaining.pop(0)

    return Console(input_fn=input_fn, output=out), out
