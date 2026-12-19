"""One captured UIA tree, flattened in tree order.

``walk`` is what a snapshot is made of. It keeps each element's position in
``path`` so a reader can tell five sibling cards that share an ``AutomationId``
from a card that stands alone, and it drops ancestors that only cover the window
rather than anything the user could mean to click.

``rank`` is the ordering used when several captured elements contain the pointer:
the control a human could interact with, then the smallest and deepest.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

from gui_agent.windows.tools.uia_tools.get_interactable_elements import (
    _build_selector,
)

from .fingerprint import INTERACTIVE_TYPES, Fingerprint
from .uia_read import is_interactable, make_fingerprint, safe_int, safe_str

#: An ancestor covering this fraction of its top-level window is the window
#: itself, not the thing the human meant to click.
WINDOW_COVER_FRACTION = 0.80

#: Deep enough to include the Chrome profile button (depth 11) under its card;
#: kept in sync with ``find_elements(maxDepth=12)`` in the replay locator.
DEFAULT_MAX_DEPTH = 12


@dataclass(frozen=True)
class DiscoveredElement:
    selector: str
    rect: Tuple[int, int, int, int]
    fingerprint: Fingerprint
    control_type: str
    depth: int
    window_title: str = ""
    window_pid: int = 0
    #: Position in the captured tree, e.g. ``/1/3/0``. Two elements are siblings
    #: when their paths share a parent, which is what makes a shared
    #: ``AutomationId`` a collision instead of an identifier.
    path: str = ""


@dataclass
class SnapshotStats:
    count: int = 0
    elapsed_ms: float = 0.0
    skipped_window_like: int = 0
    skipped_unnameable: int = 0
    skipped_errors: int = 0


def walk(
    parent,
    out: List[DiscoveredElement],
    stats: SnapshotStats,
    depth: int,
    max_depth: int,
    window_title: str = "",
    window_pid: int = 0,
    window_area: int = 0,
    path: str = "",
) -> None:
    """Append every interactable descendant of ``parent`` to ``out``."""
    if depth > max_depth:
        return
    try:
        children = parent.GetChildren()
    except Exception:  # noqa: BLE001 - a subtree can vanish mid-walk
        return

    for position, child in enumerate(children):
        child_path = f"{path}/{position}"
        try:
            rect = child.BoundingRectangle
        except Exception:  # noqa: BLE001
            continue
        if rect is None:
            continue
        r = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        area = max(0, r[2] - r[0]) * max(0, r[3] - r[1])

        title, pid, context_area = window_title, window_pid, window_area
        if depth == 1:
            title = safe_str(child, "Name")
            pid = safe_int(child, "ProcessId")
            context_area = area

        if is_interactable(child):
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
                        fingerprint=make_fingerprint(child, r),
                        control_type=safe_str(child, "ControlTypeName"),
                        depth=depth,
                        window_title=title,
                        window_pid=pid,
                        path=child_path,
                    ))
            except Exception:  # noqa: BLE001 - UIA elements can vanish mid-walk
                stats.skipped_errors += 1

        walk(child, out, stats, depth + 1, max_depth, title, pid, context_area,
             child_path)


def rank(elements: List[DiscoveredElement]) -> List[DiscoveredElement]:
    """Interactive controls first; within a tier, smaller area and deeper win."""
    keyed = []
    for element in elements:
        left, top, right, bottom = element.rect
        area = (right - left) * (bottom - top)
        tier = 0 if element.control_type in INTERACTIVE_TYPES else 1
        keyed.append(((tier, area, -element.depth), element))
    keyed.sort(key=lambda pair: pair[0])
    return [element for _, element in keyed]


__all__ = [
    "DEFAULT_MAX_DEPTH", "DiscoveredElement", "SnapshotStats", "WINDOW_COVER_FRACTION",
    "rank", "walk",
]
