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

#: Why a declared step has no supporting actions, in one sentence.
MAX_UNOBSERVED_LEN = 200

#: What a chain waits after a step before the next one runs, in seconds. The default is what
#: a hand-built chain spends everywhere; an authored one can raise or drop it per step.
DEFAULT_STEP_DELAY = 1.0

#: The longest wait extraction may claim. A longer recording gap is the user thinking, not the
#: screen settling, and replay has no reason to imitate it.
MAX_STEP_DELAY = 60.0

REQUIREMENTS = frozenset({"present", "focusable", "focused"})

ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: Any) -> bool:
    """A real number: seconds are allowed to be fractional, and never a boolean."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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
    "DEFAULT_STEP_DELAY", "ID_RE", "MAX_DESCRIPTION_LEN", "MAX_REQUIRES_LEN",
    "MAX_STATE_SUMMARY_LEN", "MAX_STEP_DELAY", "MAX_TYPED_LEN", "MAX_UNOBSERVED_LEN",
    "REQUIREMENTS", "SCHEMA_VERSION", "int_list", "is_int", "is_number", "is_text",
    "property_list",
]
