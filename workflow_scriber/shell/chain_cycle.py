"""Build and run ordered chains of approved scribbles."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import __version__, replay
from ..chain import chainable
from ..extract import CHAINS_DIR, LIBRARY_DIR
from ..schema import DEFAULT_STEP_DELAY
from . import catalog, replay_cycle
from .ui import Console

_POINTER = re.compile(r"^[pP](op)?$")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")
    return cleaned or _stamp()


def _notice(console: Console, state: Dict[str, Any]) -> None:
    summary = state.get("summary") or "the workflow's prerequisite"
    console.say(f"\nMake sure the screen is initially set to: {summary}")
    console.say("You are responsible for setting the initial state.")


def _blocked(
    console: Console, pairs: List[Tuple[catalog.Scribble, str]],
    chain: List[catalog.Scribble],
) -> None:
    """Why the rest is not offered, so a missing scribble is never a silent gap."""
    used = {entry.id for entry in chain}
    shown = [pair for pair in pairs if pair[0].id not in used]
    if not shown:
        return
    console.say("  Not chainable from here:")
    for entry, reason in shown:
        console.say(f"    {entry.label} — {reason}")


def _ask_delay(console: Console) -> float:
    while True:
        answer = console.ask(
            f"Delay between steps in seconds (Enter for {DEFAULT_STEP_DELAY:g}): "
        )
        if not answer:
            return DEFAULT_STEP_DELAY
        try:
            delay = float(answer)
        except ValueError:
            console.say("Enter a number of seconds.")
            continue
        if delay < 0:
            console.say("Delay cannot be negative.")
            continue
        return delay


def _save(chain: List[catalog.Scribble], name: str, step_delay: float) -> Path:
    CHAINS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _stamp()
    chain_id = f"chain_{stamp}"
    path = CHAINS_DIR / f"{_safe_name(name)}.json"
    payload = {
        "chain": {
            "id": chain_id,
            "name": name or chain_id,
            "created": datetime.now().isoformat(timespec="seconds"),
            "scriber": __version__,
            "note": "ordered scribble chain; executed in order by workflow_scriber.shell.chain_cycle",
            "step_delay": step_delay,
        },
        "steps": [
            {
                "n": n,
                "recording": entry.recording,
                "scribble": entry.id,
                "workflow": str(entry.path.relative_to(LIBRARY_DIR / entry.recording)),
                "title": entry.title,
                "start_state": entry.start_state,
                "end_state": entry.end_state,
            }
            for n, entry in enumerate(chain, start=1)
        ],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def run(console: Console) -> None:
    """Interactively build a chain, then offer to run it."""
    entries = catalog.scribbles()
    if not entries:
        console.say("No scribbles to chain yet. Record a flow first.")
        return

    console.say("")
    console.numbered([entry.label for entry in entries])
    answer = console.ask("Start with which scribble? (number, id or path; Enter to cancel): ")
    if not answer:
        return
    start = replay_cycle._resolve(console, answer, entries)
    if start is None:
        return

    _notice(console, start.start_state)
    chain = [start]
    current_end = start.end_state

    while True:
        candidates: List[Tuple[catalog.Scribble, str]] = []
        blocked: List[Tuple[catalog.Scribble, str]] = []
        for entry in entries:
            ok, reason = chainable(entry, current_end)
            (candidates if ok else blocked).append((entry, reason))

        if not candidates:
            console.say("\nNo more chainable scribbles.")
            _blocked(console, blocked, chain)
            break

        console.say("")
        console.numbered([f"{entry.label} — {reason}" for entry, reason in candidates])
        _blocked(console, blocked, chain)
        answer = console.ask(
            "Chain which? (number, Enter to finish, p to pop last): "
        )
        if not answer:
            break
        if _POINTER.match(answer):
            chain.pop()
            if not chain:
                console.say("Chain is empty. Start over to build a chain.")
                return
            current_end = chain[-1].end_state
            console.say(f"Popped last scribble. {len(chain)} step(s) remain.")
            continue
        if not answer.isdigit() or not (1 <= int(answer) <= len(candidates)):
            console.say(f"Enter 1–{len(candidates)}, p, or nothing.")
            continue
        entry = candidates[int(answer) - 1][0]
        chain.append(entry)
        current_end = entry.end_state
        console.say(f"Chained: {entry.label}")

    if not chain:
        return
    step_delay = _ask_delay(console)
    name = console.ask("Chain name (Enter for a timestamp): ")
    path = _save(chain, name, step_delay)
    console.say(f"\nSaved chain: {path}")
    if console.confirm("Run this chain now?"):
        run_chain(console, path)


def _chains() -> List[Path]:
    if not CHAINS_DIR.is_dir():
        return []
    return sorted(path for path in CHAINS_DIR.glob("*.json") if path.is_file())


def _chain_delay(data: Dict[str, Any]) -> float:
    """What the chain as a whole waits between steps, for steps that do not say otherwise."""
    value = (data.get("chain") or {}).get("step_delay", DEFAULT_STEP_DELAY)
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return DEFAULT_STEP_DELAY


def _delay(step: Dict[str, Any], default: float) -> float:
    """The settle time this step was recorded as needing before the next one runs."""
    try:
        value = step.get("delay_s")
        return default if value is None else max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def run_chain(console: Console, path: Optional[Path] = None) -> None:
    """Execute a saved chain step by step with the normal replay function."""
    if path is None:
        files = _chains()
        if not files:
            console.say("No saved chains yet. Build one first.")
            return
        console.say("")
        console.numbered([file.stem for file in files])
        answer = console.ask("Run which chain? (number, name or path; Enter to cancel): ")
        if not answer:
            return
        if answer.isdigit() and 1 <= int(answer) <= len(files):
            path = files[int(answer) - 1]
        else:
            candidate = Path(answer)
            if candidate.is_file():
                path = candidate
            else:
                matches = [file for file in files if file.stem == answer]
                if len(matches) == 1:
                    path = matches[0]
                else:
                    console.say(f"No chain named {answer!r}.")
                    return

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        console.say(f"Could not read chain {path}: {exc}")
        return
    steps = data.get("steps") or []
    if not steps:
        console.say("Chain has no steps.")
        return

    default = _chain_delay(data)
    _notice(console, steps[0].get("start_state") or {})
    console.say(f"Delay between steps: {default:g}s unless a step sets its own")
    if not console.confirm("Start chain?"):
        return
    for remaining in range(5, 0, -1):
        console.say(f"  {remaining}...")
        time.sleep(1)

    for index, step in enumerate(steps, start=1):
        title = step.get("title") or step.get("scribble", "step")
        console.say(f"\nStep {index}/{len(steps)} — {title}")
        workflow = LIBRARY_DIR / step["recording"] / step["workflow"]
        code = replay.replay(workflow)
        if code != 0:
            console.say(f"Chain stopped at step {index} ({title}), exit {code}.")
            return
        if index < len(steps):
            wait = _delay(step, default)
            console.say(f"  settling {wait:g}s before the next step")
            time.sleep(wait)

    console.say(f"\nChain complete: {len(steps)} step(s).")


__all__ = ["CHAINS_DIR", "run", "run_chain"]
