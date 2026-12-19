"""The ``.state.log`` text format: every captured tree, one line per element.

Written after each capture, so the file is the only place the full tree survives
the run. Diagnosis of a wrong click happens here: it shows what state memory
held at the moment the recorder resolved the pointer.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Sequence

from .fingerprint import MAX_NAME_LEN
from .snapshot import DiscoveredElement, SnapshotStats

RULE = "=" * 78


def write_snapshot(
    path: Path, capture_count: int, label: str, stats: SnapshotStats,
    elements: Sequence[DiscoveredElement], focused: Any,
) -> None:
    """Append one capture block. A log that cannot be written must not stop recording."""
    try:
        with path.open("a", encoding="utf-8") as file:
            file.write(RULE + "\n")
            file.write(
                f"{datetime.now(timezone.utc).isoformat()}  "
                f"capture={capture_count}  {label}\n"
            )
            file.write(
                f"count={stats.count} elapsed_ms={stats.elapsed_ms} stats={stats}\n"
            )
            file.write(f"focused={focused}\n")
            file.write("tree (one line per captured element):\n")
            for line in tree_lines(elements):
                file.write(line)
            file.write("\n")
            file.flush()
    except OSError:
        pass


def tree_lines(elements: Sequence[DiscoveredElement]) -> List[str]:
    """The captured elements, grouped by window and indented by depth."""
    out = []
    for element in sorted(
        elements, key=lambda e: (e.window_title, e.depth, e.rect[1], e.rect[0])
    ):
        left, top, right, bottom = element.rect
        out.append(
            f"  {'  ' * max(0, element.depth - 1)}"
            f"{element.control_type} "
            f"name={element.fingerprint.name[:MAX_NAME_LEN]!r} "
            f"id={element.fingerprint.automation_id!r} "
            f"class={element.fingerprint.class_name!r} "
            f"pid={element.fingerprint.pid} "
            f"rect=({left},{top},{right},{bottom}) "
            f"depth={element.depth} "
            f"window={element.window_title!r} "
            f"selector={element.selector!r}\n"
        )
    return out


__all__ = ["tree_lines", "write_snapshot"]
