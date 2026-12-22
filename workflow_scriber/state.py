"""The screen as plain JSON-safe data: what has focus, and what a snapshot holds.

Both functions are what gets stored on a record, so they decide what the
extraction stage can know about the state before and after a click.
``measure`` and ``state_diff`` serve the other direction: a run asks what the screen holds now
and how it differs from the end state a recorded step claims to produce.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

import uiautomation as auto

from .fingerprint import MAX_NAME_LEN
from .uia_read import safe_bool, safe_int, safe_str

if TYPE_CHECKING:
    from .discovery import DiscoveryIndex


def focused_element() -> Optional[Dict[str, Any]]:
    """Identity of the element that has keyboard focus, or None."""
    try:
        control = auto.GetFocusedControl()
    except Exception:  # noqa: BLE001 - focus can be unreadable mid-transition
        return None
    if control is None:
        return None
    return {
        "control_type": safe_str(control, "ControlTypeName"),
        "name": safe_str(control, "Name")[:MAX_NAME_LEN],
        "automation_id": safe_str(control, "AutomationId"),
        "class_name": safe_str(control, "ClassName"),
        "pid": safe_int(control, "ProcessId"),
        "is_password": safe_bool(control, "IsPassword"),
    }


def state_summary(
    index: "DiscoveryIndex", max_windows: int = 30, max_elements: int = 40,
) -> Dict[str, Any]:
    """Compact, JSON-safe summary of a captured snapshot for state fields."""
    windows: List[Dict[str, Any]] = []
    seen = set()
    for element in index.elements:
        if element.depth != 1:
            continue
        key = (element.window_title, element.fingerprint.pid)
        if key in seen:
            continue
        seen.add(key)
        windows.append({
            "control_type": element.control_type,
            "name": element.window_title,
            "class_name": element.fingerprint.class_name,
            "pid": element.fingerprint.pid,
            "rect": list(element.rect),
        })
        if len(windows) >= max_windows:
            break

    elements = []
    for element in index.elements:
        fingerprint = element.fingerprint
        if not (fingerprint.name or fingerprint.automation_id):
            continue
        elements.append({
            "selector": element.selector,
            "control_type": element.control_type,
            "name": fingerprint.name,
            "automation_id": fingerprint.automation_id,
            "class_name": fingerprint.class_name,
            "window_title": element.window_title,
            "rect": list(element.rect),
        })
        if len(elements) >= max_elements:
            break

    return {"windows": windows, "focus": focused_element(), "elements": elements}


def measure(label: str = "end state", max_depth: int = 5) -> Dict[str, Any]:
    """A live snapshot of the screen, in the shape a recorded end state carries."""
    from .discovery import DiscoveryIndex  # local: the cost is the walk, once per run

    index = DiscoveryIndex(max_depth=max_depth)
    index.capture(label)
    return state_summary(index)


def _text(item: Any, key: str) -> str:
    return str((item or {}).get(key, "")).strip()


def state_diff(expected: Dict[str, Any], observed: Dict[str, Any]) -> List[str]:
    """Where the screen is not what the recording said the step would leave.

    Names are compared rather than positions: a control that moved, was renamed, or sits in
    a window that never appeared is a fact worth showing, and whether it matters is the
    caller's to judge.
    """
    lines: List[str] = []
    titles = {_text(window, "name") for window in observed.get("windows") or []}
    for window in expected.get("windows") or []:
        name = _text(window, "name")
        if name and not any(name in title for title in titles):
            lines.append(f'the window "{name}" is not on screen')
    want, have = _text(expected.get("focus"), "name"), _text(observed.get("focus"), "name")
    if want and have != want:
        lines.append(f'focus is on "{have}", not on "{want}"' if have else
                     f'nothing has focus; the recording left "{want}" focused')
    present = {value for element in observed.get("elements") or []
               for value in (_text(element, "name"), _text(element, "automation_id"))
               if value}
    recorded = expected.get("elements") or []
    gone = []
    for element in recorded:
        name, ident = _text(element, "name"), _text(element, "automation_id")
        if (name or ident) and name not in present and ident not in present:
            gone.append(name or ident)
    if gone:
        listed = ", ".join(f'"{name}"' for name in gone[:4])
        listed += ", and more" if len(gone) > 4 else ""
        noun = "control" if len(recorded) == 1 else "controls"
        lines.append(f"{len(gone)} of {len(recorded)} recorded {noun} not on screen: {listed}")
    if not lines and not (expected.get("windows") or want or recorded):
        lines.append("the recorded end state names no window, focus or control, so it "
                     "cannot be checked")
    return lines


__all__ = ["focused_element", "measure", "state_diff", "state_summary"]
