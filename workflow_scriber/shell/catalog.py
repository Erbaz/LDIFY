"""Read-only view of the library: the scribbles that survived approval.

A scribble is listed only when ``scribbles.json`` still names it and its workflow
file exists, so approval and this listing cannot disagree.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from ..extract import LIBRARY_DIR


@dataclass(frozen=True)
class Scribble:
    recording: str
    id: str
    title: str
    description: str
    actions: int
    path: Path
    requires: str = ""
    start_state: Dict[str, Any] = field(default_factory=dict)
    end_state: Dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.recording}/{self.id} - {self.title} [{self.actions} actions]"


def _read(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _text(value: Any, fallback: str) -> str:
    """Use a workflow metadata string, falling back to the bundle value."""
    return value if isinstance(value, str) else fallback


def scribbles(library: Path = LIBRARY_DIR) -> List[Scribble]:
    """Every approved scribble, by recording then in extraction order.

    The workflow file is authoritative for title, description and prerequisite;
    bundles written before the metadata existed still supply a fallback.
    """
    if not library.is_dir():
        return []
    out: List[Scribble] = []
    for rec_dir in sorted(path for path in library.iterdir() if path.is_dir()):
        for item in _read(rec_dir / "scribbles.json").get("scribbles") or []:
            if not isinstance(item, dict) or "workflow" not in item:
                continue
            path = rec_dir / item["workflow"]
            if not path.is_file():
                continue
            meta = _read(path).get("workflow")
            if not isinstance(meta, dict):
                meta = {}
            out.append(Scribble(
                recording=rec_dir.name,
                id=_text(meta.get("id"), item.get("id", path.stem)),
                title=_text(meta.get("title"), item.get("title", path.stem)),
                description=_text(meta.get("description"), item.get("description", "")),
                actions=len(item.get("actions") or []),
                path=path,
                requires=_text(meta.get("prerequisite"), item.get("requires", "")),
                start_state=meta.get("start_state") or {},
                end_state=meta.get("end_state") or {},
            ))
    return out


def notes(rec_dir: Path) -> Dict[str, Dict[str, str]]:
    """The judge's last word on each scribble, keyed by id. Empty when absent."""
    data = _read(rec_dir / "evaluation.json")
    return {
        item["id"]: item
        for item in data.get("scribbles") or []
        if isinstance(item, dict) and "id" in item
    }


__all__ = ["Scribble", "scribbles", "notes"]