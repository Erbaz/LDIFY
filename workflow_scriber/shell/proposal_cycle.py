"""Read what an agent proposed from its own run, talk it through, keep what you approve.

The proposal landed in the library while nobody was watching: leg four of the loop. Nothing here
runs during a gui agent session, and nothing is written to the library that a human has not kept.
The conversation that produced the proposal is reopened, so the agent being asked remembers the
transcript it read, and the recording leaves the queue only once it has been looked at.
"""

from __future__ import annotations

from pathlib import Path
from typing import List

from .. import after_run
from ..extract import Extraction
from ..llm import ScribeAgent
from . import chat_cycle, review_cycle
from .ui import Console

#: The same question the human review asks, because it is the same decision.
KEEP = "\nKeep which? (e.g. 1,3 or 2-4, all, none): "


def _refusals(console: Console, bundle: dict) -> None:
    """What the library check was never able to answer."""
    errors: List[str] = (bundle.get("proposal") or {}).get("dedup_refused") or []
    if not errors:
        return
    console.say("\nThe library check was left unanswered:")
    for error in errors:
        console.say(f"  - {error}")


def _talk(console: Console, extraction: Extraction, agent: ScribeAgent, out_dir: Path) -> None:
    """Ask the agent that wrote this, when its conversation can be rebuilt."""
    if agent is None:
        console.say("\nIts conversation cannot be reopened: no model configured, or none stored.")
        return
    chat_cycle.converse(console, agent, extraction, out_dir)


def run(console: Console) -> None:
    queue = after_run.pending()
    if not queue:
        console.say("\nNo agent run is waiting for review.")
        return
    console.say(f"\n{len(queue)} proposal(s) from agent runs are unreviewed.")
    pick = console.choose([after_run.label(out_dir) for out_dir in queue], "Review which? ")
    if pick is None:
        return
    out_dir = queue[pick]
    extraction = after_run.open_proposal(out_dir)
    if extraction is None:
        console.say(f"\nNothing readable in {out_dir.name}: no scribbles to review.")
        return

    bundle = extraction.bundle
    console.say(f"\n{out_dir.name} - {(bundle.get('recording') or {}).get('title', '')}")
    _refusals(console, bundle)
    review_cycle.show(console, bundle, {})
    if bundle.get("chain"):
        chat_cycle.chain_report(console, bundle, out_dir.name)
    _talk(console, extraction, after_run.reopened(out_dir), out_dir)

    scribbles = bundle.get("scribbles") or []
    kept = [scribbles[i]["id"] for i in console.choose_many(
        [f"{s['id']} - {s['title']}" for s in scribbles], KEEP)]
    removed = review_cycle.keep_scribbles(out_dir, kept)
    dropped = review_cycle.prune_chain(out_dir, removed)
    after_run.mark_reviewed(out_dir)
    console.say(f"\nKept {len(kept)}, deleted {len(removed)}.")
    if dropped:
        console.say(f"Chain shortened by {dropped} deleted step(s).")


__all__ = ["KEEP", "run"]
