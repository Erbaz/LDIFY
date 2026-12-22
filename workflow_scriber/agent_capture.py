"""The gui agent's own run, recorded as a flow file the scriber can extract from.

Attach ``AgentRunRecorder`` to ``gui_agent``'s callback list and it sees every tool call the agent
makes. Where the human watcher resolves a pointer against a hook, this has only what the agent asked
for, so the identity work happens the other way round: a full snapshot is captured on
``on_tool_start`` - before the tool runs, so it shows the screen the action was aimed at - the
selector the agent used is matched against that snapshot, and a second snapshot on ``on_tool_end``
becomes the action's ``state_after``. Two tree walks per action is the slowdown the integration plan
bought deliberately; it is what makes the recorded journey replayable and the end state measurable.

Records are written in the vocabulary ``normalize`` and ``replay`` already speak, so extraction needs
no new case. A call into the scribble library is one action tagged ``source: "replay"``: its inner
verbs belong to a scribble that already exists, and re-scribbling them would only duplicate it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from langchain_core.callbacks import BaseCallbackHandler

from . import RECORDED_FLOWS_DIR
from .discovery import DiscoveryIndex
from .identity import candidates_from_record, identity_of
from .recorder import Record
from .state import focused_element, state_summary
from .watcher import _foreground, _iso, _with_process, _write_session

#: The verbs worth a state pair. Reading tools are the agent looking, not acting.
ACTION_TOOLS = ("click_element", "type_text", "press_key", "scroll_element")
LIBRARY_TOOL = "call_scribble_or_chain"

#: What each verb keeps from the agent's tool arguments; selectors are handled separately.
_ARGS_KEYS = {
    "click_element": ("double_click", "button"),
    "scroll_element": ("direction", "amount"),
    "type_text": ("text",),
    "press_key": ("key",),
}
#: ``locator.parse_selector`` keys, translated to the attributes a snapshot carries.
_CRITERIA = {"Name": "name", "ClassName": "class_name", "AutomationId": "automation_id"}


def _reported(output: Any) -> str:
    """The tool's own first line, e.g. ``Clicked element: name:Send``; the rest is a screen dump."""
    lines = str(getattr(output, "content", output)).strip().splitlines()
    return lines[0][:160] if lines else ""


def _arguments(input_str: Any, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """The tool's arguments, in whichever shape this langchain hands the input over."""
    for value in (kwargs.get("inputs"), input_str):
        if isinstance(value, dict):
            return value
    if isinstance(input_str, str):
        try:
            parsed = json.loads(input_str)
        except ValueError:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def _criterion(element: Any, prop: str) -> str:
    if prop == "control_type":
        return str(element.control_type or "")
    return str(getattr(element.fingerprint, prop, "") or "").strip()


class AgentRunRecorder(BaseCallbackHandler):
    """Turns one agent run into a recorded flow: actions, and the screen around each of them."""

    def __init__(
        self, out: Optional[Path] = None, index: Any = None, task: str = "",
        max_depth: int = 5,
    ) -> None:
        started = datetime.now()
        self.out = Path(out) if out else RECORDED_FLOWS_DIR / f"agent_{started:%Y%m%d_%H%M%S}.json"
        self.index = index or DiscoveryIndex(max_depth=max_depth)
        self.task = task
        self.session_id = "a_" + started.strftime("%Y%m%d_%H%M%S")
        self.started = _iso()
        self.records: List[Record] = []
        self.captures = 0
        self._pending: Optional[Record] = None
        self._library_calls = 0

    # -- callbacks ----------------------------------------------------------

    def on_tool_start(self, serialized, input_str, **kwargs) -> None:
        name = (serialized or {}).get("name", "") if isinstance(serialized, dict) else ""
        args = _arguments(input_str, kwargs)
        if name == LIBRARY_TOOL:
            self._library_calls += 1
            self._record_library_call(name, args)
            return
        if name not in ACTION_TOOLS or self._library_calls:
            return
        try:
            self._begin(name, args)
        except Exception:  # noqa: BLE001 - a failed capture must not stop the agent
            self._pending = None

    def on_tool_end(self, output, **kwargs) -> None:
        if self._pending is None:
            if kwargs.get("name") == LIBRARY_TOOL:
                self._library_calls = max(0, self._library_calls - 1)
            return
        record, self._pending = self._pending, None
        record.result = _reported(output)
        try:
            self._capture()
            record.state_after = state_summary(self.index)
        except Exception:  # noqa: BLE001 - the action already happened; keep the record anyway
            record.note = (record.note + "; after-state not captured").lstrip("; ")
        self.records.append(record)

    # -- records ------------------------------------------------------------

    def _record_library_call(self, name: str, args: Dict[str, Any]) -> None:
        """The library ran this segment, so extraction must not offer it back as a new scribble."""
        self.records.append(Record(
            tool=name, args={"name": str(args.get("name", "")).strip()},
            note="the library ran this, not the agent", ts=_iso(), source="replay",
        ))

    def _begin(self, name: str, args: Dict[str, Any]) -> None:
        self._capture()
        before = state_summary(self.index)
        selector = str(args.get("selector", "") or "")
        element = self._resolve(selector) if selector else None
        identity = identity_of(element, self.index.elements) if element else None
        recorded = {
            key: args[key] for key in _ARGS_KEYS.get(name, ())
            if args.get(key) not in (None, "")
        }
        if selector:
            recorded["selector"] = selector
            # The agent's own selector is the one known to reach the element right now, so it
            # leads the ladder; the recorded identity supplies the fallbacks replay prefers.
            ladder = [selector] + (
                candidates_from_record(self._element_dict(element), identity)
                if element is not None else []
            )
            recorded["selectors"] = list(dict.fromkeys(ladder))
        self._pending = Record(
            tool=name, args=recorded, ts=_iso(),
            element=self._element_dict(element), window=_with_process(_foreground()),
            focus=focused_element(), state_before=before, identity=identity or None,
        )

    def _resolve(self, selector: str) -> Optional[Any]:
        """The snapshot element the agent's selector reached, so its identity is recorded."""
        from gui_agent.windows.uia.locator import parse_selector

        try:
            criteria = parse_selector(selector)
        except Exception:  # noqa: BLE001 - an unreadable selector simply records nothing
            return None
        wanted = {
            prop: str(value).strip()
            for key, prop in _CRITERIA.items()
            if (value := criteria.get(key)) is not None and str(value).strip()
        }
        matches = [
            element for element in self.index.elements
            if all(_criterion(element, prop) == value for prop, value in wanted.items())
        ]
        if not matches:
            return None
        index = criteria.get("index")
        if index is not None:
            try:
                return matches[int(index)]
            except (TypeError, ValueError, IndexError):
                return None
        return matches[0]

    def _element_dict(self, element: Any) -> Optional[Dict[str, Any]]:
        if element is None:
            return None
        fingerprint = getattr(element, "fingerprint", element)
        to_dict = getattr(fingerprint, "to_dict", None)
        return to_dict() if callable(to_dict) else dict(fingerprint)

    def _capture(self) -> None:
        self.index.capture("agent action")
        self.captures += 1

    # -- writing ------------------------------------------------------------

    def finish(self) -> Optional[Path]:
        """Write the journey next to the human recordings; None when nothing was acted on."""
        replayed = sum(1 for record in self.records if record.source == "replay")
        if not self.records:
            return None
        _write_session(self.records, self.out, self.session_id, self.started, extra={
            "source": "agent", "task": self.task, "library_calls": replayed,
        })
        return self.out


__all__ = ["ACTION_TOOLS", "AgentRunRecorder", "LIBRARY_TOOL"]
