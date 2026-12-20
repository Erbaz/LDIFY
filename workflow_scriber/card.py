"""The card the extraction model is shown about one recording.

This is the model's entire evidence, so anything that has to influence its
decisions - which property identifies an element, which action cannot be
replayed - has to survive the compaction done here.
"""

from __future__ import annotations

from typing import Any, Dict, List


def _compact_visible(visible: List[Dict[str, Any]]) -> List[str]:
    out = []
    for item in visible:
        control = str(item.get("control_type", "")).removesuffix("Control")
        out.append(f'{item.get("name", "")} [{control}]')
    return out


def context_card(normalized: Dict[str, Any]) -> Dict[str, Any]:
    """What the LLM sees: compact per-action facts, empty fields dropped.

    ``declared`` passes through untouched: the steps a user planned before recording are the
    one piece of evidence that cannot be recovered from the transcript.
    """
    actions = []
    for action in normalized["actions"]:
        item = {
            key: value for key, value in action.items()
            if key not in ("replayable", "visible")
            and value not in (None, False, "", [], {}, 0.0)
        }
        if action["visible"]:
            item["visible"] = _compact_visible(action["visible"])
        if action.get("state_before"):
            item["state_before"] = action["state_before"]
        if action.get("state_after"):
            item["state_after"] = action["state_after"]
        if not action["replayable"]:
            item["replayable"] = False
        actions.append(item)
    session = normalized["session"]
    return {
        "recording": {"id": session.get("id", ""), "started": session.get("started", "")},
        "actions": actions,
        "typing_spans": [
            {key: value for key, value in span.items() if value is not None}
            for span in normalized["typing_spans"]
        ],
        "declared": normalized.get("declared") or [],
    }


__all__ = ["context_card"]
