"""Discovery: the UIA snapshot that acts as state memory between clicks.

A mouse-down never walks UIA; it resolves the pointer against the snapshot
captured after the previous click. That snapshot shows the screen state the user
was aiming at, before this click changes it. After the click is recorded, a new
snapshot is captured and replaces the old one.

The pieces a snapshot is made of live beside this file: ``snapshot`` builds the
flat tree, ``uia_read`` reads control attributes, ``state`` renders the compact
JSON summaries, ``statelog`` writes the full tree to disk.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List, Optional

import pythoncom
import uiautomation as auto

from .fingerprint import MAX_NAME_LEN, is_meaningful_name
from .snapshot import (
    DEFAULT_MAX_DEPTH, DiscoveredElement, SnapshotStats, rank, walk,
)
from .state import focused_element
from .statelog import write_snapshot

#: Named controls recorded per window change.
MAX_VISIBLE = 40


class DiscoveryIndex:
    """State memory: the full UIA tree captured after the previous click."""

    def __init__(
        self, max_depth: int = DEFAULT_MAX_DEPTH, log_path: Optional[Path] = None,
    ) -> None:
        self.max_depth = max_depth
        self.log_path = log_path
        self.elements: List[DiscoveredElement] = []
        self.stats = SnapshotStats()
        self.capture_count = 0

    def capture(self, label: str = "") -> int:
        """Capture every top-level tree into state memory and log it."""
        pythoncom.CoInitialize()
        t0 = time.monotonic()
        elements: List[DiscoveredElement] = []
        stats = SnapshotStats()
        desktop = auto.GetRootControl()
        if desktop is not None:
            walk(desktop, elements, stats, depth=1, max_depth=self.max_depth)
        self.elements = elements
        self.stats = stats
        self.stats.count = len(elements)
        self.stats.elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        self.capture_count += 1
        self._log_snapshot(label)
        return len(elements)

    def _log_snapshot(self, label: str) -> None:
        if self.log_path is None:
            return
        write_snapshot(
            self.log_path, capture_count=self.capture_count, label=label,
            stats=self.stats, elements=self.elements, focused=focused_element(),
        )

    def candidates_at(
        self, x: int, y: int, pid: Optional[int] = None,
    ) -> List[DiscoveredElement]:
        """Elements under (x, y) in the last captured snapshot, best first."""
        matches = [
            element for element in self.elements
            if (pid is None or element.fingerprint.pid == pid)
            and element.rect[0] <= x <= element.rect[2]
            and element.rect[1] <= y <= element.rect[3]
        ]
        return rank(matches)

    def find_at(
        self, x: int, y: int, pid: Optional[int] = None,
    ) -> Optional[DiscoveredElement]:
        candidates = self.candidates_at(x, y, pid)
        return candidates[0] if candidates else None

    def visible(self, title: str, limit: int = MAX_VISIBLE) -> List[Dict[str, str]]:
        """Named controls of one top-level window in the last snapshot."""
        named = sorted(
            (element for element in self.elements
             if element.window_title == title
             and is_meaningful_name(element.fingerprint.name)),
            key=lambda element: (element.rect[1], element.rect[0]),
        )
        out: List[Dict[str, str]] = []
        seen = set()
        for element in named:
            key = (element.control_type, element.fingerprint.name)
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "control_type": element.control_type,
                "name": element.fingerprint.name.strip()[:MAX_NAME_LEN],
                "selector": element.selector,
            })
            if len(out) >= limit:
                break
        return out


__all__ = ["DiscoveryIndex", "MAX_VISIBLE"]
