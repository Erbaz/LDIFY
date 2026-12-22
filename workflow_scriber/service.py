"""The scribble library as the gui agent sees it: two tools and nothing else.

``get_scribbles_and_chains`` says what exists - a name, what it does, and the state it needs to
start from. ``call_scribble_or_chain`` runs one and says what happened - every step, whether the
element it landed on was the one recorded, and the state the screen was actually left in.

Selectors, action lists and recorded transcripts stay in the library files. The agent is told the
shape of the library, not its mechanics, so a bigger library costs its context a line per
scribble. Whether a run did what the task needed is the agent's call to make, which is why the
measured end state is returned rather than a bare success code.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.tools import tool

from . import run
from .extract import LIBRARY_DIR
from .shell import catalog

#: What the agent is told to do with every report, so a run is confirmed and not assumed.
CONFIRM = (
    "A `differs:` line means the screen is not where the routine was recorded to leave it, "
    "even when every step above says ok: treat such a run as unfinished, inspect with "
    "get_interactable_elements and do the rest with the UIA tools. With none, compare the "
    "measured state with what the task needed before continuing."
)


def _scribbles() -> List[catalog.Scribble]:
    """The approved library, read fresh on every call."""
    return catalog.scribbles(LIBRARY_DIR)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _scribble_line(entry: catalog.Scribble) -> List[str]:
    return [
        f"- {entry.id}  (from {entry.recording}, {_plural(entry.actions, 'action')})",
        f"    does: {entry.description or entry.title}",
        f"    needs: {entry.requires or 'no prerequisite recorded - check the state yourself'}",
    ]


def _chain_names(path) -> List[str]:
    steps = run.read_json(path).get("steps") or []
    return [str(step.get("title") or step.get("scribble") or "?") for step in steps]


def _chain_prerequisite(path) -> str:
    steps = run.read_json(path).get("steps") or []
    if not steps:
        return "no steps recorded"
    first = steps[0].get("start_state") or {}
    return str(first.get("summary") or "").strip() or "the first scribble's prerequisite"


def _chains_lines() -> List[str]:
    files = run.chains()
    if not files:
        return []
    lines = ["", "CHAINS - ordered scribbles that run one after another:"]
    for path in files:
        name = run.label(path)
        titles = _chain_names(path)
        lines.append(f"- {name}: {' -> '.join(titles) if titles else 'empty'}")
        lines.append(f"    needs: {_chain_prerequisite(path)}")
    return lines


def describe() -> str:
    """The library as descriptions and prerequisites: what the agent is allowed to decide from."""
    entries = catalog.scribbles(LIBRARY_DIR)
    if not entries and not run.chains():
        return (
            "The library holds no scribbles or chains yet. Do the task with the UIA tools; the "
            "scriber turns runs like this into callable scribbles afterwards."
        )

    lines = [f"SCRIBBLES - {len(entries)} callable sequence(s) of recorded actions:"]
    for entry in entries:
        lines.extend(_scribble_line(entry))
    lines.extend(_chains_lines())
    lines.append("")
    lines.append(
        "A routine replays the recorded actions with the recorded values, so run one only when "
        "its needs hold on screen and its end state is the task's goal. A different page, file "
        "or account than the recording entered means the shorter scribble, not the chain."
    )
    lines.append("Run one with call_scribble_or_chain(name).")
    return "\n".join(lines)


def _action_line(step: Dict[str, Any], at: str = "") -> str:
    tried = step.get("tried") or []
    total = step.get("attempts") or len(tried)
    if step.get("ok"):
        backed = (
            "recorded element confirmed" if step.get("checked")
            else "not confirmed, nothing recorded to compare against"
        )
        return (
            f"  [{at}{step.get('n')}] {step.get('tool')} ok, candidate {len(tried)} of {total}"
            f" ({backed}): {step.get('output')}"
        )
    lost = "; ".join(f"{item.get('selector')!r} {item.get('outcome')}" for item in tried)
    return (
        f"  [{at}{step.get('n')}] {step.get('tool')} FAILED after {len(tried)} of {total} "
        f"candidate(s) - {lost or 'none was usable'}"
    )


def _state_line(state: Optional[Dict[str, Any]]) -> str:
    if not state:
        return "  end state NOT measured: the desktop could not be read after the run."
    focus = (state.get("focus") or {}).get("name", "") or "nothing focused"
    windows = ", ".join(
        str(window.get("name", "")) for window in (state.get("windows") or [])[:5]
        if window.get("name")
    )
    return (
        f"  measured end state: focus {focus!r}; windows: {windows or 'none named'}; "
        f"{len(state.get('elements') or [])} identifiable element(s)."
    )


def _check_lines(report: Dict[str, Any]) -> List[str]:
    """What the routine said it ends with, and how the screen the run left differs from it.

    Only a chain run carries the comparison; a lone scribble is reported as replay saw it.
    """
    if "diff" not in report:
        return []
    summary = str((report.get("expected") or {}).get("summary") or "").strip()
    lines = [f"  end state the routine recorded: {summary or '(none recorded for this step)'}"]
    diff = report.get("diff") or []
    lines += [f"  differs: {line}" for line in diff]
    if not diff:
        lines.append("  the screen holds every window, focused control and element it recorded.")
    return lines


def _report(target: str, kind: str, report: Dict[str, Any]) -> str:
    """The run as the agent needs it: each step, then the state the screen was left in."""
    if kind == "scribble":
        steps = report.get("steps") or []
        lines = [f"RAN {target} (scribble, {_plural(len(steps), 'action')})."]
        lines.extend(_action_line(step) for step in steps)
    else:
        done = report.get("steps") or []
        total = report.get("total", len(done))
        lines = [
            f"RAN {target} (chain, {len(done)} of {_plural(total, 'step')} attempted)."
        ]
        for entry in done:
            outcome = "ok" if entry["result"].get("ok") else "FAILED"
            lines.append(f"  step {entry['n']}: {entry['title']} - {outcome}")
            lines.extend(
                _action_line(step, at=f"step {entry['n']}/")
                for step in entry["result"].get("steps") or []
            )
    if report.get("ok"):
        lines.append("  every action called its tool and reported success.")
    else:
        lines.append(f"  stopped: {report.get('reason')}")
    lines.append(_state_line(report.get("end_state")))
    lines.extend(_check_lines(report))
    lines.append(CONFIRM)
    return "\n".join(lines)


def _find_scribble(name: str) -> Optional[catalog.Scribble]:
    wanted = name.lower()
    for entry in _scribbles():
        if entry.id.lower() == wanted or f"{entry.recording}/{entry.id}".lower() == wanted:
            return entry
    return None


def call(name: str) -> str:
    """Run a scribble or a chain by name and report what it did."""
    wanted = (name or "").strip().strip("/")
    if not wanted:
        return (
            "Nothing to run: pass a scribble or chain name from get_scribbles_and_chains."
        )

    entry = _find_scribble(wanted)
    if entry is not None:
        return _report(entry.id, "scribble", run.run_scribble(entry.path))

    path = run.chain_file(wanted)
    if path is not None:
        report = run.run_chain(path)
        return _report(report["name"], "chain", report)

    known = [item.id for item in _scribbles()] + [run.label(file) for file in run.chains()]
    listed = ", ".join(known[:20]) if known else "the library is empty"
    return f"No scribble or chain is called {wanted!r}. Available: {listed}."


@tool
def get_scribbles_and_chains() -> str:
    """List the recorded desktop routines this machine can already perform.

    Returns each scribble and chain with what it does and the initial state it needs. Call it
    before planning a task: a scribble is a sequence of UI actions that has been replayed and
    verified, so it is faster and steadier than finding those controls again.
    """
    return describe()


@tool
def call_scribble_or_chain(name: str) -> str:
    """Run a recorded scribble or chain by name and report what happened, step by step.

    The report ends with the state the screen was actually left in, measured after the run.
    Confirm that state against what the task needs before building on it; if it does not match,
    the chain broke and the remaining work is yours to do with the UIA tools.
    """
    return call(name)


TOOLS = [get_scribbles_and_chains, call_scribble_or_chain]

__all__ = ["CONFIRM", "TOOLS", "call", "describe"]
