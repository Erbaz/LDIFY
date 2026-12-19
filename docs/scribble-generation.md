# How a scribble gets made

A **scribble** is one small workflow lifted out of a recording: a title, a
description, the starting state it needs, and a list of actions that replay can
send again. Recording and replaying are covered elsewhere; this page is only
about the step that turns a raw transcript into scribbles, and the two LLM loops
inside it.

## At a glance

![Overview sequence](diagrams/scribble-overview-sequence.png)

![Overview flow](diagrams/scribble-overview-flow.png)

Colour says who decides: **blue** is the model inferring, **grey** is code
checking or copying, **amber** is the user answering, **green** is work reaching
disk or the desktop, **red** is nothing happening.

The recording holds only facts. The one inference is where a capability begins
and ends, what it is called, and what state it needs — and the loop exists
because that inference is checked, not trusted: code validates every answer and
asks once more before it writes anything.

## The two LLM loops

Both loops are `at most 2 attempts`: ask, parse, validate; on any error, re-ask
with `render_repair(card, previous_answer, errors)`; if the second answer is
still invalid, stop.

| | extraction | judge |
| --- | --- | --- |
| code | [extract.py](../workflow_scriber/extract.py) | [shell/judge.py](../workflow_scriber/shell/judge.py) |
| prompt | `scribbles-4` | `judge-1` |
| sees | the normalized transcript card, including `state_before` / `state_after` snapshots | the materialized workflows, i.e. the selectors and keys replay will actually send |
| produces | the whole bundle: ids, titles, descriptions, `requires`, `start_state`, `end_state`, action and step groupings | per scribble, a `replay` sentence and a `caution` sentence |
| on failure | raises, **nothing is written** | records `available: false`, never blocks or raises |

Extraction is a hard gate because a scribble that cannot be validated cannot be
replayed. The judge is advisory because it only describes risk — the user decides.

## Full detail

![Session sequence, every call](diagrams/scribble-generation-sequence.png)

![Decision flow, every branch](diagrams/scribble-generation-flow.png)

## What lands on disk

`workflow_scriber/recorded_flows/<name>.json` holds the transcript. Extraction
writes a folder per recording under `workflow_scriber/library/<recording>/`:

- `context.json` — the exact card the LLM was given
- `scribbles.json` — the bundle (`schema_version` 5)
- `llm_responses.json` — every raw answer, so a bad extraction is reviewable
- `workflows/<id>.json` — one replayable flow per scribble
- `evaluation.json` — the judge's `replay` and `caution` per scribble, written by
  the review cycle

Approval rewrites `scribbles.json` and deletes the `workflows/<id>.json` files,
plus any `<id>.replayed.json`, for scribbles that were not kept — so the catalog
and the folder can never disagree.

## Regenerating the diagrams

The `.mmd` sources beside this page are the editable form. To re-render the PNGs:

```
python docs/diagrams/export.py
```

The script encodes each diagram the way the Mermaid Live Editor does and asks a
mermaid image API for it — first `/svg` to learn the size mermaid chose, then
`/img` at `--scale` (default 2) so the PNG is not limited by the SVG's
`max-width`. It prints the matching `https://mermaid.live/edit#pako:…` link, so a
rendered diagram can be reopened in the editor from the console alone.

The editor served at `http://localhost:8000` is a static single-page build with
no server-side render endpoint, so it cannot produce images. To render locally
instead, run the renderer as a service and point the script at it:

```
docker run --cap-add=SYS_ADMIN -p 3000:3000 ghcr.io/jihchi/mermaid.ink
python docs/diagrams/export.py --base-url http://localhost:3000
```

Note that the default path sends diagram text to a third-party service.
