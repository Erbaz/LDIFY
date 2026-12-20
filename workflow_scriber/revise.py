"""What a follow-up turn of the conversation may change in an extraction.

The agent answers in prose and, when the human asks for a change, ends with a fenced JSON
block holding the revised chain. Code reads that block, refuses anything the recording cannot
support, and rebuilds both views of the chain: the plan in the bundle, which keeps the
unobserved gaps visible, and the runnable file. Nothing here invents a step.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .extract import Extraction, chain_flow, chain_plan, parse_response
from .validate import validate_chain

#: A whole fenced block, so prose containing braces cannot be mistaken for a proposal.
_BLOCK_RE = re.compile(r"```[a-zA-Z]*\s*(\{.*?\})\s*```", re.DOTALL)


def proposal(reply: str) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """The chain a reply proposes, plus the reason it could not be read."""
    blocks = _BLOCK_RE.findall(reply)
    if not blocks:
        return None, None
    data, error = parse_response(blocks[-1])
    if error:
        return None, error
    chain = data.get("chain")
    if not isinstance(chain, list):
        return None, 'the JSON block has no "chain" list'
    return chain, None


def set_chain(
    extraction: Extraction, chain: Optional[List[Dict[str, Any]]]
) -> List[str]:
    """Apply a revised chain, or drop it with None. Returns why the recording refuses it."""
    if chain is None:
        extraction.bundle.pop("chain", None)
        extraction.chain = None
        return []
    response = {"chain": chain, "scribbles": extraction.bundle["scribbles"]}
    errors = validate_chain(response, extraction.normalized, respect_declared_order=False)
    if errors:
        return errors

    scribbles = {s["id"]: s for s in extraction.bundle["scribbles"]}
    plan = chain_plan(response, extraction.normalized)
    extraction.bundle["chain"] = plan
    extraction.chain = chain_flow(
        plan, scribbles, extraction.recording_id,
        extraction.bundle.get("recording", {}).get("title", ""),
        extraction.bundle.get("source_flow", ""),
    )
    return []


__all__ = ["proposal", "set_chain"]
