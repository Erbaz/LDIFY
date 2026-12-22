"""Run a scribble or a chain for a caller that needs to know what actually happened.

``replay.run_flow`` reports one flow: every candidate tried, whether a recorded identity backed
the winner, and the state the screen was left in. This module adds the concerns of a chain: which
workflow file a step refers to, how long to let the previous step settle, and where the run
stopped.

Nothing here asks a human anything and nothing here prints unless the caller hands over an
``emit``. ``workflow_scriber.shell.chain_cycle`` is the interactive runner;
``workflow_scriber.service`` is the one a gui agent calls.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import replay
from .extract import CHAINS_DIR, LIBRARY_DIR
from .schema import DEFAULT_STEP_DELAY
from .state import measure, state_diff


def chain_delay(data: Dict[str, Any]) -> float:
    """What the chain as a whole waits between steps, for steps that do not say otherwise."""
    value = (data.get("chain") or {}).get("step_delay", DEFAULT_STEP_DELAY)
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return DEFAULT_STEP_DELAY


def step_delay(step: Dict[str, Any], default: float) -> float:
    """The settle time this step was recorded as needing before the next one runs."""
    try:
        value = step.get("delay_s")
        return default if value is None else max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def chain_file(name_or_path: str) -> Optional[Path]:
    """A saved chain by path, by file name, or by the name written in it."""
    candidate = Path(name_or_path)
    if candidate.is_file():
        return candidate
    if candidate.suffix != ".json":
        direct = CHAINS_DIR / f"{name_or_path}.json"
        if direct.is_file():
            return direct
    named = [
        path for path in chains()
        if path.stem == name_or_path
        or (read_json(path).get("chain") or {}).get("name") == name_or_path
    ]
    return named[0] if len(named) == 1 else None


def label(path: Path) -> str:
    """What a chain is called: the name written in it, or its file name."""
    return str((read_json(path).get("chain") or {}).get("name") or path.stem)


def chains() -> List[Path]:
    if not CHAINS_DIR.is_dir():
        return []
    return sorted(path for path in CHAINS_DIR.glob("*.json") if path.is_file())


def run_scribble(workflow: Path) -> Dict[str, Any]:
    """Run one scribble workflow and report it as the caller's single step."""
    result = replay.run_flow(workflow)
    result["kind"] = "scribble"
    result["name"] = _workflow_name(workflow)
    return result


def run_chain(
    path: Path,
    on_step: Optional[Callable[[Dict[str, Any], int, int], None]] = None,
    on_settle: Optional[Callable[[float], None]] = None,
    settle: bool = True,
) -> Dict[str, Any]:
    """Run every step of a chain in file order, stopping at the first that fails.

    ``on_step`` is called before each step with the step, its index and the total, which is how
    the interactive runner prints what it is about to do. ``on_settle`` hears each wait before it
    happens; ``settle`` False skips the waits altogether.

    Whatever the outcome, the report ends with ``end_state`` measured from the live screen,
    ``expected`` (the end state the chain recorded for the step that was attempted last) and
    ``diff`` - the facts about how the two differ.
    """
    data = read_json(path)
    steps = data.get("steps") or []
    default = chain_delay(data)
    name = label(path)
    report: Dict[str, Any] = {
        "kind": "chain", "name": name, "file": str(path), "ok": False, "steps": [],
        "total": len(steps), "stopped_at": None, "reason": "", "end_state": None,
        "expected": {}, "diff": [], "flow_log": [],
    }
    if not steps:
        report["reason"] = "the chain has no steps"
        return report

    for index, step in enumerate(steps, start=1):
        report["expected"] = step.get("end_state") or {}
        if on_step:
            on_step(step, index, len(steps))
        workflow = LIBRARY_DIR / step.get("recording", "") / step.get("workflow", "")
        if not workflow.is_file():
            report["stopped_at"] = index
            report["reason"] = f"step {index} workflow is missing: {workflow}"
            return _checked(report)
        result = replay.run_flow(workflow)
        report["steps"].append({
            "n": index,
            "scribble": step.get("scribble", ""),
            "title": step.get("title") or step.get("scribble", workflow.stem),
            "result": result,
        })
        report["flow_log"].extend(result["log"])
        if not result["ok"]:
            report["stopped_at"] = index
            report["reason"] = f"step {index} ({report['steps'][-1]['title']}): {result['reason']}"
            return _checked(report)
        if index < len(steps):
            wait = step_delay(step, default)
            if on_settle:
                on_settle(wait)
            if settle:
                time.sleep(wait)

    # The last step's settle belongs before the comparison, not after it: a page still loading
    # reads as a screen that does not match, which is the opposite of what the caller needs.
    wait = step_delay(steps[-1], default)
    if on_settle:
        on_settle(wait)
    if settle and wait:
        time.sleep(wait)
    report["ok"] = True
    return _checked(report)


def _checked(report: Dict[str, Any]) -> Dict[str, Any]:
    """Measure the screen and record how far it is from the last step's claimed end state.

    ``end_state`` is this live capture, so the field keeps one meaning: what the desktop held
    when the chain finished. The comparison is fact-only by design - whether a difference
    matters is for the caller to say.
    """
    try:
        report["end_state"] = measure()
    except Exception:  # noqa: BLE001 - a desktop too busy to read must not lose what the run did
        report["diff"] = ["the end state could not be measured"]
        return report
    report["diff"] = state_diff(report["expected"], report["end_state"])
    return report


def _workflow_name(workflow: Path) -> str:
    """The id a scribble workflow carries, falling back to its file name."""
    meta = read_json(workflow).get("workflow")
    if isinstance(meta, dict) and meta.get("id"):
        return str(meta["id"])
    return workflow.stem


__all__ = [
    "chain_delay", "chain_file", "chains", "label", "read_json", "run_chain", "run_scribble",
    "step_delay",
]
