"""Pure matching for scribble chains: does one end state satisfy the next start?

An end state supplies what is on screen (elements, windows, and whatever holds focus);
a start state demands it, either under `elements` or as the focused control.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def _field(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _identity(element: Dict[str, Any]) -> Tuple[str, str, str] | None:
    control_type = str(element.get("control_type", ""))
    automation_id = str(element.get("automation_id", ""))
    name = str(element.get("name", ""))
    class_name = str(element.get("class_name", ""))
    window_title = str(element.get("window_title", ""))
    if automation_id and control_type:
        return ("id", control_type, automation_id)
    if name and control_type:
        return ("name", control_type, name)
    if class_name or window_title:
        return ("class", class_name, window_title)
    return None


def _available(end_state: Dict[str, Any]) -> set:
    items = list(end_state.get("elements") or [])
    focus = end_state.get("focus")
    if isinstance(focus, dict) and focus:
        items.append(focus)
    for window in end_state.get("windows") or []:
        items.append({
            "control_type": window.get("control_type", ""),
            "name": window.get("name", ""),
            "automation_id": "",
            "class_name": window.get("class_name", ""),
            "window_title": window.get("name", ""),
        })
    return {identity for item in items if (identity := _identity(item)) is not None}


def _describe(element: Dict[str, Any]) -> str:
    """The most readable thing the extraction recorded about an element."""
    for key in ("name", "automation_id", "class_name", "selector"):
        value = str(element.get(key) or "").strip()
        if value:
            return value
    return "?"


def _required(start_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the next scribble claims must already be on screen, in one list.

    ``start_state.focus`` counts as a requirement even when it is not repeated under
    ``elements``, which is how an extraction names "the address bar is focused".
    """
    items = [dict(item) for item in start_state.get("elements") or []
             if isinstance(item, dict)]
    focus = start_state.get("focus")
    if not (isinstance(focus, dict) and focus):
        return items
    identity = _identity(focus)
    for item in items:
        if identity is not None and _identity(item) == identity:
            item["requirement"] = "focused"
            return items
    return items + [dict(focus, requirement="focused")]


def chainable(next_scribble: Any, previous_end_state: Dict[str, Any]) -> Tuple[bool, str]:
    """Whether `next_scribble` can follow `previous_end_state`.

    Returns a (ok, reason) pair for display in the chain menu. No live checks.
    """
    start = _field(next_scribble, "start_state") or {}
    required = _required(start)
    summary = start.get("summary", "")

    if not previous_end_state:
        return False, "no recorded end state — re-extract to enable chaining"

    if not required:
        required = [dict(window, requirement="present")
                    for window in start.get("windows") or [] if isinstance(window, dict)]
    if not required:
        if not summary:
            return True, "starts from anywhere"
        return False, f"start state has nothing on screen to match: {summary}"

    available = _available(previous_end_state)
    focus = previous_end_state.get("focus") or {}
    focus_id = _identity(focus)
    missing = []

    for element in required:
        identity = _identity(element)
        requirement = element.get("requirement", "present")
        if identity is None:
            missing.append(f"unidentifiable element: {_describe(element)!r}")
            continue
        if requirement == "focused":
            if not focus_id or identity != focus_id:
                missing.append(f"not focused: {_describe(element)!r}")
        elif identity not in available:
            missing.append(f"missing {requirement}: {_describe(element)!r}")

    if missing:
        return False, "; ".join(missing)
    return True, f"matches {len(required)} start requirement(s)"


__all__ = ["chainable"]
