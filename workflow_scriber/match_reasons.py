"""The reasons behind a match score: what two recordings have in common, and what they do not.

Kept separate from :mod:`workflow_scriber.scribble_matcher` because this is the vocabulary of the
comparison - tool order, element identities, typed text, needed states - while the matcher decides
what to report and how to weight it. Each function returns a score between 0 and 1 with the
sentences that explain it, and never a verdict.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .chain import _identity


def _named(identity: Tuple) -> str:
    return str(identity[2] or identity[1] or "?")


def _listed(items: Sequence[str], limit: int = 6) -> str:
    return ", ".join(sorted(set(items))[:limit])


def compare_tools(proposed: List[str], existing: List[str]) -> Tuple[float, List[str]]:
    """How alike the two runs of verbs are, in order."""
    if not proposed and not existing:
        return 0.0, ["neither side has a single action"]
    ratio = SequenceMatcher(None, proposed, existing).ratio()
    return ratio, [f"tool order {ratio:.2f}: {'/'.join(proposed)} vs {'/'.join(existing)}"]


def compare_identities(
    proposed: List[Tuple], existing: List[Tuple]
) -> Tuple[float, List[str]]:
    """How many of the controls either side named are the same control."""
    shared, new, old = [], [], []
    remaining = list(existing)
    for identity in proposed:
        if identity in remaining:
            remaining.remove(identity)
            shared.append(_named(identity))
        else:
            new.append(_named(identity))
    old = [_named(identity) for identity in remaining]
    total = len(proposed) + len(existing)
    score = (2.0 * len(shared) / total) if total else 0.0
    reasons = []
    if shared:
        reasons.append(f"same controls: {_listed(shared)}")
    if new:
        reasons.append(f"only the proposal uses: {_listed(new)}")
    if old:
        reasons.append(f"only the library entry uses: {_listed(old)}")
    return score, reasons or ["no control either side identified"]


def compare_typed(proposed: List[str], existing: List[str]) -> List[str]:
    """Whether the same words were entered, which is how two runs of one journey differ."""
    if not proposed and not existing:
        return []
    if proposed == existing:
        return ["the text entered is the same"]
    if not existing:
        return [f"the proposal enters text the library entry does not: {proposed!r}"]
    if not proposed:
        return [f"the library entry enters text the proposal does not: {existing!r}"]
    pairs = ", ".join(
        f"{mine!r} vs {theirs!r}" for mine, theirs in zip(proposed, existing) if mine != theirs
    )
    return [f"the text entered differs: {pairs or 'a different number of typing acts'}"]


def _identity_set(state: Optional[Dict[str, Any]]) -> set:
    items = list((state or {}).get("elements") or [])
    focus = (state or {}).get("focus")
    if isinstance(focus, dict):
        items.append(focus)
    return {identity for item in items if (identity := _identity(item))}


def compare_states(
    proposed: Optional[Dict[str, Any]], existing: Optional[Dict[str, Any]]
) -> List[str]:
    """Whether the two say they start and end among the same controls."""
    mine, theirs = _identity_set(proposed), _identity_set(existing)
    if not mine or not theirs:
        return ["no recorded states to compare"]
    if mine == theirs:
        return ["the elements it needs and leaves agree"]
    only_new = sorted({_named(item) for item in mine - theirs})
    only_old = sorted({_named(item) for item in theirs - mine})
    return [f"states differ: {'+'.join(only_new) or 'nothing'} only in the proposal, "
            f"{'+'.join(only_old) or 'nothing'} only in the library entry"]


__all__ = ["compare_identities", "compare_states", "compare_tools", "compare_typed"]
