"""What the scribe agent's dedup answer says, and whether the recording can honour it.

The answer is a list of per-scribble decisions: reuse an existing entry, or keep the proposal beside
it and say what makes the two different. Parsing and refusal live here; :mod:`workflow_scriber.dedup`
applies what survives. Code insists on one thing only - a keep-both has to state a real difference -
because everything else about whether two routines are the same routine is the model's call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .extract import parse_response
from .scribble_matcher import Match, descriptions_differ


@dataclass
class Decision:
    """What the scribe agent answered about one proposed scribble."""

    scribble: str
    reuse: str = ""
    descriptions: Dict[str, str] = field(default_factory=dict)


def read(reply: str) -> Tuple[List[Decision], Optional[str]]:
    """The decisions in a reply, plus the reason it could not be read."""
    data, error = parse_response(reply)
    if error:
        return [], error
    entries = data.get("decisions") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], 'the answer has no "decisions" list'
    out = []
    for item in entries:
        if not isinstance(item, dict) or not item.get("scribble"):
            return [], "every decision needs a scribble id"
        descriptions = item.get("descriptions") or {}
        if not isinstance(descriptions, dict):
            return [], '"descriptions" must map ids to text'
        out.append(Decision(
            scribble=str(item["scribble"]), reuse=str(item.get("reuse") or "").strip(),
            descriptions={str(k): str(v) for k, v in descriptions.items()},
        ))
    return out, None


def standing(scribble: Dict[str, Any], decisions: List[Decision]) -> str:
    """The description that will stand: the rewrite if there is one, the proposal's otherwise."""
    for decision in decisions:
        wanted = decision.descriptions.get(scribble["id"])
        if wanted:
            return wanted
    return str(scribble.get("description", ""))


def refusals(
    decisions: List[Decision], proposed: Dict[str, Dict[str, Any]],
    near_by_id: Dict[str, List[Match]], named: Dict[str, Any],
) -> List[str]:
    """Why the answer cannot be applied as it stands."""
    errors: List[str] = []
    for decision in decisions:
        if decision.scribble not in proposed:
            errors.append(f"{decision.scribble!r} is not one of the proposed scribbles")
        if decision.reuse and decision.reuse not in named:
            errors.append(
                f"{decision.scribble} reuses {decision.reuse!r}, which the library does not hold")
        for key in decision.descriptions:
            if key != decision.scribble and key not in named:
                errors.append(f"{decision.scribble} rewrites {key!r}, which the library does not hold")
        if decision.reuse or not near_by_id.get(decision.scribble):
            continue
        mine = standing(proposed[decision.scribble], decisions)
        for other in near_by_id[decision.scribble]:
            entry = named.get(other.name)
            if entry is None:
                continue
            theirs = decision.descriptions.get(other.name) or str(entry.description or "")
            if not descriptions_differ(mine, theirs):
                errors.append(
                    f"{decision.scribble} is kept beside {other.name} but the two descriptions say "
                    f"the same thing; say what makes them different"
                )
    answered = [decision.scribble for decision in decisions]
    for sid in sorted({name for name in answered if answered.count(name) > 1}):
        errors.append(f"{sid} was answered more than once")
    return list(dict.fromkeys(errors))


__all__ = ["Decision", "read", "refusals", "standing"]
