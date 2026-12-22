"""How close a proposal is to what the library already holds: facts, never a verdict.

Run after run, the same journey gets recorded again, so the scribe agent is shown what already exists
and what differs. Nothing here deletes or merges anything: ``match`` and ``chain_match`` return a score
with the reasons behind it, and ``section`` renders those into the prompt. The scribe agent decides
whether that is one scribble or two, which is why the score is a report and not a key - the text a
``type_text`` action entered is the clearest case, identical controls with a different word in them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .chain import _identity
from .match_reasons import compare_identities, compare_states, compare_tools, compare_typed
from .normalize import typing_spans

#: Below this, a near match is noise: it says more about the library's size than the proposal.
MIN_REPORT = 0.4


@dataclass(frozen=True)
class Match:
    """One existing entry, and everything the two recordings have and do not have in common."""

    name: str
    score: float
    reasons: List[str]

    def line(self) -> str:
        return f"{self.name} (match {self.score:.2f}): " + "; ".join(self.reasons)


def _actions(flow: Dict[str, Any], numbers: Optional[Sequence[int]] = None) -> List[Dict[str, Any]]:
    raw = flow.get("actions") or []
    if numbers is None:
        return list(raw)
    by_n = {action.get("n"): action for action in raw}
    return [by_n[n] for n in numbers if n in by_n]


def _tool_seq(actions: List[Dict[str, Any]]) -> List[str]:
    return [str(action.get("tool", "")) for action in actions]


def _element_of(action: Dict[str, Any]) -> Dict[str, Any]:
    """The element one action was aimed at, with its window title filled in.

    A flow records the element and the window separately, while a state element carries
    ``window_title``. Without the same title on both sides, ``chain._identity`` compares them as
    unnamed and an identical control name in two applications looks like one.
    """
    element = dict(action.get("element") or {})
    element.setdefault("window_title", (action.get("window") or {}).get("title", ""))
    return element


def _identities(actions: List[Dict[str, Any]]) -> List[Tuple]:
    out = []
    for action in actions:
        found = _identity(_element_of(action))
        if found:
            out.append(found)
    return out


def _typed(actions: List[Dict[str, Any]]) -> List[str]:
    """What each typing act left in a control, in the order it happened."""
    return [str(span.get("text", "")) for span in typing_spans(actions)]


def _windows(actions: List[Dict[str, Any]]) -> List[str]:
    titles = []
    for action in actions:
        title = str((action.get("window") or {}).get("title", "")).strip()
        if title and title not in titles:
            titles.append(title)
    return titles


def _workflow_actions(path: Path) -> List[Dict[str, Any]]:
    try:
        return _actions(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def match(proposed: Dict[str, Any], flow: Dict[str, Any], entry: Any) -> Match:
    """Score one proposal against one library entry, with the reasons the number is made of."""
    mine = _actions(flow, proposed.get("actions"))
    theirs = _workflow_actions(entry.path)
    tools, tool_reasons = compare_tools(_tool_seq(mine), _tool_seq(theirs))
    identities, identity_reasons = compare_identities(
        _identities(mine), _identities(theirs))
    score = round(0.5 * tools + 0.5 * identities, 2)
    reasons = tool_reasons + identity_reasons
    reasons += compare_typed(_typed(mine), _typed(theirs))
    reasons += compare_states(proposed.get("start_state"), entry.start_state)
    my_titles, their_titles = _windows(mine), _windows(theirs)
    if my_titles and their_titles and my_titles[0] == their_titles[0]:
        reasons.append(f"same window: {my_titles[0]}")
    elif my_titles and their_titles:
        reasons.append(f"different window: {my_titles[0]!r} vs {their_titles[0]!r}")
    return Match(name=f"{entry.recording}/{entry.id}", score=score, reasons=reasons)


def matches(proposed: Dict[str, Any], flow: Dict[str, Any], entries: Sequence[Any]) -> List[Match]:
    """The library entries worth telling the scribe agent about, closest first."""
    found = [match(proposed, flow, entry) for entry in entries]
    return sorted((item for item in found if item.score >= MIN_REPORT),
                  key=lambda item: -item.score)


def chain_match(plan: Sequence[Dict[str, Any]], chains: Sequence[Path]) -> List[Match]:
    """An authored chain against the saved ones, on the ordered scribble ids it steps through."""
    mine = [str(step.get("scribble", "")) for step in plan if step.get("scribble")]
    out: List[Match] = []
    for path in chains:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        theirs = [str(step.get("scribble", "")) for step in data.get("steps") or []]
        if not theirs:
            continue
        ratio = SequenceMatcher(None, mine, theirs).ratio()
        reasons = [f"step order {ratio:.2f}: {' -> '.join(mine)} vs {' -> '.join(theirs)}"]
        out.append(Match(name=path.stem, score=round(ratio, 2), reasons=reasons))
    return sorted((item for item in out if item.score >= MIN_REPORT), key=lambda item: -item.score)


def section(by_scribble: Dict[str, List[Match]]) -> str:
    """The ALREADY IN THE LIBRARY block: what exists, how close, and what differs."""
    lines = ["", "ALREADY IN THE LIBRARY - decide reuse or keep-both for each scribble listed:"]
    for sid, found in by_scribble.items():
        lines.append(f"- proposed {sid}:")
        lines.extend(f"    {item.line()}" for item in found)
    return "\n".join(lines)


def descriptions_differ(left: str, right: str) -> bool:
    """Whether two descriptions actually say different things."""
    return (left or "").strip().lower() != (right or "").strip().lower()


__all__ = [
    "MIN_REPORT", "Match", "chain_match", "descriptions_differ", "matches",
    "match", "section",
]
