"""Which recorded attributes actually single an element out.

At the moment of a click the recorder holds the whole captured tree, so it can
say whether an attribute matches one element or five. This module turns that
into facts attached to the action; it never ranks attributes. The LLM reads the
facts and chooses the property it wants to identify the element by, code builds
the selector from the recorded values, and replay checks the control it reached
carries those values before it clicks.

Three things go wrong without this: ``AutomationId`` is shared by every card,
row and caption button in an app, the replay locator returns the *first* match
from the desktop root, and a click that lands on the wrong element still
reports success. Chrome's profile chooser is the clearest case - five buttons,
all ``id:profileCardButton``, distinguished only by their Name.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .fingerprint import Fingerprint, candidate_selectors

#: property name -> (selector prefix, UIA attribute of a resolved control).
#:
#: ``control_type`` is deliberately absent: ``locator.find_elements`` pops
#: ``control_type``/``type`` from the criteria and never filters on it, so a
#: selector built on it silently matches everything of every other kind.
ATTRIBUTES = {
    "name": ("name", "Name"),
    "class_name": ("class", "ClassName"),
    "automation_id": ("id", "AutomationId"),
}

#: Everything the LLM may choose from. ``index`` selects the n-th element that
#: the attribute part of the selector matches, so it needs an attribute with it.
PROPERTIES = tuple(ATTRIBUTES) + ("index",)

#: The order attributes are considered in when enumerating selector shapes.
_PROPERTY_ORDER = ("name", "class_name", "automation_id")

#: Rival elements stored with the action and offered to the LLM as the fix.
MAX_RIVALS = 12

#: Names longer than this are unreadable in a selector and are dropped as a
#: property. Both sides of a comparison are capped the same way.
MAX_SELECTOR_VALUE = 120


def _value(item: Any, prop: str) -> str:
    """One identity attribute of a captured element or a recorded element dict."""
    fingerprint = getattr(item, "fingerprint", None)
    if fingerprint is not None:
        return str(getattr(fingerprint, prop, "") or "")
    if isinstance(item, dict):
        return str(item.get(prop, "") or "")
    return ""


def _path(item: Any) -> str:
    """The capture path, when the element came from a current snapshot."""
    path = getattr(item, "path", None)
    if path is None and isinstance(item, dict):
        path = item.get("path")
    return str(path or "")


def _group(path: str) -> str:
    """The path of the parent whose children ``path`` is one of."""
    return path.rsplit("/", 1)[0]


def _same(left: str, right: str) -> bool:
    return left.strip()[:MAX_SELECTOR_VALUE] == right.strip()[:MAX_SELECTOR_VALUE]


def _usable(value: str) -> bool:
    """Can this value be put in a selector and match the way ``parse_selector`` reads it?"""
    return (
        bool(value)
        and value == value.strip()
        and "," not in value
        and len(value) <= MAX_SELECTOR_VALUE
    )


def identity_of(target: Any, elements: Sequence[Any]) -> Dict[str, Any]:
    """How the captured tree sees ``target``: shared attributes, siblings, rivals.

    ``elements`` is the whole snapshot, so the counts are the ones replay would
    face if the screen looked the same. Empty when nothing can be said.
    """
    values = {prop: _value(target, prop) for prop in ATTRIBUTES}
    counts: Dict[str, int] = {}
    for prop, value in values.items():
        if _usable(value):
            counts[prop] = sum(1 for e in elements if _same(_value(e, prop), value))

    target_path = _path(target)
    siblings: List[Any] = []
    position = -1
    if target_path:
        parent = _group(target_path)
        for element in elements:
            path = _path(element)
            if path and _group(path) == parent:
                if element is target:
                    position = len(siblings)
                siblings.append(element)

    shared = {prop: n for prop, n in counts.items() if n > 1}
    rivals: List[Dict[str, Any]] = []
    truncated = False
    if shared:
        parent = _group(target_path) if target_path else ""
        for element in elements:
            if element is target:
                continue
            if not any(_same(_value(element, prop), values[prop]) for prop in shared):
                continue
            if len(rivals) >= MAX_RIVALS:
                truncated = True
                break
            rivals.append({
                "control_type": _value(element, "control_type"),
                "name": _value(element, "name").strip()[:MAX_SELECTOR_VALUE],
                "automation_id": _value(element, "automation_id"),
                "class_name": _value(element, "class_name"),
                "same_parent": bool(parent) and _group(_path(element)) == parent,
            })

    identity: Dict[str, Any] = {}
    if counts:
        identity["matches"] = counts
        identity["unique"] = [prop for prop, n in counts.items() if n == 1]
        identity["shared"] = {prop: n for prop, n in counts.items() if n > 1}
    if siblings:
        identity["siblings"] = len(siblings)
        identity["position"] = position
    if rivals:
        identity["rivals"] = rivals
        if truncated:
            identity["truncated"] = True
    return identity


def is_ambiguous(identity: Optional[Dict[str, Any]]) -> bool:
    """Whether more than one recorded element answers to the element's attributes."""
    return bool(identity) and len(identity.get("shared") or {}) > 0


def recorded_values(element: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """The recorded element's attribute values, only where a selector can carry them."""
    return {
        prop: _value(element, prop).strip()
        for prop in ATTRIBUTES
        if _usable(_value(element, prop))
    }


def rivals_of(identity: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return list((identity or {}).get("rivals") or [])


def matching_count(
    values: Dict[str, str], rivals: Sequence[Dict[str, Any]], props: Sequence[str]
) -> int:
    """Recorded elements that answer to ``props`` as well as the target does."""
    tested = [prop for prop in props if prop != "index" and prop in values]
    if not tested:
        return len(rivals) + 1
    hits = 1
    for rival in rivals:
        if not all(_same(str(rival.get(prop, "")), values[prop]) for prop in tested):
            continue
        #: ``index:N`` is the position among the parent's children, so it removes
        #: the siblings that share the attribute and nothing outside their group.
        if "index" in props and rival.get("same_parent"):
            continue
        hits += 1
    return hits


def selector_for(
    values: Dict[str, str], props: Sequence[str], position: int = -1
) -> str:
    """The selector string for a property set, in the replay locator's grammar."""
    parts = [f"{ATTRIBUTES[prop][0]}:{values[prop]}" for prop in props
             if prop != "index" and values.get(prop)]
    if "index" in props:
        if position < 0:
            return ""
        parts.append(f"index:{position}")
    return ",".join(parts)


def is_valid_choice(
    props: Sequence[str], values: Dict[str, str], identity: Optional[Dict[str, Any]]
) -> Tuple[bool, str]:
    """Whether the LLM's property set is available and whether it discriminates."""
    if not props:
        return False, "by must list at least one property"
    unknown = [prop for prop in props if prop not in PROPERTIES]
    if unknown:
        return False, f"unknown properties {unknown}; use any of {sorted(PROPERTIES)}"
    for prop in props:
        if prop != "index" and not values.get(prop):
            return False, f"the recorded element has no {prop} to select by"
    if props == ["index"]:
        return False, "index alone matches the n-th element of the whole desktop; add a property"
    rivals = rivals_of(identity)
    hits = matching_count(values, rivals, props)
    if hits > 1:
        others = ", ".join(
            (rival.get("name") or rival.get("automation_id") or "unnamed").strip()
            for rival in rivals[:4]
        )
        return False, (
            f"{'+'.join(props)} still matches {hits} recorded elements "
            f"(also: {others}); pick properties that leave only the target"
        )
    return True, ""


def candidates_from_record(
    element: Optional[Dict[str, Any]], identity: Optional[Dict[str, Any]] = None
) -> List[str]:
    """Selectors for one recorded element, most likely to reach it first.

    The order is a consequence of the recorded facts, not a preference between
    attributes. With an ``identity`` block, a property set that no other recorded
    element answers to wins, and among those the shortest set, because every
    extra criterion is one more thing that has to survive until replay. Without
    it, longer sets go first: they cannot match more than the shorter ones.
    """
    values = recorded_values(element)
    if not values:
        return []
    rivals = rivals_of(identity)
    known = [prop for prop in _PROPERTY_ORDER if prop in values]

    scored: List[Tuple[int, int, int, str]] = []
    rank = 0
    for size in range(1, len(known) + 1):
        for props in combinations(known, size):
            selector = selector_for(values, props)
            if not selector:
                continue
            if identity:
                selective = 0 if matching_count(values, rivals, props) == 1 else 1
            else:
                selective = 0
            scored.append((selective, len(props), rank, selector))
            rank += 1
    scored.sort()
    ordered = [selector for _, _, _, selector in scored]
    ordered.extend(candidate_selectors(_fingerprint(values, element)))
    return list(dict.fromkeys(ordered))


def _fingerprint(values: Dict[str, str], element: Optional[Dict[str, Any]]) -> Fingerprint:
    element = element or {}
    rect = element.get("rect") or {}
    return Fingerprint(
        control_type=str(element.get("control_type", "")),
        name=values.get("name", ""),
        automation_id=values.get("automation_id", ""),
        class_name=values.get("class_name", ""),
        rect=(
            int(rect.get("left", 0)), int(rect.get("top", 0)),
            int(rect.get("right", 0)), int(rect.get("bottom", 0)),
        ),
        pid=int(element.get("pid", 0) or 0),
        is_password=bool(element.get("is_password")),
    )


def matches(
    element: Optional[Dict[str, Any]], attributes: Dict[str, Any]
) -> Tuple[bool, str]:
    """Does the control a selector just resolved to carry the recorded identity?

    Only attributes the recording saw are compared, and an empty recorded value
    is no evidence. This is what stops an ambiguous ``id:`` that matched a
    sibling from being reported as a successful click.
    """
    expected = {
        uia: _value(element, prop)
        for prop, (_, uia) in ATTRIBUTES.items()
    }
    for uia, value in expected.items():
        value = value.strip()
        if not value:
            continue
        live = str(attributes.get(uia, "") or "").strip()
        if not _same(live, value):
            return False, f"{uia}={live[:60]!r}, the recording saw {value[:60]!r}"
    return True, ""


__all__ = [
    "ATTRIBUTES", "MAX_RIVALS", "PROPERTIES",
    "candidates_from_record", "identity_of", "is_ambiguous",
    "is_valid_choice", "matches", "matching_count", "recorded_values",
    "selector_for",
]
