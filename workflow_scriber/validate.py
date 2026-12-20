"""Every reason an extraction answer cannot be turned into files.

The library is only as trustworthy as this gate: a scribble is a set of recorded
action ids plus the properties that identify their elements, and both come from a
model. Anything the recording cannot support - an action that does not exist, a
property the element does not have, an ambiguous click left unchosen, a typed value
the keystrokes do not produce - is rejected here, so extraction writes nothing
rather than something unrunnable.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .identity import is_ambiguous, is_valid_choice, recorded_values
from .normalize import SELECTOR_TOOLS, typed_text, typing_spans
from .schema import (
    ID_RE, MAX_DESCRIPTION_LEN, MAX_REQUIRES_LEN, MAX_STATE_SUMMARY_LEN, MAX_TYPED_LEN,
    REQUIREMENTS, int_list, is_int, is_text, property_list,
)


def _indexes(normalized: Dict[str, Any]) -> Tuple[Dict[int, Dict], Dict[int, int]]:
    by_n = {a["n"]: a for a in normalized["actions"]}
    position = {a["n"]: i for i, a in enumerate(normalized["actions"])}
    return by_n, position


def _validate_annotations(response: Dict[str, Any], by_n: Dict[int, Dict]) -> List[str]:
    annotations = response.get("annotations")
    if not isinstance(annotations, list):
        return ["annotations must be a list"]
    errors: List[str] = []
    seen = set()
    for i, ann in enumerate(annotations):
        where = f"annotations[{i}]"
        if not isinstance(ann, dict):
            errors.append(f"{where} must be an object")
            continue
        n = ann.get("action")
        if not is_int(n) or n not in by_n:
            errors.append(f"{where}.action {n!r} is not a recorded action")
            continue
        if n in seen:
            errors.append(f"action {n} is annotated more than once")
        seen.add(n)
        if not is_text(ann.get("observed")):
            errors.append(f"{where}.observed must be a non-empty string")
        if not isinstance(ann.get("purpose", ""), str):
            errors.append(f"{where}.purpose must be a string")
    missing = sorted(set(by_n) - seen)
    if missing:
        errors.append(f"actions not annotated: {missing}")
    return errors


def _validate_state(value: Any, where: str) -> List[str]:
    errors: List[str] = []
    if not isinstance(value, dict):
        return [f"{where} must be an object"]
    summary = value.get("summary", "")
    if not isinstance(summary, str) or len(summary) > MAX_STATE_SUMMARY_LEN:
        errors.append(f"{where}.summary must be a string of at most {MAX_STATE_SUMMARY_LEN} chars")
    elements = value.get("elements", [])
    if not isinstance(elements, list):
        errors.append(f"{where}.elements must be a list")
    else:
        for j, element in enumerate(elements):
            label = f"{where}.elements[{j}]"
            if not isinstance(element, dict):
                errors.append(f"{label} must be an object")
                continue
            requirement = element.get("requirement")
            if requirement not in REQUIREMENTS:
                errors.append(f"{label}.requirement must be one of {sorted(REQUIREMENTS)}")
            for key in ("control_type", "name", "window_title"):
                if not isinstance(element.get(key, ""), str):
                    errors.append(f"{label}.{key} must be a string")
    return errors


def _identify_facts(action: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """The recorded attribute values and collision facts for one action."""
    identity = action.get("identity") or {}
    return recorded_values(identity.get("values") or action.get("target")), identity


def _validate_identify(
    where: str, entries: Any, actions: List[int], by_n: Dict[int, Dict]
) -> List[str]:
    """Whether every property choice is available and actually singles the element out."""
    if entries is None:
        return []
    if not isinstance(entries, list):
        return [f"{where}.identify must be a list of {{action, by}} objects"]

    errors: List[str] = []
    seen: set = set()
    for i, entry in enumerate(entries):
        label = f"{where}.identify[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{label} must be an object with action and by")
            continue
        n = entry.get("action")
        if not is_int(n) or n not in actions:
            errors.append(f"{label}.action {n!r} is not an action of this scribble")
            continue
        if n in seen:
            errors.append(f"{label} chooses properties for action {n} twice")
            continue
        seen.add(n)
        action = by_n[n]
        if action["tool"] not in SELECTOR_TOOLS:
            errors.append(f"{label} is a {action['tool']} action; it reaches no element")
            continue
        props = property_list(entry.get("by"))
        if props is None:
            errors.append(f"{label}.by must be a non-empty list of property names")
            continue
        values, identity = _identify_facts(action)
        ok, reason = is_valid_choice(props, values, identity)
        if not ok:
            errors.append(f"{label}: {reason}")

    ambiguous = [
        n for n in actions
        if by_n[n]["tool"] in SELECTOR_TOOLS and is_ambiguous(by_n[n].get("identity"))
    ]
    missing = [n for n in ambiguous if n not in seen]
    if missing:
        errors.append(
            f"{where}.identify must name the properties that distinguish action(s) "
            f"{missing}; their recorded selector matches several elements"
        )
    return errors


def _validate_steps(
    where: str, steps: Any, actions: List[int], by_n: Dict[int, Dict],
) -> List[str]:
    """The step split, and whether each run of keystrokes became one typed value.

    A step may carry ``typed``, and must when its actions are one typing run. What it
    declares has to be what the recorded keys leave in the field, so collapsing cannot
    invent a string the user never typed.
    """
    if not isinstance(steps, list) or not steps:
        return [f"{where}.steps must be a non-empty list"]

    errors: List[str] = []
    covered: List[int] = []
    for j, step in enumerate(steps):
        if not isinstance(step, dict) or not is_text(step.get("intent")):
            errors.append(f"{where}.steps[{j}] needs a non-empty intent")
            continue
        step_actions = int_list(step.get("actions"))
        if step_actions is None:
            errors.append(f"{where}.steps[{j}].actions must be a non-empty list")
            continue
        covered.extend(step_actions)
        if any(n not in by_n for n in step_actions):
            continue
        group = [by_n[n] for n in step_actions]
        typed = step.get("typed")
        if typed is None:
            for span in typing_spans(group):
                if len(span["actions"]) > 1:
                    errors.append(
                        f'{where}.steps[{j}] types {len(span["actions"])} keystrokes '
                        f'(actions {span["actions"]}) into one control; give that run its '
                        f'own step with "typed": {span["text"]!r}'
                    )
                    break
            continue
        expected = typed_text(group)
        if not isinstance(typed, str):
            errors.append(f"{where}.steps[{j}].typed must be a string")
        elif len(typed) > MAX_TYPED_LEN:
            errors.append(f"{where}.steps[{j}].typed must be at most {MAX_TYPED_LEN} chars")
        elif len(step_actions) < 2:
            errors.append(
                f"{where}.steps[{j}].typed replaces a run of keystrokes, not a single key"
            )
        elif expected is None:
            errors.append(
                f"{where}.steps[{j}].typed covers keys that are not one typing run: a key "
                "that moves focus or fires a command needs its own step"
            )
        elif expected != typed:
            errors.append(
                f'{where}.steps[{j}].typed is {typed!r}, but the recorded keys leave '
                f'{expected!r} in the field'
            )

    if covered != actions:
        errors.append(
            f"{where}.steps must split the scribble's actions into consecutive "
            f"groups, every action exactly once, in order"
        )
    return errors


def _validate_scribble(
    i: int, scribble: Any, by_n: Dict[int, Dict], position: Dict[int, int],
    ids: set, action_sets: Dict[tuple, str],
) -> List[str]:
    where = f"scribbles[{i}]"
    if not isinstance(scribble, dict):
        return [f"{where} must be an object"]
    errors: List[str] = []

    sid = scribble.get("id")
    if not isinstance(sid, str) or not ID_RE.match(sid):
        errors.append(f"{where}.id must be snake_case (a-z, 0-9, _), at most 64 chars")
    elif sid in ids:
        errors.append(f"{where}.id {sid!r} is duplicated")
    else:
        ids.add(sid)
        where = f"scribble {sid!r}"

    if not is_text(scribble.get("title")):
        errors.append(f"{where}.title must be a non-empty string")
    description = scribble.get("description")
    if not is_text(description):
        errors.append(f"{where}.description must be a non-empty string")
    elif len(description) > MAX_DESCRIPTION_LEN:
        errors.append(f"{where}.description must be at most {MAX_DESCRIPTION_LEN} chars")

    requires = scribble.get("requires")
    if not isinstance(requires, str):
        errors.append(f'{where}.requires must be a string, "" when it starts from anywhere')
    elif len(requires) > MAX_REQUIRES_LEN:
        errors.append(f"{where}.requires must be at most {MAX_REQUIRES_LEN} chars")

    for key in ("start_state", "end_state"):
        errors.extend(_validate_state(scribble.get(key), f"{where}.{key}"))

    actions = int_list(scribble.get("actions"))
    if actions is None:
        errors.append(f"{where}.actions must be a non-empty list of action ids")
        return errors
    unknown = [n for n in actions if n not in by_n]
    if unknown:
        errors.append(f"{where}.actions has unknown action ids {unknown}")
        return errors
    if any(position[a] >= position[b] for a, b in zip(actions, actions[1:])):
        errors.append(f"{where}.actions must be in recording order without repeats")
    not_replayable = [n for n in actions if not by_n[n]["replayable"]]
    if not_replayable:
        errors.append(f"{where}.actions {not_replayable} are not replayable")
    other = action_sets.get(tuple(actions))
    if other is not None:
        errors.append(f"{where} has the same actions as scribble {other!r}")
    elif isinstance(sid, str):
        action_sets[tuple(actions)] = sid

    errors.extend(_validate_steps(where, scribble.get("steps"), actions, by_n))
    errors.extend(_validate_identify(where, scribble.get("identify"), actions, by_n))
    return errors


def validate(response: Any, normalized: Dict[str, Any]) -> List[str]:
    """Every reason the response cannot be materialized. Empty means valid."""
    if not isinstance(response, dict):
        return ["the answer must be a JSON object"]
    by_n, position = _indexes(normalized)
    errors: List[str] = []

    recording = response.get("recording")
    if not (
        isinstance(recording, dict)
        and is_text(recording.get("title"))
        and is_text(recording.get("summary"))
    ):
        errors.append("recording.title and recording.summary must be non-empty strings")

    errors.extend(_validate_annotations(response, by_n))

    scribbles = response.get("scribbles")
    if not isinstance(scribbles, list) or not scribbles:
        errors.append("scribbles must be a non-empty list")
        return errors
    ids: set = set()
    action_sets: Dict[tuple, str] = {}
    for i, scribble in enumerate(scribbles):
        errors.extend(_validate_scribble(
            i, scribble, by_n, position, ids, action_sets,
        ))
    return errors


__all__ = ["validate"]
