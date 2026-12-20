"""Record one flow: name it, say what you plan to do, watch it, then extract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from ..desktop import console_window, minimize_all, restore
from ..flows import flow_path
from .ui import Console


def _declare(console: Console) -> List[str]:
    """The steps the user intends to perform, or nothing when they would rather not say.

    Asking before the hooks start costs the recording nothing: the plan is text, and the
    extractor gets the one thing a capture cannot show - where the user thought one unit
    ended and the next began.
    """
    console.say(
        "\nWhat are you going to do? One step per line, blank line when done.\n"
        "Extraction maps these to what you actually recorded, so a step you forget\n"
        "to perform comes back as unobserved instead of silently missing.\n"
        "Enter nothing to skip and let it infer scribbles from the recording alone."
    )
    steps: List[str] = []
    while True:
        line = console.ask(f"  {len(steps) + 1}. ")
        if not line:
            return steps
        steps.append(line)


def run(console: Console) -> Optional[Path]:
    """The recording to review, or None when there is nothing to extract."""
    from ..watcher import watch

    name = console.ask("Flow name (Enter for workflow_<timestamp>): ")
    if name and not Path(name).suffix:
        name += ".json"
    path = flow_path(name or None)
    steps = _declare(console)

    terminal = console_window()
    minimize_all()
    try:
        watch(path, declared=steps)
    finally:
        restore(terminal)

    actions = json.loads(path.read_text(encoding="utf-8")).get("actions") or []
    if not actions:
        console.say(f"No actions recorded in {path.name}.")
        return None
    console.say(f"\nRecorded {len(actions)} actions to {path}")
    if not console.confirm(f"Extract scribbles from {path.name}?"):
        return None
    return path


__all__ = ["run"]