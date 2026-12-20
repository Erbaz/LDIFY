"""The response contract for one extraction: field names, bounds, value shapes.

The prompt shows this shape to the model and ``validate`` enforces it, so the
constants live in one place rather than in whichever stage happens to check
them. Nothing here decides what a scribble means - only whether an answer is
well formed enough to be turned into files.
"""

from __future__ import annotations

import re
from typing import Any, List, Optional

#: Stored in the bundle so a library can be read with the rules it was written under.
SCHEMA_VERSION = 7

MAX_DESCRIPTION_LEN = 600
MAX_REQUIRES_LEN = 200
MAX_STATE_SUMMARY_LEN = 200

#: A step's ``typed`` value: the text its keystrokes leave in one control.
MAX_TYPED_LEN = 400

REQUIREMENTS = frozenset({"present", "focusable", "focused"})

ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def int_list(value: Any) -> Optional[List[int]]:
    """A list of action ids, or None when the value is not one."""
    if isinstance(value, list) and value and all(is_int(v) for v in value):
        return value
    return None


def property_list(value: Any) -> Optional[List[str]]:
    """A list of property names, or None when the value is not one."""
    if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
        return value
    return None


__all__ = [
    "ID_RE", "MAX_DESCRIPTION_LEN", "MAX_REQUIRES_LEN", "MAX_STATE_SUMMARY_LEN",
    "MAX_TYPED_LEN", "REQUIREMENTS", "SCHEMA_VERSION", "int_list", "is_int", "is_text",
    "property_list",
]
