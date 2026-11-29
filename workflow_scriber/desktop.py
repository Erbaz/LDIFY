"""Prepare the screen for a recording: minimize everything, show the desktop.

Kept out of the watcher, which only records. The console is minimized too, so a
recording starts from a clean desktop; the caller restores it afterwards.
"""

from __future__ import annotations

import ctypes
from typing import List

import win32con
import win32gui

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.GetConsoleWindow.restype = ctypes.c_void_p


def minimize_all() -> List[int]:
    """Minimize every visible, titled top-level window; return their handles.

    Untitled windows are left alone: that is the desktop itself (Progman,
    WorkerW) and the shell's hidden windows, which must not be minimized.
    """
    handles: List[int] = []

    def visit(hwnd, extra):
        if (
            win32gui.IsWindowVisible(hwnd)
            and not win32gui.IsIconic(hwnd)
            and win32gui.GetWindowText(hwnd)
        ):
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
            handles.append(hwnd)

    win32gui.EnumWindows(visit, None)
    return handles


def console_window() -> int:
    """This process's console window, or 0 when there is none."""
    return int(_kernel32.GetConsoleWindow() or 0)


def restore(hwnd: int) -> None:
    """Bring a window back so the next prompt is visible."""
    if hwnd:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)


__all__ = ["minimize_all", "console_window", "restore"]