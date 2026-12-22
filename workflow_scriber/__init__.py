"""Workflow Scriber — record human desktop actions as gui_agent tool calls.

Phase 0 complete: a click point becomes the selector of the element under the
cursor, and the record is the exact ``(tool, args)`` pair that reproduces the
action. A record is validated by replaying it, not at record time:

    python -m workflow_scriber watch
    python -m workflow_scriber.replay recorded_flows/<flow>.json

Phase 1: one LLM call turns a recording into action annotations and scribbles,
small atomic workflows. Each scribble is a subset of the recording in the same
flow format and states the starting state it needs, so it replays on its own:

    python -m workflow_scriber extract [<flow>.json]   # default: newest recording
    python -m workflow_scriber.replay workflow_scriber/library/<flow>/workflows/<id>.json

The shell drives all of it in one terminal — record, review, approve, replay:

    python -m workflow_scriber.shell

Module layout:

    discovery  — snapshot of interactable elements (selector, rect, identity)
    fingerprint — element identity record
    recorder   — hook events -> tool calls (single state machine)
    replay     — run a recorded flow through the real gui_agent tools
    win32_input — hook structs, key tables
    watcher    — watch() entry point, hooks, message loop, session writer
    desktop    — clear the screen before a recording, restore the console after
    events     — opt-in WinEvent probe (``watch --events``)
    flows      — recording paths and the newest recording
    normalize  — deterministic per-action facts and typing spans
    card       — the transcript the extraction model is shown
    validate   — every reason an answer cannot be turned into files
    materialize — scribble -> workflow file, from the recorded actions
    prompt     — the one-shot extraction template
    llm        — chat model configured like gui_agent
    extract    — extraction pipeline and library storage
    run        — execute one scribble or a chain of them, step by step
    service    — the two tools the gui agent gets: describe the library, call one by name
    agent_capture — record a gui agent run, with the states around each of its actions
    scribble_matcher / match_reasons — how close a proposal is to what the library holds
    decisions / dedup — what the scribe agent answered about duplicates, and its effect
    after_run  — propose from a finished run, store the conversation, review it later
    shell      — interactive loop: record, review, approve, replay, review a proposal
"""

from pathlib import Path

__version__ = "0.9.0"

RECORDED_FLOWS_DIR = Path(__file__).resolve().parent / "recorded_flows"

__all__ = [
    "RECORDED_FLOWS_DIR",
    "discovery",
    "fingerprint",
    "recorder",
    "replay",
    "win32_input",
    "watcher",
    "desktop",
    "flows",
    "normalize",
    "scribbles",
    "prompt",
    "llm",
    "extract",
    "shell",
]
