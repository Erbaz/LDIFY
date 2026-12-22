"""Extract, show what was written, judge it, keep what the user approves."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from ..extract import chain_path, extract_file
from ..llm import make_agent, make_completer
from ..prompt import SYSTEM_PROMPT
from . import chat_cycle, judge
from .ui import Console


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def prune_chain(out_dir: Path, removed: List[str]) -> int:
    """Drop the chain steps whose scribbles the user deleted. Returns how many went.

    A chain that runs into a missing workflow file stops the run, so approving fewer
    scribbles has to narrow the chain rather than leave a step pointing at nothing.
    """
    path = chain_path(out_dir.name)
    if not removed or not path.is_file():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    gone = set(removed)
    steps = [step for step in data.get("steps") or [] if step.get("scribble") not in gone]
    dropped = len(data.get("steps") or []) - len(steps)
    if not steps:
        path.unlink()
    else:
        _write_json(path, {**data, "steps": steps})
    return dropped


def keep_scribbles(out_dir: Path, kept: List[str]) -> List[str]:
    """Rewrite the bundle with the kept entries and delete the rest.

    Returns the removed ids. The context card, raw replies and evaluation stay.
    """
    bundle_path = out_dir / "scribbles.json"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    kept_set = set(kept)
    removed = [s["id"] for s in bundle["scribbles"] if s["id"] not in kept_set]
    bundle["scribbles"] = [s for s in bundle["scribbles"] if s["id"] in kept_set]

    for sid in removed:
        for name in (f"{sid}.json", f"{sid}.replayed.json"):
            (out_dir / "workflows" / name).unlink(missing_ok=True)
    _write_json(bundle_path, bundle)
    return removed


def show(console: Console, bundle: Dict[str, Any], notes: Dict[str, Dict[str, str]]) -> None:
    for i, scribble in enumerate(bundle["scribbles"], start=1):
        console.say(
            f"\n[{i}] {scribble['title']}  ({len(scribble['actions'])} actions)"
        )
        console.say(f"    {scribble['description']}")
        if scribble["requires"]:
            console.say(f"    needs:   {scribble['requires']}")
        note = notes.get(scribble["id"])
        if note:
            console.say(f"    replay:  {note['replay']}")
            if note.get("caution"):
                console.say(f"    caution: {note['caution']}")


def run(console: Console, flow: Path) -> None:
    agent = make_agent(SYSTEM_PROMPT)
    console.say(f"\nAsking {agent.model} for scribbles in {flow.name} ...")
    try:
        out_dir, result = extract_file(flow, agent.chat, agent.model)
    except ValueError as exc:
        console.say(f"No scribbles written.\n{exc}")
        return

    complete, model = make_completer()
    console.say(f"Judging {len(result.workflows)} scribbles ...")
    evaluation = judge.judge(result.bundle, result.workflows, complete)
    _write_json(out_dir / "evaluation.json", judge.payload(evaluation, model))

    console.say(f"\nWrote {out_dir}")
    for path in sorted(out_dir.rglob("*.json")):
        console.say(f"  {path}")
    if not evaluation.available:
        console.say(f"\nJudge unavailable: {evaluation.error}")

    scribbles = result.bundle["scribbles"]
    show(console, result.bundle, evaluation.notes)
    if result.bundle.get("chain"):
        chat_cycle.chain_report(console, result.bundle, out_dir.name)
        chat_cycle.review(console, agent, result, out_dir)
    picked = console.choose_many(
        [f"{s['id']} - {s['title']}" for s in scribbles],
        "\nKeep which? (e.g. 1,3 or 2-4, all, none): ",
    )
    kept = [scribbles[i]["id"] for i in picked]
    removed = keep_scribbles(out_dir, kept)
    dropped = prune_chain(out_dir, removed)

    console.say(f"\nKept {len(kept)}, deleted {len(removed)}.")
    if dropped:
        console.say(f"Chain shortened by {dropped} deleted step(s).")
    for sid in kept:
        console.say(f"  {out_dir / 'workflows' / f'{sid}.json'}")


__all__ = ["keep_scribbles", "prune_chain", "run", "show"]