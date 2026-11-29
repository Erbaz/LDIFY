"""Discovery: a full UIA snapshot captured after each click.

The snapshot is the state memory for the *next* click. A mouse-down never
walks UIA; it resolves the pointer against the snapshot captured after the
previous click. That snapshot shows the screen state the user was aiming at,
before this click changes it. After the click is recorded, a new snapshot is
captured and replaces the old one.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pythoncom
import uiautomation as auto

from gui_agent.windows.tools.uia_tools.get_interactable_elements import (
    INTERACTABLE_TYPES,
    _build_selector,
)

from .fingerprint import INTERACTIVE_TYPES, Fingerprint, is_meaningful_name

#: An ancestor covering this fraction of its top-level window is the window
#: itself, not the thing the human meant to click.
WINDOW_COVER_FRACTION = 0.80

#: Deep enough to include the Chrome profile button (depth 11) under its card;
#: kept in sync with ``find_elements(maxDepth=12)`` in the replay locator.
DEFAULT_MAX_DEPTH = 12

#: Named controls recorded per window change.
MAX_VISIBLE = 40
MAX_NAME_LEN = 120


@dataclass(frozen=True)
class DiscoveredElement:
    selector: str
    rect: Tuple[int, int, int, int]
    fingerprint: Fingerprint
    control_type: str
    depth: int
    window_title: str = ""
    window_pid: int = 0


@dataclass
class SnapshotStats:
    count: int = 0
    elapsed_ms: float = 0.0
    skipped_window_like: int = 0
    skipped_unnameable: int = 0
    skipped_errors: int = 0


def _safe_str(element, attr: str) -> str:
    try:
        return getattr(element, attr, "") or ""
    except Exception:
        return ""


def _safe_int(element, attr: str) -> int:
    try:
        return int(getattr(element, attr, 0) or 0)
    except Exception:
        return 0


def _safe_bool(element, attr: str) -> bool:
    try:
        return bool(getattr(element, attr, False))
    except Exception:
        return False


def _is_interactable(element) -> bool:
    """gui_agent's predicate, minus the negative-coordinate rejection."""
    try:
        if getattr(element, "IsOffscreen", True):
            return False
        if not getattr(element, "IsEnabled", False):
            return False
        rect = getattr(element, "BoundingRectangle", None)
        if rect is None or rect.width() <= 0 or rect.height() <= 0:
            return False
    except Exception:
        return False
    if _safe_str(element, "ControlTypeName") in INTERACTABLE_TYPES:
        return True
    return bool(_safe_str(element, "Name") or _safe_str(element, "AutomationId"))


def _make_fingerprint(element, rect: Tuple[int, int, int, int]) -> Fingerprint:
    return Fingerprint(
        control_type=_safe_str(element, "ControlTypeName"),
        name=_safe_str(element, "Name"),
        automation_id=_safe_str(element, "AutomationId"),
        class_name=_safe_str(element, "ClassName"),
        rect=rect,
        pid=_safe_int(element, "ProcessId"),
        is_password=_safe_bool(element, "IsPassword"),
    )


def _walk(
    parent,
    out: List[DiscoveredElement],
    stats: SnapshotStats,
    depth: int,
    max_depth: int,
    window_title: str = "",
    window_pid: int = 0,
    window_area: int = 0,
) -> None:
    if depth > max_depth:
        return
    try:
        children = parent.GetChildren()
    except Exception:
        return

    for child in children:
        try:
            rect = child.BoundingRectangle
        except Exception:
            continue
        if rect is None:
            continue
        r = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        area = max(0, r[2] - r[0]) * max(0, r[3] - r[1])

        title, pid, context_area = window_title, window_pid, window_area
        if depth == 1:
            title = _safe_str(child, "Name")
            pid = _safe_int(child, "ProcessId")
            context_area = area

        if _is_interactable(child):
            try:
                selector = _build_selector(child)
                if not selector:
                    stats.skipped_unnameable += 1
                elif context_area and area >= WINDOW_COVER_FRACTION * context_area:
                    stats.skipped_window_like += 1
                else:
                    out.append(DiscoveredElement(
                        selector=selector,
                        rect=r,
                        fingerprint=_make_fingerprint(child, r),
                        control_type=_safe_str(child, "ControlTypeName"),
                        depth=depth,
                        window_title=title,
                        window_pid=pid,
                    ))
            except Exception:  # noqa: BLE001 - UIA elements can vanish mid-walk
                stats.skipped_errors += 1

        _walk(child, out, stats, depth + 1, max_depth, title, pid, context_area)


def _rank(elements: List[DiscoveredElement]) -> List[DiscoveredElement]:
    """Interactive controls first; within a tier, smaller area and deeper win."""
    keyed = []
    for element in elements:
        left, top, right, bottom = element.rect
        area = (right - left) * (bottom - top)
        tier = 0 if element.control_type in INTERACTIVE_TYPES else 1
        keyed.append(((tier, area, -element.depth), element))
    keyed.sort(key=lambda pair: pair[0])
    return [element for _, element in keyed]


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
            _walk(desktop, elements, stats, depth=1, max_depth=self.max_depth)
        self.elements = elements
        self.stats = stats
        self.stats.count = len(elements)
        self.stats.elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        self.capture_count += 1
        self._log_snapshot(label)
        return len(elements)

    def _log_snapshot(self, label: str) -> None:
        """Append the entire captured tree to the state log."""
        if self.log_path is None:
            return
        try:
            with self.log_path.open("a", encoding="utf-8") as file:
                file.write("=" * 78 + "\n")
                file.write(
                    f"{datetime.now(timezone.utc).isoformat()}  "
                    f"capture={self.capture_count}  {label}\n"
                )
                file.write(
                    f"count={self.stats.count} elapsed_ms={self.stats.elapsed_ms} "
                    f"stats={self.stats}\n"
                )
                file.write(f"focused={focused_element()}\n")
                file.write("tree (one line per captured element):\n")
                for element in sorted(
                    self.elements,
                    key=lambda e: (e.window_title, e.depth, e.rect[1], e.rect[0]),
                ):
                    left, top, right, bottom = element.rect
                    file.write(
                        f"  {'  ' * max(0, element.depth - 1)}"
                        f"{element.control_type} "
                        f"name={element.fingerprint.name[:MAX_NAME_LEN]!r} "
                        f"id={element.fingerprint.automation_id!r} "
                        f"class={element.fingerprint.class_name!r} "
                        f"pid={element.fingerprint.pid} "
                        f"rect=({left},{top},{right},{bottom}) "
                        f"depth={element.depth} "
                        f"window={element.window_title!r} "
                        f"selector={element.selector!r}\n"
                    )
                file.write("\n")
                file.flush()
        except OSError:
            pass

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
        return _rank(matches)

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


def focused_element() -> Optional[Dict[str, Any]]:
    """Identity of the element that has keyboard focus, or None."""
    try:
        control = auto.GetFocusedControl()
    except Exception:
        return None
    if control is None:
        return None
    return {
        "control_type": _safe_str(control, "ControlTypeName"),
        "name": _safe_str(control, "Name")[:MAX_NAME_LEN],
        "automation_id": _safe_str(control, "AutomationId"),
        "class_name": _safe_str(control, "ClassName"),
        "pid": _safe_int(control, "ProcessId"),
        "is_password": _safe_bool(control, "IsPassword"),
    }


__all__ = [
    "DEFAULT_MAX_DEPTH", "DiscoveredElement", "DiscoveryIndex",
    "SnapshotStats", "focused_element",
]
