"""Turning a validated answer into the files that get replayed.

A scribble becomes a raw-flow subset: the recorded actions are copied here, never
rewritten, so what runs is exactly what was captured, renumbered and reduced to
the actions the model selected. Two things are built rather than copied, because
both decide what reaches the screen: the selector order, and one ``press_key``
carrying the text a run of keystrokes left in a field.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Tuple

from . import __version__
from .identity import (
    candidates_from_record, recorded_values, selector_for,
)
from .normalize import SELECTOR_TOOLS
from .schema import property_list
from .win32_input import chord_sendkeys, escape_sendkeys


def identify_pairs(scribble: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The LLM's property choices as ``{action, by}`` pairs, in scribble order."""
    included = set(scribble.get("actions") or [])
    out: List[Dict[str, Any]] = []
    for entry in scribble.get("identify") or []:
        if not isinstance(entry, dict) or entry.get("action") not in included:
            continue
        props = property_list(entry.get("by"))
        if props:
            out.append({"action": entry["action"], "by": props})
    return out


def describe_scribbles(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Validated scribbles, each pointing at the workflow file it materializes to."""
    out = []
    for scribble in response["scribbles"]:
        out.append({
            "id": scribble["id"],
            "title": scribble["title"],
            "description": scribble["description"],
            "requires": scribble["requires"],
            "start_state": scribble["start_state"],
            "end_state": scribble["end_state"],
            "actions": scribble["actions"],
            "identify": identify_pairs(scribble),
            "steps": [
                {key: step[key] for key in ("intent", "actions", "typed") if step.get(key)}
                for step in scribble["steps"]
            ],
            "workflow": f'workflows/{scribble["id"]}.json',
        })
    return out


def _collapses(scribble: Dict[str, Any]) -> Dict[int, Tuple[str, List[int]]]:
    """Typed steps, keyed by the first recorded action they replace."""
    out: Dict[int, Tuple[str, List[int]]] = {}
    for step in scribble.get("steps") or []:
        if not isinstance(step, dict) or not isinstance(step.get("typed"), str):
            continue
        numbers = [n for n in step.get("actions") or [] if isinstance(n, int)]
        if step["typed"] and len(numbers) > 1:
            out[numbers[0]] = (step["typed"], numbers)
    return out


def _collapsed(typed: str, numbers: List[int], raw_by_n: Dict[int, Dict]) -> Dict[str, Any]:
    """One press_key holding the text a run of keystrokes left in the field.

    The run's own keys cannot be copied: replaying them types the same characters one
    call at a time, which is the thing being collapsed. ``source_n`` keeps the ids this
    action stands for, so a correction can be traced back to the recording.
    """
    first = raw_by_n.get(numbers[0]) or {}
    last = raw_by_n.get(numbers[-1]) or first
    action: Dict[str, Any] = {
        "n": 0,
        "ts": first.get("ts", ""),
        "tool": "press_key",
        "args": {"key": escape_sendkeys(typed)},
        "typed": typed,
        "source_n": list(numbers),
        "note": f"Collapsed {len(numbers)} recorded keystrokes into the text the field holds.",
    }
    for key in ("focus", "window", "state_before", "state_after"):
        source = last if key == "state_after" else first
        if source.get(key):
            action[key] = copy.deepcopy(source[key])
    return action


def workflow_flow(
    scribble: Dict[str, Any], flow: Dict[str, Any], recording_id: str, source_flow: str,
) -> Dict[str, Any]:
    """The scribble as a raw-flow file: recorded actions copied, renumbered.

    Selector order decides which element replay reaches, so it is built here from
    the recorded facts: the property the LLM identified the element by first, then
    the foreground window's selectors when the hit element belonged to another
    process, then the combinations the recording shows are unique, then whatever
    the recorder stored. Rival elements are dropped from the copy - they were the
    evidence for the choice, not something replay needs.
    """
    raw_by_n = {a.get("n", i + 1): a for i, a in enumerate(flow.get("actions") or [])}
    choices = {pair["action"]: pair["by"] for pair in identify_pairs(scribble)}
    collapses = _collapses(scribble)
    covered = {n for _, numbers in collapses.values() for n in numbers[1:]}
    actions = []
    for source_n in scribble["actions"]:
        if source_n in covered:
            continue
        if source_n in collapses:
            typed, numbers = collapses[source_n]
            actions.append(_collapsed(typed, numbers, raw_by_n))
            continue
        action = copy.deepcopy(raw_by_n[source_n])
        action.pop("visible", None)
        action["source_n"] = source_n
        if action.get("tool") == "press_key":
            args = action.setdefault("args", {})
            args["key"] = chord_sendkeys(args.get("key", ""))
        identity = action.get("identity") or {}
        if identity:
            action["identity"] = {
                key: value for key, value in identity.items()
                if key not in ("rivals", "truncated", "values")
            }
        if action.get("tool") not in SELECTOR_TOOLS:
            actions.append(action)
            continue
        args = action.setdefault("args", {})
        foreground = (action.get("foreground") or {}).get("selectors") or []
        recorded = args.get("selectors") or (
            [args["selector"]] if args.get("selector") else []
        )
        chosen = ""
        if source_n in choices:
            chosen = selector_for(
                recorded_values(action.get("element")),
                choices[source_n],
                identity.get("position", -1),
            )
        derived = (
            candidates_from_record(action.get("element"), identity)
            if identity.get("shared") else []
        )
        merged = list(dict.fromkeys(
            [value for value in ([chosen] if chosen else []) + derived
             if value not in ("", None)]
            + foreground + recorded
        ))
        if merged:
            args["selectors"] = merged
            args["selector"] = merged[0]
        if chosen:
            args["identify_by"] = list(choices[source_n])
        actions.append(action)
    for new_n, action in enumerate(actions, start=1):
        action["n"] = new_n

    source_session = flow.get("session") or {}
    session: Dict[str, Any] = {
        "id": f'{recording_id}/{scribble["id"]}',
        "started": source_session.get("started", ""),
        "scriber": __version__,
        "source_flow": source_flow,
        "scribble": scribble["id"],
        "note": "Scribble. Actions are copied from the source flow; "
                "source_n is the recorded action number, or the numbers a typed "
                "action collapses.",
    }
    if source_session.get("pruned"):
        session["pruned"] = True
    # Self-describing metadata so a workflow can be indexed and invoked on its
    # own: prerequisite states what must be available and focused before replay.
    workflow_meta = {
        "id": scribble["id"],
        "title": scribble["title"],
        "description": scribble["description"],
        "prerequisite": scribble["requires"],
        "start_state": scribble["start_state"],
        "end_state": scribble["end_state"],
    }
    return {"session": session, "workflow": workflow_meta, "actions": actions}


__all__ = ["describe_scribbles", "identify_pairs", "workflow_flow"]
