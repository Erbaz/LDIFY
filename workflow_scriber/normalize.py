"""Deterministic preprocessing of a raw flow for candidate extraction.

A pure function of the recorded JSON: no LLM, no UIA. Every later stage refers
to actions by their recorded ``n``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from .fingerprint import MAX_NAME_LEN

REPLAYABLE_TOOLS = frozenset({
    "click_element", "mouse_click", "press_key", "scroll_element", "type_text",
})
SELECTOR_TOOLS = frozenset({"click_element", "scroll_element", "type_text"})

#: SendKeys syntax characters; a bare one is not literal text.
_SENDKEYS_SYNTAX = frozenset("+^%~(){}[]")

#: What the recorder's shift prefix produces on a US layout. ``+;`` is how it writes the
#: colon in a URL, so a typing run only stays together if these resolve to characters.
_SHIFTED_PUNCT = {
    "`": "~", "1": "!", "2": "@", "3": "#", "4": "$", "5": "%", "6": "^",
    "7": "&", "8": "*", "9": "(", "0": ")", "-": "_", "=": "+", "[": "{",
    "]": "}", "\\": "|", ";": ":", "'": '"', ",": "<", ".": ">", "/": "?",
}

BACKSPACE = "{BACKSPACE}"

_IDENTITY_KEYS = ("control_type", "name", "automation_id", "class_name")


def key_text(key: str) -> Optional[str]:
    """The literal text a recorded ``press_key`` types, or None for a command key."""
    if key == "{SPACE}":
        return " "
    if len(key) == 1 and key not in _SENDKEYS_SYNTAX:
        return key
    if len(key) == 2 and key[0] == "+":
        base = key[1]
        return base.upper() if base.isalpha() else _SHIFTED_PUNCT.get(base)
    return None


def _identity(element: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    if not element:
        return None
    out = {
        key: str(element[key])[:MAX_NAME_LEN]
        for key in _IDENTITY_KEYS
        if element.get(key)
    }
    return out or None


def _parse_ts(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _has_selector(args: Dict[str, Any]) -> bool:
    return bool(args.get("selector") or args.get("selectors"))


def _normalize_action(index: int, action: Dict[str, Any]) -> Dict[str, Any]:
    tool = action.get("tool", "")
    args = action.get("args") or {}
    element = action.get("element") or {}
    window = action.get("window") or {}
    foreground = (action.get("foreground") or {}).get("element")

    item: Dict[str, Any] = {"n": action.get("n", index + 1), "tool": tool}
    if tool == "press_key":
        item["key"] = args.get("key", "")
        text = key_text(item["key"])
        if text is not None:
            item["text"] = text
    if tool == "type_text":
        item["text"] = str(args.get("text", ""))
    if tool == "scroll_element":
        item["direction"] = args.get("direction", "")
    if tool in ("click_element", "mouse_click"):
        item["button"] = args.get("button", "left")
    item["double_click"] = bool(args.get("double_click"))

    item["target"] = _identity(element)
    #: What the captured tree said about this element when it was clicked: which
    #: of its attributes matched only it and which matched a row of them.
    identity = action.get("identity")
    if identity:
        item["selector"] = args.get("selector", "")
        if identity.get("shared"):
            #: The recorded selector is ambiguous, so the LLM chooses a property
            #: to identify by. It needs the full recorded values, not the
            #: display-truncated ones in ``target``.
            identity = {
                **identity,
                "values": {
                    prop: str(element[prop]).strip()
                    for prop in _IDENTITY_KEYS[1:]
                    if element.get(prop)
                },
            }
        item["identity"] = identity
    item["window"] = (
        {"process": window.get("process", ""), "title": window.get("title", "")}
        if window else None
    )
    element_pid = element.get("pid") or 0
    window_pid = window.get("pid") or 0
    item["identity_conflict"] = bool(
        element_pid and window_pid and element_pid != window_pid
    )
    item["foreground_target"] = _identity(foreground)
    item["focus"] = _identity(action.get("focus"))
    item["visible"] = action.get("visible") or []
    #: What the tool itself said about the action, first line only. An agent-run recording has
    #: this; a human one does not, and there the pointer moving is the evidence.
    result = str(action.get("result", "")).strip()
    if result:
        item["result"] = result
    item["replayable"] = (
        tool in REPLAYABLE_TOOLS
        and (tool not in SELECTOR_TOOLS or _has_selector(args))
    )
    return item


def same_control(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> bool:
    """Same focused control, ignoring Name: an edit's Name is its current text."""
    if a is None or b is None:
        return a is b
    return all(a.get(k) == b.get(k) for k in ("control_type", "automation_id", "class_name"))


def _value(action: Dict[str, Any], key: str) -> str:
    """One field of an action, whether it is a recorded action or a normalized one."""
    return str(action.get(key) or (action.get("args") or {}).get(key) or "")


def _typed(action: Dict[str, Any]) -> Optional[str]:
    """The edit one action makes to a field: its text, or "" for a backspace."""
    tool = action.get("tool")
    if tool == "type_text":
        return _value(action, "text") or None
    if tool != "press_key":
        return None
    key = _value(action, "key")
    if key == BACKSPACE:
        return ""
    return key_text(key)


def typed_text(actions: List[Dict[str, Any]]) -> Optional[str]:
    """What one control is left holding after these keystrokes, or None if not a run.

    A key that moves focus or fires a command ends the run: it is the step's meaning, and
    absorbing it into a typed value would lose what the user was doing.
    """
    out = ""
    for i, action in enumerate(actions):
        edit = _typed(action)
        if edit is None:
            return None
        if i and not same_control(actions[0].get("focus"), action.get("focus")):
            return None
        out = out[:-1] if edit == "" else out + edit
    return out or None


def typing_spans(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Runs of editing one control received, with the text left behind.

    A backspace joins the run it corrects instead of breaking it, so ``text`` is what the
    field holds when the run is over. The model reads these to write one typed value
    where the recording has a keystroke per character.
    """
    spans: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    out = ""
    for action in actions:
        edit = _typed(action)
        if edit is None:
            current = None
            continue
        focus = action.get("focus")
        if current is not None and not same_control(current["focus"], focus):
            current = None
        if current is None:
            current = {"actions": [], "focus": focus, "edits": 0}
            spans.append(current)
            out = ""
        current["actions"].append(action["n"])
        if edit == "":
            current["edits"] += 1
            out = out[:-1]
        else:
            out += edit
        current["text"] = out
    return [
        {key: value for key, value in span.items() if value}
        for span in spans if span["text"]
    ]


def declared_steps(values: Any) -> List[Dict[str, Any]]:
    """The steps a user said they intended, numbered from 1 in the order given.

    Accepts plain strings and the ``{n, intent}`` records stored in a flow, so the shell,
    the watcher and an already-written recording all reach the prompt the same way. Blank
    entries are dropped and the numbering redone: a step the model is told about has to be
    answerable, and a gap in the numbers would be indistinguishable from a skipped step.
    """
    out: List[Dict[str, Any]] = []
    for item in values or []:
        intent = item.get("intent") if isinstance(item, dict) else item
        intent = str(intent or "").strip()
        if intent:
            out.append({"n": len(out) + 1, "intent": intent})
    return out


def normalize(flow: Dict[str, Any]) -> Dict[str, Any]:
    raw = flow.get("actions") or []
    actions = [_normalize_action(i, a) for i, a in enumerate(raw)]

    prev_ts: Optional[datetime] = None
    prev_title: Optional[str] = None
    for raw_action, action in zip(raw, actions):
        ts = _parse_ts(raw_action.get("ts", ""))
        action["gap_s"] = (
            round((ts - prev_ts).total_seconds(), 1)
            if ts is not None and prev_ts is not None else 0.0
        )
        if ts is not None:
            prev_ts = ts
        window = action["window"]
        action["window_changed"] = bool(window) and window["title"] != prev_title
        if window:
            prev_title = window["title"]

    for action, following in zip(actions, actions[1:] + [None]):
        after = following["focus"] if following else None
        action["focus_after"] = None if same_control(after, action["focus"]) else after

    session = flow.get("session") or {}
    return {
        "session": session,
        "actions": actions,
        "typing_spans": typing_spans(actions),
        "declared": declared_steps(session.get("declared")),
    }


__all__ = [
    "REPLAYABLE_TOOLS", "SELECTOR_TOOLS", "declared_steps", "key_text", "normalize",
    "typed_text", "typing_spans",
]
