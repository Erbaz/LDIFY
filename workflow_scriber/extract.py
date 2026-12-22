"""Extraction: recording -> annotations + scribbles (+ the declared chain).

normalize -> context card -> one LLM turn -> validate (one repair turn) ->
materialize -> library/<recording_id>/. Scribbles only ever come from the LLM;
if it cannot produce a valid answer, extraction fails and nothing is written.
The caller supplies ``chat`` from a ScribeAgent, so the repair and the review
questions afterwards are the same conversation rather than fresh prompts.
When the user declared steps before recording, the answer also maps them to
scribbles, and that chain is written to scribble_chains/<recording_id>.json.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import __version__
from .card import context_card
from .llm import Chat
from .materialize import describe_scribbles, workflow_flow
from .normalize import normalize
from .prompt import PROMPT_VERSION, render_retry, render_user
from .schema import DEFAULT_STEP_DELAY, SCHEMA_VERSION
from .validate import validate

LIBRARY_DIR = Path(__file__).resolve().parent / "library"
CHAINS_DIR = Path(__file__).resolve().parent / "scribble_chains"
MAX_ATTEMPTS = 2

_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


@dataclass
class Extraction:
    recording_id: str
    card: Dict[str, Any]
    bundle: Dict[str, Any]
    workflows: Dict[str, Dict[str, Any]]
    responses: List[str] = field(default_factory=list)
    chain: Optional[Dict[str, Any]] = None
    #: The normalized flow, kept so the feedback loop can re-validate an edit against the
    #: same evidence the first answer was checked against.
    normalized: Dict[str, Any] = field(default_factory=dict)
    #: The recorded flow as written, which is what a proposal is compared against: the matcher
    #: needs each action's recorded element, and normalization does not carry those.
    raw: Dict[str, Any] = field(default_factory=dict)


def recording_id(flow_path: Path) -> str:
    return flow_path.stem.removesuffix(".replayed")


def parse_response(text: str) -> Tuple[Optional[Any], Optional[str]]:
    """The JSON object in an LLM reply, tolerating code fences and stray prose."""
    stripped = _FENCE_RE.sub("", text.strip())
    try:
        return json.loads(stripped), None
    except json.JSONDecodeError:
        pass
    start, end = stripped.find("{"), stripped.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(stripped[start:end + 1]), None
        except json.JSONDecodeError as exc:
            return None, f"the answer is not valid JSON: {exc}"
    return None, "the answer contains no JSON object"


def chain_plan(response: Dict[str, Any], normalized: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the answer claims about each declared step, carrying the intent it answered."""
    declared = {step["n"]: step["intent"] for step in normalized.get("declared") or []}
    plan = []
    for entry in response.get("chain") or []:
        step = entry["step"]
        item = {
            "step": step,
            "intent": declared.get(step, ""),
            "scribble": entry.get("scribble", ""),
            "actions": entry.get("actions") or [],
            "unobserved": entry.get("unobserved", ""),
        }
        if entry.get("wait_s") is not None:
            item["wait_s"] = entry["wait_s"]
        plan.append(
            {key: value for key, value in item.items() if value or key in ("step", "wait_s")}
        )
    return plan


def chain_flow(
    plan: List[Dict[str, Any]], scribbles: Dict[str, Dict[str, Any]],
    rec_id: str, title: str, source_flow: str,
) -> Optional[Dict[str, Any]]:
    """The declared chain as a file ``chain_cycle.run_chain`` executes.

    A step the recording did not support is left out of the runnable chain rather than
    silently shortening it; the plan in the bundle keeps the gap visible. ``n`` stays the
    declared step number so a saved chain can be read back against what was planned, and
    ``delay_s`` is the settle time the answer asked for before the step that follows.
    """
    steps = []
    for entry in plan:
        scribble = scribbles.get(entry.get("scribble", ""))
        if not scribble or not entry.get("actions"):
            continue
        steps.append({
            "n": entry["step"],
            "recording": rec_id,
            "scribble": scribble["id"],
            "workflow": scribble["workflow"],
            "title": scribble["title"],
            "intent": entry.get("intent", ""),
            "delay_s": DEFAULT_STEP_DELAY if entry.get("wait_s") is None
                       else float(entry["wait_s"]),
            "start_state": scribble["start_state"],
            "end_state": scribble["end_state"],
        })
    if not steps:
        return None
    return {
        "chain": {
            "id": f"chain_{rec_id}",
            "name": title or f"chain_{rec_id}",
            "created": datetime.now().isoformat(timespec="seconds"),
            "scriber": __version__,
            "source_flow": source_flow,
            "step_delay": 1.0,
            "note": "Chain declared while recording and mapped to scribbles by extraction; "
                    "executed in order by workflow_scriber.shell.chain_cycle.",
        },
        "steps": steps,
    }


def extract(
    flow: Dict[str, Any],
    rec_id: str,
    source_flow: str,
    chat: Chat,
    model: str = "",
) -> Extraction:
    normalized = normalize(flow)
    card = context_card(normalized)
    message = render_user(card)

    responses: List[str] = []
    errors: List[str] = []
    response: Optional[Dict[str, Any]] = None
    for _ in range(MAX_ATTEMPTS):
        text = chat(message)
        responses.append(text)
        parsed, parse_error = parse_response(text)
        errors = [parse_error] if parse_error else validate(parsed, normalized)
        if not errors:
            response = parsed
            break
        message = render_retry(errors)

    if response is None:
        listed = "\n".join(f"- {error}" for error in errors)
        raise ValueError(
            f"the LLM returned no valid answer in {MAX_ATTEMPTS} attempts:\n{listed}"
        )

    scribbles = describe_scribbles(response)
    bundle = {
        "schema_version": SCHEMA_VERSION,
        "recording_id": rec_id,
        "source_flow": source_flow,
        "provenance": {
            "model": model,
            "prompt_version": PROMPT_VERSION,
            "scriber": __version__,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "attempts": len(responses),
        },
        "recording": response["recording"],
        "annotations": [
            {
                "action": ann["action"],
                "observed": ann["observed"],
                "purpose": ann.get("purpose", ""),
            }
            for ann in response["annotations"]
        ],
        "scribbles": scribbles,
    }
    workflows = {
        s["id"]: workflow_flow(s, flow, rec_id, source_flow)
        for s in scribbles
    }
    plan = chain_plan(response, normalized)
    if plan:
        bundle["chain"] = plan
    chain = chain_flow(
        plan, {s["id"]: s for s in scribbles}, rec_id,
        response["recording"].get("title", ""), source_flow,
    )
    return Extraction(rec_id, card, bundle, workflows, responses, chain, normalized, flow)


def chain_path(recording_id: str) -> Path:
    """The runnable chain file extraction keeps for one recording."""
    return CHAINS_DIR / f"{recording_id}.json"


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def write(extraction: Extraction, out_dir: Path) -> None:
    """Store the bundle, replacing any earlier extraction of the same recording."""
    workflows_dir = out_dir / "workflows"
    if workflows_dir.exists():
        shutil.rmtree(workflows_dir)
    workflows_dir.mkdir(parents=True)
    _write_json(out_dir / "context.json", extraction.card)
    _write_json(out_dir / "scribbles.json", extraction.bundle)
    _write_json(out_dir / "llm_responses.json", extraction.responses)
    for sid, workflow in extraction.workflows.items():
        _write_json(workflows_dir / f"{sid}.json", workflow)

    # Named after the recording, so re-extracting replaces the chain it produced - and an
    # extraction with no declared steps leaves no chain pointing at scribbles that are gone.
    path = chain_path(extraction.recording_id)
    if extraction.chain:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, extraction.chain)
    else:
        path.unlink(missing_ok=True)


def extract_file(
    flow_path: Path, chat: Chat, model: str = "",
) -> Tuple[Path, Extraction]:
    """Extract one recording into the library and return the folder written."""
    flow = json.loads(flow_path.read_text(encoding="utf-8"))
    out_dir = LIBRARY_DIR / recording_id(flow_path)
    result = extract(flow, out_dir.name, flow_path.name, chat, model=model)
    write(result, out_dir)
    return out_dir, result


__all__ = [
    "CHAINS_DIR", "LIBRARY_DIR", "Extraction", "recording_id", "parse_response",
    "chain_flow", "chain_path", "chain_plan", "extract", "extract_file", "write",
]
