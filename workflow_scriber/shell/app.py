"""The menu loop. Every cycle returns here; nothing runs unpicked."""

from __future__ import annotations

from . import chain_cycle, proposal_cycle, record_cycle, replay_cycle, review_cycle
from .ui import Console

MENU = (
    "Record a flow (declare its steps first)",
    "Replay a scribble",
    "Chain scribbles",
    "Run a scribble chain",
    "Review what an agent proposed",
    "Exit",
)


def main() -> int:
    console = Console()
    console.say("workflow scriber - record, review, replay, chain")
    while True:
        try:
            console.say("")
            choice = console.choose(MENU, "What now? ")
            if choice is None or choice == 5:
                return 0
            if choice == 0:
                flow = record_cycle.run(console)
                if flow is not None:
                    review_cycle.run(console, flow)
            elif choice == 1:
                replay_cycle.run(console)
            elif choice == 2:
                chain_cycle.run(console)
            elif choice == 3:
                chain_cycle.run_chain(console)
            else:
                proposal_cycle.run(console)
        except KeyboardInterrupt:
            console.say("\nStopped.")
            return 130
        except EOFError:
            return 0
        except (RuntimeError, OSError) as exc:
            console.say(f"\nFailed: {exc}")


__all__ = ["main", "MENU"]