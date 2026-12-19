"""Log the live UIA tree seen at each mouse click event.

Run:
    .venv\\Scripts\\python.exe -m workflow_scriber.debug_click_tree

Then click normally. Press Ctrl+C to stop. The log path is printed at startup.

The hook only queues events; the UIA walk happens on a worker thread. Each log
block records the hook-to-worker delay so you can tell whether the tree shown
was still the pre-click screen or already the post-click screen.
"""

from __future__ import annotations

import argparse
import ctypes
import queue
import signal
import sys
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pythoncom
import uiautomation as auto

from gui_agent.windows.tools.uia_tools.get_interactable_elements import (
    INTERACTABLE_TYPES,
    _build_selector,
)

from workflow_scriber.snapshot import (
    DEFAULT_MAX_DEPTH,
    WINDOW_COVER_FRACTION,
    DiscoveredElement,
    rank,
)
from workflow_scriber.state import focused_element
from workflow_scriber.uia_read import (
    is_interactable,
    make_fingerprint,
    safe_bool,
    safe_int,
    safe_str,
)
from workflow_scriber.fingerprint import INTERACTIVE_TYPES
from workflow_scriber.watcher import _foreground, _with_process
from workflow_scriber.win32_input import (
    HC_ACTION,
    LLMHF_INJECTED,
    PM_REMOVE,
    WH_MOUSE_LL,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MBUTTONDOWN,
    WM_MBUTTONUP,
    WM_RBUTTONDOWN,
    WM_RBUTTONUP,
    _HOOKPROC,
    _MSLLHOOKSTRUCT,
    _kernel32,
    _user32,
)

DEFAULT_LOG_DIR = Path(__file__).resolve().parent / ".logs"


def _button_name(w_param: int) -> str:
    return {
        WM_LBUTTONDOWN: "left", WM_LBUTTONUP: "left",
        WM_RBUTTONDOWN: "right", WM_RBUTTONUP: "right",
        WM_MBUTTONDOWN: "middle", WM_MBUTTONUP: "middle",
    }.get(w_param, "unknown")


def _is_down(w_param: int) -> bool:
    return w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN)


class TreeLogger:
    def __init__(self, path: Path, depth: int, max_rows: int) -> None:
        self.path = path
        self.depth = depth
        self.max_rows = max_rows
        self.file = path.open("a", encoding="utf-8")

    def close(self) -> None:
        self.file.close()

    def _say(self, text: str = "") -> None:
        self.file.write(text + "\n")
        self.file.flush()

    def log(self, event: Dict[str, Any]) -> None:
        t0 = time.monotonic()
        lag_ms = round((t0 - event["t"]) * 1000, 1)
        self._say("=" * 78)
        self._say(
            f"{event['ts']}  {event['kind'].upper()}  button={event['button']}"
            f"  point=({event['x']},{event['y']})  hook_to_worker={lag_ms} ms"
        )
        self._say(f"foreground: {event['foreground']}")
        self._say(f"focused:    {focused_element()}")

        desktop = auto.GetRootControl()
        self._say("top-level windows:")
        if desktop is not None:
            try:
                for child in desktop.GetChildren():
                    r = child.BoundingRectangle
                    self._say(
                        f"  {safe_str(child, 'ControlTypeName')} "
                        f"name={safe_str(child, 'Name')!r} "
                        f"pid={safe_int(child, 'ProcessId')} "
                        f"rect=({int(r.left)},{int(r.top)},{int(r.right)},{int(r.bottom)})"
                    )
            except Exception as exc:  # noqa: BLE001
                self._say(f"  top-level walk failed: {exc}")

        rows: List[str] = []
        included: List[DiscoveredElement] = []
        counters = {"walked": 0, "interactable": 0, "skipped": 0, "errors": 0}
        x, y = event["x"], event["y"]

        def visit(child, depth: int, window_title: str, window_pid: int,
                  window_area: int) -> None:
            counters["walked"] += 1
            try:
                rect = child.BoundingRectangle
                r = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
            except Exception:
                return
            area = max(0, r[2] - r[0]) * max(0, r[3] - r[1])
            title, pid, context_area = window_title, window_pid, window_area
            if depth == 1:
                title = safe_str(child, "Name")
                pid = safe_int(child, "ProcessId")
                context_area = area

            selector = ""
            reason = ""
            try:
                if not is_interactable(child):
                    reason = "not interactable"
                else:
                    counters["interactable"] += 1
                    selector = _build_selector(child)
                    if not selector:
                        reason = "no selector"
                    elif context_area and area >= WINDOW_COVER_FRACTION * context_area:
                        reason = "window-like"
            except Exception as exc:  # noqa: BLE001
                counters["errors"] += 1
                reason = f"error: {type(exc).__name__}"

            contains = r[0] <= x <= r[2] and r[1] <= y <= r[3]
            if contains or depth == 1:
                tier = 0 if safe_str(child, "ControlTypeName") in INTERACTIVE_TYPES else 1
                rows.append(
                    f"  d={depth:<2} tier={tier} {safe_str(child, 'ControlTypeName')}"
                    f" name={safe_str(child, 'Name')!r}"
                    f" id={safe_str(child, 'AutomationId')!r}"
                    f" class={safe_str(child, 'ClassName')!r}"
                    f" pid={safe_int(child, 'ProcessId')} rect={r} area={area}"
                    f" offscreen={safe_bool(child, 'IsOffscreen')}"
                    f" enabled={safe_bool(child, 'IsEnabled')}"
                    f" selector={selector!r} reason={reason!r}"
                )
            if contains and not reason and selector:
                included.append(DiscoveredElement(
                    selector=selector,
                    rect=r,
                    fingerprint=make_fingerprint(child, r),
                    control_type=safe_str(child, "ControlTypeName"),
                    depth=depth,
                    window_title=title,
                    window_pid=pid,
                ))
            elif contains and reason:
                counters["skipped"] += 1

            if depth < self.depth:
                try:
                    children = child.GetChildren()
                except Exception:
                    return
                for grandchild in children:
                    visit(grandchild, depth + 1, title, pid, context_area)

        if desktop is not None:
            for top in desktop.GetChildren():
                visit(top, 1, "", 0, 0)

        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        self._say(
            f"walk: {counters} elapsed={elapsed_ms} ms "
            f"at_point={len(rows)} included={len(included)}"
        )
        self._say(f"elements at point / top level (first {self.max_rows}):")
        for row in rows[:self.max_rows]:
            self._say(row)
        if len(rows) > self.max_rows:
            self._say(f"  ... {len(rows) - self.max_rows} more rows omitted")

        ranked = rank(included)
        self._say("ranked candidates (discovery's choice first):")
        for element in ranked[:self.max_rows]:
            left, top, right, bottom = element.rect
            self._say(
                f"  {element.control_type} name={element.fingerprint.name!r} "
                f"id={element.fingerprint.automation_id!r} "
                f"selector={element.selector!r} depth={element.depth} "
                f"area={(right - left) * (bottom - top)}"
            )
        chosen = ranked[0] if ranked else None
        self._say(
            "CHOSEN: " + (
                f"{chosen.control_type} selector={chosen.selector!r} "
                f"name={chosen.fingerprint.name!r}"
                if chosen else "None"
            )
        )
        self._say()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=None,
                        help="log file (default: workflow_scriber/.logs/click_tree_<stamp>.log)")
    parser.add_argument("--depth", type=int, default=DEFAULT_MAX_DEPTH)
    parser.add_argument("--max-rows", type=int, default=120)
    parser.add_argument("--allow-injected", action="store_true",
                        help="also log injected events (scripted clicks)")
    parser.add_argument("--down-only", action="store_true",
                        help="log mouse-down only, not mouse-up")
    args = parser.parse_args(argv)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = args.log or DEFAULT_LOG_DIR / f"click_tree_{stamp}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = TreeLogger(path, args.depth, args.max_rows)

    q: "queue.Queue" = queue.Queue()
    stop = threading.Event()

    def enqueue(kind: str, x: int, y: int, w_param: int, injected: bool) -> None:
        if injected and not args.allow_injected:
            return
        if kind == "up" and args.down_only:
            return
        q.put({
            "kind": kind,
            "button": _button_name(w_param),
            "x": x, "y": y,
            "t": time.monotonic(),
            "ts": datetime.now().isoformat(timespec="milliseconds"),
            "foreground": _with_process(_foreground()),
        })

    def mouse_proc(n_code, w_param, l_param):
        if n_code == HC_ACTION:
            info = ctypes.cast(l_param, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
            injected = bool(info.flags & LLMHF_INJECTED)
            if w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                enqueue("down", info.pt.x, info.pt.y, w_param, injected)
            elif w_param in (WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP):
                enqueue("up", info.pt.x, info.pt.y, w_param, injected)
        return _user32.CallNextHookEx(None, n_code, w_param, l_param)

    def worker() -> None:
        pythoncom.CoInitialize()
        while True:
            event = q.get()
            if event is None:
                break
            try:
                logger.log(event)
            except Exception as exc:  # noqa: BLE001 - keep logging future clicks
                logger._say(f"LOGGER ERROR: {type(exc).__name__}: {exc}")
                logger._say()

    callback = _HOOKPROC(mouse_proc)
    module = _kernel32.GetModuleHandleW(None)
    hook = _user32.SetWindowsHookExW(WH_MOUSE_LL, callback, module, 0)
    if not hook:
        logger.close()
        raise OSError("SetWindowsHookExW(mouse) failed")

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    def request_stop(signum, frame):
        stop.set()

    previous = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, request_stop)
    print(f"Logging click tree to: {path}", flush=True)
    print("Click normally. Press Ctrl+C to stop.", flush=True)

    msg = wintypes.MSG()
    try:
        while not stop.is_set():
            if _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
            else:
                time.sleep(0.005)
    finally:
        signal.signal(signal.SIGINT, previous)
        _user32.UnhookWindowsHookEx(hook)
        q.put(None)
        thread.join(timeout=30.0)
        logger.close()
        print(f"Log written: {path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
