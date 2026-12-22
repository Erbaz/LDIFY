"""The dedup turn: the scribe agent decides, code applies what it answered.

Self-improvement is not live. After a run, extraction proposes scribbles, and :mod:`scribble_matcher`
measures each proposal against the library. This module hands those facts to the same conversation that
wrote the proposal and does what comes back: a reused scribble writes no new workflow file and its chain
step points at the library's instead, and a keep-both writes both - possibly rewording the *existing*
approved entry, because a distinction usually needs both sides said differently. The answer's own shape
and its refusals are :mod:`workflow_scriber.decisions`; what is left here is the writing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from .decisions import Decision, read, refusals
from .extract import Extraction
from .llm import Chat
from .prompt import render_dedup
from .scribble_matcher import Match, chain_match, matches, section

ATTEMPTS = 2


def _json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def library_entries(entries: Sequence[Any], rec_id: str) -> Dict[str, Any]:
    """The library, named the way the agent names it - minus the recording being rewritten."""
    return {f"{entry.recording}/{entry.id}": entry for entry in entries
            if entry.recording != rec_id}


def near(
    extraction: Extraction, named: Dict[str, Any]
) -> List[Tuple[Dict[str, Any], List[Match]]]:
    """Each proposal with the library entries worth telling the agent about, closest first."""
    out = []
    for scribble in extraction.bundle.get("scribbles") or []:
        found = matches(scribble, extraction.raw, list(named.values()))
        if found:
            out.append((scribble, found))
    return out


def _swap_steps(steps: List[Dict[str, Any]], reused: Dict[str, Any]) -> None:
    for step in steps:
        entry = reused.get(step.get("scribble"))
        if entry is None:
            continue
        step["scribble"] = entry.id
        step["recording"] = entry.recording


def _reword(extraction: Extraction, sid: str, text: str) -> None:
    """Apply a rewrite the agent asked for to its own new proposal."""
    for scribble in extraction.bundle.get("scribbles") or []:
        if scribble.get("id") == sid:
            scribble["description"] = text
    workflow = extraction.workflows.get(sid)
    if workflow:
        workflow.setdefault("workflow", {})["description"] = text


def _rewrite(entry: Any, text: str, reply: str) -> None:
    """Reword an already-approved library entry, leaving the reply that asked for it on record."""
    folder = Path(entry.path).parents[1]
    bundle_path = folder / "scribbles.json"
    try:
        bundle = _json(bundle_path)
    except (OSError, ValueError):
        return
    changed = False
    for scribble in bundle.get("scribbles") or []:
        if scribble.get("id") != entry.id:
            continue
        scribble["description"] = text
        changed = True
    if not changed:
        return
    bundle_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    workflow = _json(Path(entry.path))
    workflow.setdefault("workflow", {})["description"] = text
    Path(entry.path).write_text(json.dumps(workflow, indent=2, ensure_ascii=False), encoding="utf-8")
    replies = folder / "llm_responses.json"
    try:
        history = _json(replies) if replies.is_file() else []
    except ValueError:
        history = []
    if isinstance(history, list):
        history.append(f"dedup rewrite of {entry.recording}/{entry.id}: {reply}")
        replies.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


def apply(
    extraction: Extraction, decisions: List[Decision], named: Dict[str, Any], reply: str,
) -> Dict[str, Any]:
    """Do what was answered. Returns the proposals that stand as new scribbles."""
    reused: Dict[str, Any] = {}
    for decision in decisions:
        if not decision.reuse:
            continue
        entry = named.get(decision.reuse)
        if entry is None:
            continue
        reused[decision.scribble] = entry
        extraction.bundle["scribbles"] = [
            s for s in extraction.bundle["scribbles"] if s["id"] != decision.scribble
        ]
        extraction.workflows.pop(decision.scribble, None)

    _swap_steps(extraction.bundle.get("chain") or [], reused)
    if extraction.chain:
        _swap_steps(extraction.chain["steps"], reused)
        for step in extraction.chain["steps"]:
            entry = named.get(f"{step['recording']}/{step['scribble']}")
            if entry is not None:
                step["workflow"] = Path(entry.path).relative_to(
                    Path(entry.path).parents[1]).as_posix()
                step["title"] = entry.title
                step["start_state"] = entry.start_state

    for decision in decisions:
        for key, text in decision.descriptions.items():
            if key in named:
                _rewrite(named[key], text, reply)
                continue
            _reword(extraction, key, text)
    return {s["id"]: s for s in extraction.bundle.get("scribbles") or []}


def run(
    chat: Chat, extraction: Extraction, entries: Sequence[Any],
    chains: Sequence[Path] = (), attempts: int = ATTEMPTS,
) -> List[str]:
    """Ask once per proposal the library resembles, apply the answer, return any refusal left."""
    named = library_entries(entries, extraction.recording_id)
    if not named:
        return []
    listed = near(extraction, named)
    plan = extraction.bundle.get("chain") or []
    existing = chain_match(plan, chains) if plan else []
    if not listed and not existing:
        return []
    facts = section({scribble["id"]: found for scribble, found in listed}) if listed else ""
    chain_lines = ""
    if existing:
        chain_lines = "Chains already saved:\n" + "\n".join(
            f"    {item.line()}" for item in existing)
    proposed = {s["id"]: s for s in extraction.bundle.get("scribbles") or []}
    by_id = {scribble["id"]: found for scribble, found in listed}

    errors: List[str] = []
    for _ in range(attempts):
        reply = chat(render_dedup(facts, chain_lines, errors or None))
        extraction.responses.append(reply)
        decisions, unreadable = read(reply)
        if unreadable:
            errors = [unreadable]
            continue
        errors = refusals(decisions, proposed, by_id, named)
        if errors:
            continue
        apply(extraction, decisions, named, reply)
        return []
    return errors


__all__ = ["ATTEMPTS", "apply", "library_entries", "near", "run"]
