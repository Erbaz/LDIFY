"""Reading attributes off a UIA control that may vanish mid-read.

``uiautomation`` surfaces a destroyed element as an exception rather than a
missing value, and an element can be destroyed between the parent's
``GetChildren()`` and the first property access. Every read in the scriber goes
through these three functions so a capture degrades to empty fields instead of
failing.
"""

from __future__ import annotations

from typing import Tuple

from gui_agent.windows.tools.uia_tools.get_interactable_elements import (
    INTERACTABLE_TYPES,
)

from .fingerprint import Fingerprint


def safe_str(element, attr: str) -> str:
    try:
        return getattr(element, attr, "") or ""
    except Exception:  # noqa: BLE001 - COM property reads raise freely
        return ""


def safe_int(element, attr: str) -> int:
    try:
        return int(getattr(element, attr, 0) or 0)
    except Exception:  # noqa: BLE001
        return 0


def safe_bool(element, attr: str) -> bool:
    try:
        return bool(getattr(element, attr, False))
    except Exception:  # noqa: BLE001
        return False


def is_interactable(element) -> bool:
    """gui_agent's predicate, minus the negative-coordinate rejection."""
    try:
        if getattr(element, "IsOffscreen", True):
            return False
        if not getattr(element, "IsEnabled", False):
            return False
        rect = getattr(element, "BoundingRectangle", None)
        if rect is None or rect.width() <= 0 or rect.height() <= 0:
            return False
    except Exception:  # noqa: BLE001
        return False
    if safe_str(element, "ControlTypeName") in INTERACTABLE_TYPES:
        return True
    return bool(safe_str(element, "Name") or safe_str(element, "AutomationId"))


def make_fingerprint(element, rect: Tuple[int, int, int, int]) -> Fingerprint:
    return Fingerprint(
        control_type=safe_str(element, "ControlTypeName"),
        name=safe_str(element, "Name"),
        automation_id=safe_str(element, "AutomationId"),
        class_name=safe_str(element, "ClassName"),
        rect=rect,
        pid=safe_int(element, "ProcessId"),
        is_password=safe_bool(element, "IsPassword"),
    )


__all__ = [
    "is_interactable", "make_fingerprint", "safe_bool", "safe_int", "safe_str",
]
