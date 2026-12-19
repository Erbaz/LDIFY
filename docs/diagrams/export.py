"""Renders the .mmd diagrams in this folder to PNG through a mermaid image API.

    python docs/diagrams/export.py                     # every .mmd beside this file
    python docs/diagrams/export.py a.mmd b.mmd         # named files
    python docs/diagrams/export.py --scale 3
    python docs/diagrams/export.py --base-url http://localhost:3000

The diagram is sent as a state string in the format the Mermaid Live Editor
uses: url-safe base64 of the zlib-deflated ``{"code": ..., "mermaid": ...}``
JSON, prefixed with ``pako:``. The same string drops into
``https://mermaid.live/edit#<state>``, so a rendered file can be reopened in an
editor without keeping the source around.

Two requests per diagram: ``/svg`` first to read the size mermaid chose, then
``/img`` with that size times ``--scale``, because an unscaled screenshot is
limited by the SVG's ``max-width`` and comes out soft. This is the same pair of
endpoints the editor's own download buttons use.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

DEFAULT_BASE_URL = "https://mermaid.ink"
EDITOR_URL = "https://mermaid.live/edit#{}"
MERMAID_SETTINGS = {"theme": "default"}
# mermaid.ink sits behind a CDN that rejects the default python-urllib agent.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# The root <svg> tag carries the natural size; inner elements such as icon
# paths have their own viewBox values, so only the opening tag is read.
ROOT_TAG = re.compile(r"<svg\b[^>]*>", re.I)
VIEWBOX = re.compile(
    r'viewBox\s*=\s*"\s*-?[\d.]+\s+-?[\d.]+\s+([\d.]+)\s+([\d.]+)\s*"', re.I
)
REQUEST_TIMEOUT_S = 60.0
# The public service runs one render at a time and answers 503 when a job
# waits longer than its queue timeout, so a busy spell is retried, not fatal.
BUSY_STATUS = 503
MAX_TRIES = 4
RETRY_WAIT_S = 5.0


def encode_state(code: str) -> str:
    payload = json.dumps({"code": code, "mermaid": MERMAID_SETTINGS}).encode("utf-8")
    packed = base64.urlsafe_b64encode(zlib.compress(payload, 9)).decode("ascii")
    return "pako:" + packed.rstrip("=")


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, MAX_TRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != BUSY_STATUS or attempt == MAX_TRIES:
                raise
            print(f"  renderer busy, retry {attempt}/{MAX_TRIES - 1} in {RETRY_WAIT_S:.0f}s", flush=True)
            time.sleep(RETRY_WAIT_S)
        except TimeoutError:
            if attempt == MAX_TRIES:
                raise
            print(f"  no answer, retry {attempt}/{MAX_TRIES - 1}", flush=True)
    raise AssertionError("unreachable")


def get_size(base_url: str, state: str) -> tuple[int, int]:
    body = fetch(f"{base_url}/svg/{urllib.parse.quote(state, safe=':')}").decode("utf-8")
    tag = ROOT_TAG.search(body)
    match = VIEWBOX.search(tag.group(0)) if tag else None
    if not match:
        raise ValueError(f"no viewBox on the root <svg>: {body[:200]!r}")
    return round(float(match.group(1))), round(float(match.group(2)))


def render(path: Path, base_url: str, scale: float, out_dir: Path) -> None:
    code = path.read_text(encoding="utf-8")
    state = encode_state(code)
    width, height = get_size(base_url, state)
    query = urllib.parse.urlencode(
        {"type": "png", "width": width, "height": height, "scale": scale, "bgColor": "FFFFFF"}
    )
    url = f"{base_url}/img/{urllib.parse.quote(state, safe=':')}?{query}"
    out = out_dir / (path.stem + ".png")
    out.write_bytes(fetch(url))
    print(
        f"{path.name}: {width}x{height} -> {out.name} "
        f"{round(width * scale)}x{round(height * scale)}, {out.stat().st_size // 1024} KB"
    )
    print(f"  edit: {EDITOR_URL.format(state)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path, help="default: *.mmd beside this script")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=DEFAULT_BASE_URL)
    parser.add_argument("--scale", type=float, default=2.0, help="pixel multiplier, 1 to 3")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent)
    args = parser.parse_args(argv)

    if not 1 <= args.scale <= 3:
        parser.error("--scale must be between 1 and 3")
    paths = args.files or sorted(Path(__file__).parent.glob("*.mmd"))
    if not paths:
        print("no .mmd files to render", file=sys.stderr)
        return 1

    base_url = args.base_url.rstrip("/")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for path in paths:
        try:
            render(path, base_url, args.scale, args.out_dir)
        except urllib.error.HTTPError as error:
            print(f"{path.name}: HTTP {error.code} {error.read()[:200]!r}", file=sys.stderr)
            failures += 1
        except Exception as error:  # noqa: BLE001 - report and keep rendering the rest
            print(f"{path.name}: {type(error).__name__}: {error}", file=sys.stderr)
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
