"""The screen as plain JSON-safe data: what has focus, and what a snapshot holds.

Both functions are what gets stored on a record, so they decide what the
extraction stage can know about the state before and after a click.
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


__all__ = ["focused_element", "state_summary"]
