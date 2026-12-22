"""The chain extraction proposed, then the human's three options about it."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from ..extract import Extraction, chain_path, write
from ..llm import ScribeAgent
from ..prompt import render_chat
from ..revise import proposal, set_chain
from .ui import Console

#: What the reviewer is asked to pick between, after the first answer.
CHOICES = ("discard chain", "converse with agent", "approve")


def chain_report(console: Console, bundle: Dict[str, Any], rec_id: str) -> None:
    """Each declared step and what the recording showed for it, including the gaps."""
    plan = bundle.get("chain") or []
    if not plan:
        return
    console.say("\nDeclared steps:")
    for entry in plan:
        intent = entry.get("intent", "")
        if entry.get("scribble"):
            wait = entry.get("wait_s")
            gap = f" (then {wait:g}s)" if wait is not None else ""
            console.say(f"  {entry['step']}. {intent} -> {entry['scribble']}{gap}")
        else:
            console.say(
                f"  {entry['step']}. {intent} -> NOT OBSERVED: "
                f"{entry.get('unobserved', 'nothing in the recording did this')}"
            )
    if chain_path(rec_id).is_file():
        console.say(f"  Chain: {chain_path(rec_id)}")


def converse(
    console: Console, agent: ScribeAgent, extraction: Extraction, out_dir: Path,
) -> None:
    """Ask about the answer or ask for a change, until the human stops typing."""
    console.say(
        "\nAsk why it wrote what it did, or say what to change: the order, a settle time,\n"
        "which scribble carries a step. A blank line leaves the conversation."
    )
    refused: Optional[List[str]] = None
    while True:
        question = console.ask("you> ")
        if not question:
            return
        reply = agent.chat(render_chat(question, refused))
        refused = None
        extraction.responses.append(reply)
        console.say(f"\nagent> {reply}")
        chain, unreadable = proposal(reply)
        if unreadable:
            console.say(f"(that JSON block was not a chain I could read: {unreadable})")
        elif chain is not None:
            refused = set_chain(extraction, chain)
            if refused:
                console.say("Validation refused the change:")
                for error in refused:
                    console.say(f"  - {error}")
            else:
                console.say("\nChain updated.")
        write(extraction, out_dir)


def review(console: Console, agent: ScribeAgent, extraction: Extraction, out_dir: Path) -> None:
    """Approve the chain as it stands, talk it through, or discard it."""
    while True:
        choice = console.choose(list(CHOICES), "About that chain: ")
        if choice == 0:
            set_chain(extraction, None)
            write(extraction, out_dir)
            console.say(f"\nChain discarded: {chain_path(out_dir.name)} removed.")
            return
        if choice == 1:
            converse(console, agent, extraction, out_dir)
            chain_report(console, extraction.bundle, out_dir.name)
            continue
        return


__all__ = ["CHOICES", "chain_report", "converse", "review"]
