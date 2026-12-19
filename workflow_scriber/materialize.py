"""Turning a validated answer into the files that get replayed.

A scribble becomes a raw-flow subset: the recorded actions are copied here, never
rewritten, so what runs is exactly what was captured, renumbered and reduced to
the actions the model selected. The only thing built rather than copied is the
selector order, because that order decides which element a click reaches.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List

from . import __version__
from .identity import (
    candidates_from_record, recorded_values, selector_for,
)
from .normalize import SELECTOR_TOOLS
from .schema import property_list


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
                {"intent": step["intent"], "actions": step["actions"]}
                for step in scribble["steps"]
            ],
            "workflow": f'workflows/{scribble["id"]}.json',
        })
    return out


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
    actions = []
    for new_n, source_n in enumerate(scribble["actions"], start=1):
        action = copy.deepcopy(raw_by_n[source_n])
        action.pop("visible", None)
        action["n"] = new_n
        action["source_n"] = source_n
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

    source_session = flow.get("session") or {}
    session: Dict[str, Any] = {
        "id": f'{recording_id}/{scribble["id"]}',
        "started": source_session.get("started", ""),
        "scriber": __version__,
        "source_flow": source_flow,
        "scribble": scribble["id"],
        "note": "Scribble. Actions are copied from the source flow; "
                "source_n is the recorded action number.",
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
