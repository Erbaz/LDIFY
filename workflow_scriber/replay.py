"""Replay a recorded flow through the real gui_agent tools.

    python -m workflow_scriber.replay myflow.json

Each action carries the selector candidates found when it was recorded
(``args.selectors``); older files derive them from the recorded ``element``.
Candidates put the element the recording identified first, and the properties
chosen at extraction time are recorded in ``args.identify_by``.

A candidate is only tried if it resolves to the element the recording saw: a
selector is matched against the stored ``element`` before anything is clicked,
because an ``AutomationId`` shared by a row of siblings matches the first of
them and a physical click on that still reports success. The first candidate
that both resolves correctly and succeeds is used, and the rest are dropped.
Stops at the first action where every candidate fails. Relative file names
resolve inside ``recorded_flows/``.

The recorded actions are never modified. Once the whole flow succeeds with every
selector action checked, the pruned version is written next to it as
``<name>.replayed.json`` - a pruned copy always means verified - and a scribble
workflow also gets its ``workflow.end_state`` replaced by the screen the run
actually left, since chains are matched from that field.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pythoncom

from gui_agent.windows.tools.uia_tools.click_element import click_element
from gui_agent.windows.tools.uia_tools.mouse_click import mouse_click
from gui_agent.windows.tools.uia_tools.press_key import press_key
from gui_agent.windows.tools.uia_tools.scroll_element import scroll_element
from gui_agent.windows.tools.uia_tools.type_text import type_text
from gui_agent.windows.uia.locator import find_element, get_root

from workflow_scriber import RECORDED_FLOWS_DIR
from workflow_scriber.discovery import DiscoveryIndex
from workflow_scriber.fingerprint import Fingerprint, candidate_selectors
from workflow_scriber.identity import (
    ATTRIBUTES, candidates_from_record, matches, recorded_values,
)
from workflow_scriber.normalize import SELECTOR_TOOLS
from workflow_scriber.state import state_summary

TOOLS = {
    "click_element": click_element,
    "mouse_click": mouse_click,
    "press_key": press_key,
    "scroll_element": scroll_element,
    "type_text": type_text,
}

SUCCESS_PREFIX = {
    "click_element": ("Clicked element:", "Double-clicked element:"),
    "mouse_click": ("Clicked ",),
    "press_key": ("Pressed key:",),
    "scroll_element": ("Scrolled ",),
    "type_text": ("Typed text into:",),
}

DELAY_S = 0.3


def _flow_path(name: str) -> Path:
    path = Path(name)
    if path.is_absolute() or path.parent != Path("."):
        return path
    candidate = RECORDED_FLOWS_DIR / path
    if candidate.exists() or not path.exists():
        return candidate
    return path


def _candidates_from_element(element: Optional[dict]) -> List[str]:
    if not element:
        return []
    return candidate_selectors(Fingerprint(
        control_type=element.get("control_type", ""),
        name=element.get("name", ""),
        automation_id=element.get("automation_id", ""),
        class_name=element.get("class_name", ""),
        rect=(0, 0, 0, 0),
        pid=0,
        is_password=False,
    ))


def _selectors(action: dict, derive: bool) -> List[str]:
    """The selectors to try for one action, best bet first.

    ``derive`` is False for an already-pruned file, whose single selector was
    verified on a previous run and must not be second-guessed.
    """
    args = action.get("args", {})
    primary = args.get("selector")
    recorded = list(args.get("selectors") or ([primary] if primary else []))
    if not derive:
        return recorded or ([primary] if primary else [])
    identity = action.get("identity") or {}
    ranked = (
        candidates_from_record(action.get("element"), identity)
        if identity.get("shared") else []
    )
    if not recorded and not ranked:
        ranked = _candidates_from_element(action.get("element"))
    merged = list(dict.fromkeys(ranked + recorded))
    if primary and primary not in merged:
        merged.append(primary)
    return merged


def _live_attributes(control) -> Dict[str, str]:
    attributes: Dict[str, str] = {}
    for prop, (_, uia) in ATTRIBUTES.items():
        try:
            attributes[uia] = str(getattr(control, uia, "") or "")
        except Exception:  # noqa: BLE001 - a control can vanish between reads
            attributes[uia] = ""
    return attributes


def _reaches(action: dict, selector: Optional[str]) -> Tuple[bool, str]:
    """Whether ``selector`` currently resolves to the element that was recorded.

    This runs before the tool, not after: once the physical click has landed on
    the first of five matching siblings, the wrong Chrome profile is open and no
    report helps. An action with no recorded element, or an element with no
    comparable attribute, has nothing to check and is left alone.
    """
    if selector is None:
        return True, ""
    element = action.get("element") or {}
    if not recorded_values(element):
        return True, ""
    try:
        control = find_element(get_root(), selector)
    except Exception as exc:  # noqa: BLE001 - an unusable selector is a failed candidate
        return False, f"selector cannot be read: {exc}"
    if control is None:
        return False, "nothing on screen answers to it"
    return matches(element, _live_attributes(control))


def _checkable(action: dict, selector: Optional[str]) -> bool:
    """Whether ``_reaches`` had a recorded identity to compare against."""
    return selector is not None and bool(recorded_values(action.get("element")))


def _call(tool, args: dict, selector: Optional[str]) -> dict:
    call = {key: value for key, value in args.items() if key in tool.args}
    if selector is not None:
        call["selector"] = selector
    return call


def _succeeded(name: str, result: str) -> bool:
    first = result.strip().splitlines()[0] if result.strip() else ""
    prefixes = SUCCESS_PREFIX.get(name)
    if prefixes:
        return first.startswith(prefixes)
    return not first.lower().startswith(("error", "failed"))


def _replay_path(flow: Path) -> Path:
    if flow.stem.endswith(".replayed"):
        return flow
    return flow.with_name(f"{flow.stem}.replayed{flow.suffix}")


def _verified_end_state(
    flow: Path, payload: dict, say: Callable[[str], None]
) -> Optional[Dict[str, Any]]:
    """Replace a scribble's described end state with the screen this run left behind.

    `end_state` is what `chainable()` builds chains from, and until now it was the model's
    description of a screen it had not seen since recording. A completed, fully checked run
    is the one moment the real thing is available, so the matchable half becomes a
    measurement. The `summary` sentence stays: it is what a human reads. Returns the measured
    state, or None when there was nothing to measure or write back.
    """
    meta = payload.get("workflow")
    if not isinstance(meta, dict) or not meta.get("id"):
        return None

    index = DiscoveryIndex()
    index.capture(label="post-replay")
    observed = state_summary(index)
    if not (observed["elements"] or observed["windows"]):
        say("End state left as described: the post-run capture found nothing identifiable.")
        return None

    described = meta.get("end_state") if isinstance(meta.get("end_state"), dict) else {}
    meta["end_state"] = {
        "summary": described.get("summary", ""),
        "windows": observed["windows"],
        "focus": observed["focus"],
        "elements": observed["elements"],
        "verified": {
            "run": datetime.now().isoformat(timespec="seconds"),
            "flow": flow.name,
            "actions": len(payload.get("actions") or []),
        },
    }
    flow.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    say(
        f"Verified end state written to {flow}: {len(observed['elements'])} element(s), "
        f"{len(observed['windows'])} window(s), focus "
        f"{(observed['focus'] or {}).get('name', '')!r}."
    )
    return observed


def _write_replay(
    flow: Path, payload: dict, chosen: dict, say: Callable[[str], None]
) -> Path:
    for index, selector in chosen.items():
        args = payload["actions"][index].setdefault("args", {})
        args["selector"] = selector
        args.pop("selectors", None)
    payload.setdefault("session", {})["pruned"] = True

    out = _replay_path(flow)
    out.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    say(f"Replay flow written to {out}")
    return out


def run_flow(
    flow: Path, emit: Optional[Callable[[str], None]] = None
) -> Dict[str, Any]:
    """Call every action of a flow through the real tools and report each step.

    The report is what a caller needs in order to confirm a run rather than trust one: per
    action the candidates tried and why each lost, whether an recorded identity backed the
    winner, and the end state the screen was left in. ``emit`` prints each line as it happens,
    which is what the command line does; without it the lines come back in ``log`` only.
    """
    payload = json.loads(flow.read_text(encoding="utf-8"))
    actions = payload.get("actions", [])
    pruned = bool(payload.get("session", {}).get("pruned"))
    pythoncom.CoInitialize()

    log: List[str] = []
    say = log.append if emit is None else (
        lambda line: (log.append(line), emit(line))
    )
    steps: List[Dict[str, Any]] = []
    chosen: Dict[int, Any] = {}
    unverified: List[Any] = []
    result: Dict[str, Any] = {
        "flow": str(flow), "ok": False, "steps": steps, "log": log,
        "stopped_at": None, "reason": "", "unverified": unverified,
        "end_state": None, "pruned_copy": None,
    }

    say(f"Replaying {len(actions)} actions from {flow}")
    for index, action in enumerate(actions):
        n = action.get("n")
        name = action.get("tool", "")
        args = action.get("args", {})
        tool = TOOLS.get(name)
        if tool is None:
            say(f"[{n}] FAIL unknown tool: {name}")
            result["stopped_at"] = n
            result["reason"] = f"{name} is not a tool this runner can call"
            return result
        if name in SELECTOR_TOOLS:
            attempts = _selectors(action, derive=not pruned)
            if not attempts:
                say(f"[{n}] FAIL {name} has no selector")
                result["stopped_at"] = n
                result["reason"] = f"{name} was recorded without a selector"
                return result
        else:
            attempts = [None]

        step: Dict[str, Any] = {
            "n": n, "tool": name, "ok": False, "selector": None, "checked": None,
            "tried": [], "output": "", "attempts": len(attempts),
        }
        for attempt, selector in enumerate(attempts, start=1):
            reaches, why = _reaches(action, selector)
            if not reaches:
                say(f"[{n}] {name} candidate {attempt}/{len(attempts)} {selector!r} skipped: {why}")
                step["tried"].append({"selector": selector, "outcome": f"skipped: {why}"})
                continue
            call = _call(tool, args, selector)
            outcome = tool.invoke(call)
            first = outcome.strip().splitlines()[0] if outcome.strip() else "(no output)"
            if _succeeded(name, outcome):
                note = ""
                if len(attempts) > 1:
                    note = f"  (candidate {attempt}/{len(attempts)}: {selector})"
                say(f"[{n}] {name}({json.dumps(call, ensure_ascii=False)})  ok: {first}{note}")
                step["tried"].append({"selector": selector, "outcome": "ok"})
                step["output"] = first
                if name in SELECTOR_TOOLS:
                    chosen[index] = selector
                    step["selector"] = selector
                    step["checked"] = _checkable(action, selector)
                    if not step["checked"]:
                        unverified.append(n)
                step["ok"] = True
                break
            say(f"[{n}] {name} candidate {attempt}/{len(attempts)} {selector!r} FAIL: {first}")
            step["tried"].append({"selector": selector, "outcome": f"failed: {first}"})

        steps.append(step)
        if not step["ok"]:
            say(
                f"Stopped at action {n}/{len(actions)}: none of the "
                f"{len(attempts)} candidate(s) for {name} reached the recorded element."
            )
            result["stopped_at"] = n
            result["reason"] = (
                f"action {n} ({name}): none of the {len(attempts)} candidate(s) reached "
                f"the recorded element"
            )
            return result
        time.sleep(DELAY_S)

    say(f"Done. {len(actions)}/{len(actions)} tools called, all succeeded.")
    if unverified:
        say(
            f"No pruned copy written: actions {unverified} reached an element with no "
            f"recorded identity to confirm."
        )
    else:
        result["end_state"] = _verified_end_state(flow, payload, say)
        result["pruned_copy"] = str(_write_replay(flow, payload, chosen, say))
    result["ok"] = True
    return result


def replay(flow: Path) -> int:
    """Run one flow, printing each step; 0 only when every action succeeded."""
    return 0 if run_flow(flow, emit=print)["ok"] else 1


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m workflow_scriber.replay <flow.json>")
        return 2
    flow = _flow_path(argv[0])
    if not flow.exists():
        print(f"Flow not found: {flow}")
        return 2
    return replay(flow)


if __name__ == "__main__":
    sys.exit(main())
