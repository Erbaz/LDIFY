"""Extract, show what was written, judge it, keep what the user approves."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from ..extract import extract_file
from ..llm import make_completer
from . import judge
from .ui import Console


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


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


def _show(console: Console, bundle: Dict[str, Any], notes: Dict[str, Dict[str, str]]) -> None:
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
    complete, model = make_completer()
    console.say(f"\nAsking {model} for scribbles in {flow.name} ...")
    try:
        out_dir, result = extract_file(flow, complete, model)
    except ValueError as exc:
        console.say(f"No scribbles written.\n{exc}")
        return

    console.say(f"Judging {len(result.workflows)} scribbles ...")
    evaluation = judge.judge(result.bundle, result.workflows, complete)
    _write_json(out_dir / "evaluation.json", judge.payload(evaluation, model))

    console.say(f"\nWrote {out_dir}")
    for path in sorted(out_dir.rglob("*.json")):
        console.say(f"  {path}")
    if not evaluation.available:
        console.say(f"\nJudge unavailable: {evaluation.error}")

    scribbles = result.bundle["scribbles"]
    _show(console, result.bundle, evaluation.notes)
    picked = console.choose_many(
        [f"{s['id']} - {s['title']}" for s in scribbles],
        "\nKeep which? (e.g. 1,3 or 2-4, all, none): ",
    )
    kept = [scribbles[i]["id"] for i in picked]
    removed = keep_scribbles(out_dir, kept)

    console.say(f"\nKept {len(kept)}, deleted {len(removed)}.")
    for sid in kept:
        console.say(f"  {out_dir / 'workflows' / f'{sid}.json'}")


__all__ = ["run", "keep_scribbles"]