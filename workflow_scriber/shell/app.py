"""The menu loop. Every cycle returns here; nothing runs unpicked."""

from __future__ import annotations

from . import record_cycle, replay_cycle, review_cycle
from .ui import Console

MENU = ("Record a flow (watcher)", "Replay a scribble", "Exit")


def main() -> int:
    console = Console()
    console.say("workflow scriber - record, review, replay")
    while True:
        try:
            console.say("")
            choice = console.choose(MENU, "What now? ")
            if choice is None or choice == 2:
                return 0
            if choice == 0:
                flow = record_cycle.run(console)
                if flow is not None:
                    review_cycle.run(console, flow)
            else:
                replay_cycle.run(console)
        except KeyboardInterrupt:
            console.say("\nStopped.")
            return 130
        except EOFError:
            return 0
        except (RuntimeError, OSError) as exc:
            console.say(f"\nFailed: {exc}")


__all__ = ["main", "MENU"]