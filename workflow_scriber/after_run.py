"""After the agent answers: its journey becomes scribbles, and a conversation left to review.

Self-improvement is not live. Nothing here interrupts the gui agent - ``propose`` runs once a run has
finished, extracts from the recorded flow, asks the scribe agent what to do with anything the library
already holds (:mod:`workflow_scriber.dedup`), and writes the result as a *proposal*. Approving it is a
human act done later, in the shell, which is why the scribe agent's message list is stored beside the
bundle: reopening a proposal resumes the conversation that produced it rather than starting a fresh
prompt that has never seen the transcript.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Sequence

from . import RECORDED_FLOWS_DIR, __version__
from .dedup import run as dedup_run
from .extract import CHAINS_DIR, LIBRARY_DIR, Extraction, chain_path, extract, recording_id, write
from .llm import ScribeAgent, make_agent, make_chat_model
from .normalize import normalize
from .prompt import SYSTEM_PROMPT
from .shell import catalog

#: Where the scribe agent's conversation is kept, so a proposal can be reopened.
MESSAGES = "agent_messages.json"


@dataclass
class Proposal:
    """What one recorded run left in the library."""

    out_dir: Path
    extraction: Extraction
    refused: List[str] = field(default_factory=list)

    @property
    def scribbles(self) -> List[str]:
        return [s["id"] for s in self.extraction.bundle.get("scribbles") or []]


def _json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def propose(
    journey: Path, agent: Optional[ScribeAgent] = None, library: Optional[Path] = None,
    chains: Optional[Sequence[Path]] = None,
) -> Proposal:
    """Extract one recorded run, dedup it against the library, and store it as a proposal."""
    flow = _json(Path(journey))
    if flow is None:
        raise ValueError(f"no recorded flow to read at {journey}")
    agent = agent or make_agent(SYSTEM_PROMPT)
    root = Path(library) if library else LIBRARY_DIR
    out_dir = root / recording_id(Path(journey))
    result = extract(flow, out_dir.name, Path(journey).name, agent.chat,
                     model=getattr(agent, "model", ""))
    result.bundle["proposal"] = {
        "by": "agent", "at": datetime.now().isoformat(timespec="seconds"),
        "reviewed": False, "scriber": __version__, "journey": str(Path(journey)),
    }
    saved = sorted(Path(CHAINS_DIR).glob("*.json")) if chains is None else list(chains)
    refused = dedup_run(agent.chat, result, catalog.scribbles(root), chains=saved)
    if refused:
        result.bundle["proposal"]["dedup_refused"] = refused
    write(result, out_dir)
    store(out_dir, agent)
    return Proposal(out_dir, result, refused)


def store(out_dir: Path, agent: ScribeAgent) -> Optional[Path]:
    """Keep the conversation so the proposal can be reopened later."""
    try:
        from langchain_core.messages import messages_to_dict

        payload = messages_to_dict(agent.messages)
    except Exception:  # noqa: BLE001 - a proposal is still readable without its transcript
        return None
    path = Path(out_dir) / MESSAGES
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def reopened(out_dir: Path) -> Optional[ScribeAgent]:
    """The agent that wrote this proposal, with the messages it had when it stopped."""
    payload = _json(Path(out_dir) / MESSAGES)
    if payload is None:
        return None
    try:
        from langchain_core.messages import messages_from_dict

        llm, model = make_chat_model()
        agent = ScribeAgent(llm, model=model)
        agent.messages = messages_from_dict(payload)
    except Exception:  # noqa: BLE001 - the caller says why reopening failed
        return None
    return agent


def open_proposal(out_dir: Path) -> Optional[Extraction]:
    """Rebuild the extraction behind a proposal, so review can revise it and write it back.

    The recorded flow is read from where the proposal says it came from. Without it the transcript
    is gone, and a chain edit then has nothing to be checked against - reading the scribbles and
    keeping what you want still works, because neither needs the recording.
    """
    out_dir = Path(out_dir)
    bundle = _json(out_dir / "scribbles.json")
    if not isinstance(bundle, dict) or not bundle.get("scribbles"):
        return None
    journey = Path((bundle.get("proposal") or {}).get("journey") or "")
    if not journey.is_file():
        journey = RECORDED_FLOWS_DIR / str(bundle.get("source_flow") or "")
    flow = _json(journey) or {}
    normalized = normalize(flow) if flow.get("actions") else {"actions": [], "declared": []}
    workflows = {}
    for path in sorted((out_dir / "workflows").glob("*.json")):
        data = _json(path)
        if isinstance(data, dict):
            workflows[path.stem] = data
    return Extraction(
        out_dir.name, _json(out_dir / "context.json") or {}, bundle, workflows,
        _json(out_dir / "llm_responses.json") or [], _json(chain_path(out_dir.name)),
        normalized, flow,
    )


def label(out_dir: Path) -> str:
    """How a proposal is offered to a human: what the run was, and when it was written."""
    bundle = _json(Path(out_dir) / "scribbles.json") or {}
    title = str((bundle.get("recording") or {}).get("title") or Path(out_dir).name)
    at = str((bundle.get("proposal") or {}).get("at") or "")
    return f"{title}  ({at})" if at else title


def pending(library: Optional[Path] = None) -> List[Path]:
    """Recordings an agent proposed that no human has looked at yet."""
    root = Path(library) if library else LIBRARY_DIR
    out = []
    for bundle_path in sorted(root.glob("*/scribbles.json")):
        proposal = (_json(bundle_path) or {}).get("proposal") or {}
        if proposal.get("by") == "agent" and not proposal.get("reviewed"):
            out.append(bundle_path.parent)
    return out


def mark_reviewed(out_dir: Path) -> None:
    """Say a proposal has been looked at, so it leaves the queue."""
    path = Path(out_dir) / "scribbles.json"
    bundle = _json(path)
    if not bundle or not bundle.get("proposal"):
        return
    bundle["proposal"]["reviewed"] = True
    bundle["proposal"]["reviewed_at"] = datetime.now().isoformat(timespec="seconds")
    path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")


__all__ = [
    "MESSAGES", "Proposal", "label", "mark_reviewed", "open_proposal", "pending", "propose",
    "reopened", "store",
]
