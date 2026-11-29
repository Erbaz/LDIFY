"""Record one flow: name it, watch it, then ask whether to extract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from ..desktop import console_window, minimize_all, restore
from ..flows import flow_path
from .ui import Console


def run(console: Console) -> Optional[Path]:
    """The recording to review, or None when there is nothing to extract."""
    from ..watcher import watch

    name = console.ask("Flow name (Enter for workflow_<timestamp>): ")
    if name and not Path(name).suffix:
        name += ".json"
    path = flow_path(name or None)

    terminal = console_window()
    minimize_all()
    try:
        watch(path)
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