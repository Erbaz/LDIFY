"""Where recordings live: resolving a name and finding the newest recording."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from . import RECORDED_FLOWS_DIR


def flow_path(name: Optional[str]) -> Path:
    """A bare name resolves inside ``recorded_flows/``; empty means a new stamp."""
    if not name:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return RECORDED_FLOWS_DIR / f"workflow_{stamp}.json"
    path = Path(name)
    if path.is_absolute() or path.parent != Path("."):
        return path
    return RECORDED_FLOWS_DIR / path


def latest_flow() -> Optional[Path]:
    """Newest recording; replay's pruned ``*.replayed.json`` copies are not recordings."""
    recordings = [
        path for path in RECORDED_FLOWS_DIR.glob("*.json")
        if not path.name.endswith(".replayed.json")
    ]
    return max(recordings, key=lambda path: path.stat().st_mtime, default=None)


__all__ = ["flow_path", "latest_flow"]