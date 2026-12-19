"""Pure matching for scribble chains: does one end state satisfy the next start?"""

from __future__ import annotations

from typing import Any, Dict, Tuple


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
    for window in end_state.get("windows") or []:
        items.append({
            "control_type": window.get("control_type", ""),
            "name": window.get("name", ""),
            "automation_id": "",
            "class_name": window.get("class_name", ""),
            "window_title": window.get("name", ""),
        })
    return {identity for item in items if (identity := _identity(item)) is not None}


def chainable(next_scribble: Any, previous_end_state: Dict[str, Any]) -> Tuple[bool, str]:
    """Whether `next_scribble` can follow `previous_end_state`.

    Returns a (ok, reason) pair for display in the chain menu. No live checks.
    """
    start = _field(next_scribble, "start_state") or {}
    elements = start.get("elements") or []
    summary = start.get("summary", "")

    if not previous_end_state:
        return False, "no recorded end state — re-extract to enable chaining"

    if not elements:
        if not summary:
            return True, "starts from anywhere"
        return False, f"start state has no elements to match: {summary}"

    available = _available(previous_end_state)
    focus = previous_end_state.get("focus") or {}
    focus_id = _identity(focus)
    missing = []

    for element in elements:
        identity = _identity(element)
        requirement = element.get("requirement", "present")
        if identity is None:
            missing.append(f"unidentifiable element: {element.get('name', '')!r}")
            continue
        if requirement == "focused":
            if not focus_id or identity != focus_id:
                missing.append(f"not focused: {element.get('name', '')!r}")
        elif identity not in available:
            missing.append(f"missing {requirement}: {element.get('name', '')!r}")

    if missing:
        return False, "; ".join(missing)
    return True, f"matches {len(elements)} start element(s)"


__all__ = ["chainable"]
