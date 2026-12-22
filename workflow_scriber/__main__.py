"""Command line: ``watch`` (record a flow), ``extract`` (scribbles), ``scribe`` (an agent run).

    python -m workflow_scriber watch                  # recorded_flows/workflow_<stamp>.json
    python -m workflow_scriber watch -o myflow.json   # recorded_flows/myflow.json
    python -m workflow_scriber extract                # newest recording
    python -m workflow_scriber extract myflow.json    # workflow_scriber/library/myflow/
    python -m workflow_scriber scribe                 # newest recording, as a proposal to review

``scribe`` is the post-run half of the gui agent loop run on its own: it takes a recorded agent
journey, proposes scribbles, settles what the library already holds, and leaves the result in the
queue that ``python -m workflow_scriber.shell`` opens. The agent does not have to be the one that
asks. ``python -m workflow_scriber.shell`` runs every step as an interactive loop.
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import RECORDED_FLOWS_DIR
from .flows import flow_path, latest_flow


def cmd_watch(args: argparse.Namespace) -> int:
    from .watcher import watch

    return watch(
        flow_path(args.out),
        max_depth=args.max_depth,
        quiet=args.quiet,
        events=args.events,
    )


def cmd_extract(args: argparse.Namespace) -> int:
    from .extract import extract_file
    from .llm import make_agent
    from .prompt import SYSTEM_PROMPT

    path = flow_path(args.flow) if args.flow else latest_flow()
    if path is None:
        print(f"No recordings in {RECORDED_FLOWS_DIR}. Run watch first.")
        return 1

    agent = make_agent(SYSTEM_PROMPT)
    print(f"Asking {agent.model} for scribbles in {path.name} ...")
    try:
        out_dir, result = extract_file(path, agent.chat, agent.model)
    except ValueError as exc:
        print(f"No scribbles written.\n{exc}")
        return 1

    print(f"Wrote {out_dir}")
    for entry in result.bundle.get("chain") or []:
        step = entry.get("scribble") or f'unobserved: {entry.get("unobserved", "")}'
        print(f"declared {entry['step']}. {entry.get('intent', '')} -> {step}")
    for scribble in result.bundle["scribbles"]:
        print(f"\n{scribble['title']}  [{len(scribble['actions'])} actions]")
        print(f"  {scribble['description']}")
        print(f"  python -m workflow_scriber.replay {out_dir / scribble['workflow']}")
    return 0


def cmd_scribe(args: argparse.Namespace) -> int:
    """Scribe one finished run into the review queue, with or without the agent having asked."""
    from .after_run import propose
    from .llm import make_agent
    from .prompt import SYSTEM_PROMPT

    path = flow_path(args.flow) if args.flow else latest_flow()
    if path is None or not path.is_file():
        print(f"No recorded run to read at {path}. Run the gui agent, or watch, first.")
        return 1

    agent = make_agent(SYSTEM_PROMPT)
    print(f"Asking {agent.model} for scribbles in {path.name} ...")
    try:
        proposal = propose(path, agent)
    except ValueError as exc:
        print(f"No proposal written.\n{exc}")
        return 1

    for error in proposal.refused:
        print(f"  library check left unanswered: {error}")
    scribbles = proposal.extraction.bundle.get("scribbles") or []
    if not scribbles:
        print("\nThe library already does everything this run did; nothing new to keep.")
    print(f"\nProposal awaiting review: {proposal.out_dir}")
    print("  python -m workflow_scriber.shell  ->  5) Review what an agent proposed")
    for scribble in scribbles:
        print(f"\n{scribble['title']}  [{len(scribble['actions'])} actions]")
        print(f"  {scribble['description']}")
        print(f"  needs: {scribble['requires'] or 'nothing on screen to start'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    from .snapshot import DEFAULT_MAX_DEPTH

    parser = argparse.ArgumentParser(
        prog="workflow_scriber",
        description="Record human desktop actions as gui_agent tool calls.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    watch = sub.add_parser("watch", help="watch the human and write tool calls")
    watch.add_argument("-o", "--out", default=None,
                       help="output file inside recorded_flows/ "
                            "(default: workflow_<timestamp>.json)")
    watch.add_argument("--max-depth", type=int, default=DEFAULT_MAX_DEPTH,
                       help="UIA tree depth to index (default: 10)")
    watch.add_argument("-q", "--quiet", action="store_true",
                       help="do not print each action")
    watch.add_argument("--events", action="store_true",
                       help="probe WinEvents (focus/invoke/selection) and log "
                            "them to <out>.events.txt (off by default)")
    watch.set_defaults(func=cmd_watch)

    extract = sub.add_parser(
        "extract", help="ask the LLM to split a recording into replayable scribbles",
    )
    extract.add_argument("flow", nargs="?", default=None,
                         help="recorded flow (default: newest in recorded_flows/; "
                              "bare names resolve there)")
    extract.set_defaults(func=cmd_extract)

    scribe = sub.add_parser(
        "scribe", help="turn a finished run into a proposal: scribbles plus the library check",
    )
    scribe.add_argument("flow", nargs="?", default=None,
                        help="recorded run (default: newest in recorded_flows/; bare names resolve "
                             "there, and a path to the gui agent's flow works too)")
    scribe.set_defaults(func=cmd_scribe)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
