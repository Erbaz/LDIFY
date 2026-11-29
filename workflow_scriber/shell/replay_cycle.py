"""Pick an approved scribble and replay it on the live desktop."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from . import catalog
from .ui import Console


def _resolve(
    console: Console, answer: str, entries: List[catalog.Scribble],
) -> Optional[catalog.Scribble]:
    if answer.isdigit():
        n = int(answer)
        if 1 <= n <= len(entries):
            return entries[n - 1]
        console.say(f"No scribble {n}.")
        return None

    matches = [e for e in entries if e.id == answer or e.path.stem == answer]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        console.say(f"{answer!r} matches more than one recording:")
        index = console.choose([e.label for e in matches], "Which one? ")
        return matches[index] if index is not None else None

    path = Path(answer)
    if path.is_file():
        return catalog.Scribble(
            recording=path.parent.name, id=path.stem, title=path.stem,
            description="", actions=0, path=path,
        )
    console.say(f"No scribble or file named {answer!r}.")
    return None


def run(console: Console) -> None:
    entries = catalog.scribbles()
    if not entries:
        console.say("No scribbles to replay yet. Record a flow first.")
        return

    console.say("")
    console.numbered([entry.label for entry in entries])
    answer = console.ask("Replay which? (number, id or path; Enter to cancel): ")
    if not answer:
        return
    entry = _resolve(console, answer, entries)
    if entry is None:
        return

    console.say(f"\n{entry.title}")
    if entry.description:
        console.say(f"  {entry.description}")
    note = catalog.notes(entry.path.parent.parent).get(entry.id)
    if note:
        console.say(f"  replay:  {note.get('replay', '')}")
        if note.get("caution"):
            console.say(f"  caution: {note['caution']}")
    if entry.requires:
        console.say(f"\n  Needs: {entry.requires}")
        if not console.confirm("Is that state on screen now?"):
            console.say("Not replaying. Set that state up first.")
            return
    elif not console.confirm(f"\nReplay {entry.title}?"):
        return

    from ..replay import replay

    console.say("")
    code = replay(entry.path)
    console.say("Replay finished." if code == 0 else f"Replay stopped (exit {code}).")


__all__ = ["run"]