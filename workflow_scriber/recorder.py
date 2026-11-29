"""Recorder: turn queued hook events into agent tool calls.

One state machine, one clock. Timestamps come from the hook (``t`` / ``ts``),
not from when the worker dequeues, so double-click detection is not distorted
by recording latency.

A click is resolved against the snapshot captured after the previous click —
the screen state the user was aiming at before this click changes it. After
recording, a new full-tree snapshot is captured and becomes the state memory
for the next click. The mouse button goes in ``args.button`` when not left.
Every position-based click uses ``click_element`` (move, then click); a
double-click upgrades the first record rather than adding a second one.

Context for extraction rides along on each record: the focused element, the
foreground window's element when the hit element belongs to another process,
and the window's named controls when the foreground window changes. Typed
characters are redacted while a password field has focus.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from .discovery import DiscoveryIndex
from .fingerprint import INTERACTIVE_TYPES, candidate_selectors
from .normalize import key_text

DOUBLE_CLICK_S = 0.45
DOUBLE_CLICK_PX = 6

FocusProvider = Callable[[], Optional[Dict[str, Any]]]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _candidate_log(elements: List[Any]) -> List[Dict[str, Any]]:
    """Compact diagnostics for what discovery considered at click time."""
    out = []
    for element in elements[:12]:
        left, top, right, bottom = element.rect
        out.append({
            "control_type": element.control_type,
            "name": element.fingerprint.name,
            "automation_id": element.fingerprint.automation_id,
            "rect": [left, top, right, bottom],
            "area": (right - left) * (bottom - top),
            "depth": element.depth,
            "tier": 0 if element.control_type in INTERACTIVE_TYPES else 1,
        })
    return out


@dataclass
class Record:
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)
    note: str = ""
    ts: str = ""
    point: Optional[Dict[str, int]] = None
    element: Optional[Dict[str, Any]] = None
    window: Optional[Dict[str, Any]] = None
    focus: Optional[Dict[str, Any]] = None
    foreground: Optional[Dict[str, Any]] = None
    visible: Optional[List[Dict[str, Any]]] = None
    redacted: bool = False
    updated: bool = False
    lag_ms: float = 0.0
    diagnostics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class _Pending:
    x: int
    y: int
    button: str
    t: float
    ts: str
    # Captured on mouse-down, before the click changes the UI.
    resolved: bool = False
    element: Optional[Any] = None
    candidates: List[str] = field(default_factory=list)
    foreground: Optional[Dict[str, Any]] = None
    visible: Optional[List[Dict[str, Any]]] = None
    diagnostics: Dict[str, Any] = field(default_factory=dict)


class Recorder:
    def __init__(
        self, index: DiscoveryIndex, focus: Optional[FocusProvider] = None,
    ) -> None:
        self._index = index
        self._focus = focus
        self._pending: Optional[_Pending] = None
        self._last_click: Optional[tuple] = None
        self._last_title: Optional[str] = None
        self._records: List[Record] = []

    # -- events -------------------------------------------------------------

    def on_mouse_down(
        self, x: int, y: int, button: str = "left",
        t: Optional[float] = None, ts: str = "",
        window: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._pending = _Pending(
            x=x, y=y, button=button,
            t=time.monotonic() if t is None else t,
            ts=ts or _now_iso(),
        )
        # Resolve while the screen still shows what the user aimed at. A click
        # can close the window or replace the control before mouse-up arrives.
        if window is not None:
            self._pending.visible = self._window_context(window)
            found = self._index.candidates_at(x, y)
            self._pending.element = found[0] if found else None
            self._pending.candidates = (
                candidate_selectors(self._pending.element.fingerprint)
                if self._pending.element else []
            )
            self._pending.foreground = self._foreground_alternative(
                self._pending, self._pending.element, window,
            )
            if (
                self._pending.element is None
                or self._pending.element.control_type == "DocumentControl"
            ):
                self._pending.diagnostics["candidates"] = _candidate_log(found)
            self._pending.resolved = True

    def on_mouse_up(
        self, x: int, y: int, button: str = "left",
        t: Optional[float] = None, ts: str = "",
        window: Optional[Dict[str, Any]] = None,
    ) -> Record:
        t = time.monotonic() if t is None else t
        pending = self._pending or _Pending(x, y, button, t, ts or _now_iso())
        self._pending = None

        if self._last_click is not None:
            record, first_t, first_x, first_y, first_button = self._last_click
            if (
                pending.button == first_button
                and 0.0 <= pending.t - first_t <= DOUBLE_CLICK_S
                and abs(pending.x - first_x) <= DOUBLE_CLICK_PX
                and abs(pending.y - first_y) <= DOUBLE_CLICK_PX
            ):
                record.args["double_click"] = True
                record.updated = True
                self._last_click = None
                self.capture_state(f"after action {len(self._records)} (double-click upgrade)")
                return record

        record = self._resolve(pending, window)
        self._records.append(record)
        self.capture_state(f"after action {len(self._records)}")
        self._last_click = (
            (record, pending.t, pending.x, pending.y, pending.button)
            if record.tool == "click_element"
            else None
        )
        return record

    def on_key(
        self, name: str, mods: frozenset = frozenset(), ts: str = "",
        window: Optional[Dict[str, Any]] = None,
    ) -> Optional[Record]:
        from .win32_input import _MODIFIER_NAMES, _sendkeys

        if name in _MODIFIER_NAMES:
            return None
        key = _sendkeys(name, frozenset(mods))
        focus = self._focused()
        redacted = bool(focus and focus.get("is_password")) and key_text(key) is not None
        record = Record(
            tool="press_key",
            args={"key": "" if redacted else key},
            note="redacted: typed into a password field" if redacted else "",
            ts=ts or _now_iso(),
            window=window,
            focus=focus,
            redacted=redacted,
        )
        self._records.append(record)
        return record

    def on_scroll(
        self, x: int, y: int, delta: int, horizontal: bool = False,
        ts: str = "", window: Optional[Dict[str, Any]] = None,
    ) -> Record:
        if horizontal:
            direction = "right" if delta > 0 else "left"
        else:
            direction = "up" if delta > 0 else "down"

        element = self._element_at(x, y)
        if element is None:
            record = Record(
                tool="scroll_element",
                args={},
                note="no interactable element under cursor",
                ts=ts or _now_iso(),
                point={"x": x, "y": y},
                window=window,
            )
        else:
            candidates = candidate_selectors(element.fingerprint)
            args = {"direction": direction, "amount": "small"}
            if candidates:
                args["selector"] = candidates[0]
                args["selectors"] = candidates
            record = Record(
                tool="scroll_element",
                args=args,
                ts=ts or _now_iso(),
                point={"x": x, "y": y},
                element=element.fingerprint.to_dict(),
                window=window,
            )
        self._records.append(record)
        return record

    # -- records ------------------------------------------------------------

    def capture_state(self, label: str = "") -> None:
        """Save the post-click UIA trees as the state for the next click."""
        try:
            self._index.capture(label)
        except Exception:  # noqa: BLE001 - recording must survive UIA failures
            pass

    def _focused(self) -> Optional[Dict[str, Any]]:
        if self._focus is None:
            return None
        try:
            return self._focus()
        except Exception:  # noqa: BLE001 - UIA can fail on any call
            return None

    def _element_at(self, x: int, y: int):
        return self._index.find_at(x, y)

    def _window_context(
        self, window: Optional[Dict[str, Any]]
    ) -> Optional[List[Dict[str, Any]]]:
        """Named controls of the foreground window, once per window change."""
        title = (window or {}).get("title") or ""
        if not title or title == self._last_title:
            return None
        self._last_title = title
        return self._index.visible(title) or None

    def _foreground_alternative(
        self, pending: _Pending, element, window: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """The foreground window's element under the cursor, when the hit is not."""
        pid = (window or {}).get("pid") or 0
        if element is None or not pid or not element.fingerprint.pid:
            return None
        if element.fingerprint.pid == pid:
            return None
        alternative = self._index.find_at(pending.x, pending.y, pid=pid)
        if alternative is None:
            return None
        selectors = candidate_selectors(alternative.fingerprint)
        if not selectors:
            return None
        return {"element": alternative.fingerprint.to_dict(), "selectors": selectors}

    def _resolve(
        self, pending: _Pending, window: Optional[Dict[str, Any]]
    ) -> Record:
        if pending.resolved:
            visible = pending.visible
            element = pending.element
            candidates = pending.candidates
            foreground = pending.foreground
        else:
            visible = self._window_context(window)
            element = self._element_at(pending.x, pending.y)
            candidates = candidate_selectors(element.fingerprint) if element else []
            foreground = self._foreground_alternative(pending, element, window)
        base = dict(
            ts=pending.ts or _now_iso(),
            point={"x": pending.x, "y": pending.y},
            element=element.fingerprint.to_dict() if element else None,
            window=window,
            focus=self._focused(),
            foreground=foreground,
            visible=visible,
        )

        args: Dict[str, Any] = {"double_click": False}
        if pending.button != "left":
            args["button"] = pending.button
        if candidates:
            args["selector"] = candidates[0]
            args["selectors"] = candidates
        return Record(
            tool="click_element",
            args=args,
            note="" if candidates else "no interactable element under cursor",
            lag_ms=round((time.monotonic() - pending.t) * 1000, 1),
            diagnostics=pending.diagnostics,
            **base,
        )

    @property
    def records(self) -> List[Record]:
        return self._records

    def flush(self) -> List[Record]:
        out, self._records = self._records, []
        return out


__all__ = ["Record", "Recorder"]
