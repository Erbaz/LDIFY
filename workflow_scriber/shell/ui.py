"""Terminal input and output.

``Console`` takes an input function and an output stream so the cycles can be
driven from a test without a terminal and without patching builtins.
"""

from __future__ import annotations

import re
import sys
from typing import Callable, List, Optional, Sequence, TextIO

InputFn = Callable[[str], str]

_RANGE_RE = re.compile(r"^(\d+)-(\d+)$")


def _index(answer: str, count: int) -> Optional[int]:
    if answer.isdigit():
        n = int(answer)
        if 1 <= n <= count:
            return n - 1
    return None


def _indices(answer: str, count: int) -> Optional[List[int]]:
    """``1,3``, ``2-4``, or a mix. None when any token is out of range."""
    tokens = [token for token in re.split(r"[,\s]+", answer) if token]
    if not tokens:
        return None
    picked: List[int] = []
    for token in tokens:
        match = _RANGE_RE.match(token)
        if match:
            lo, hi = int(match.group(1)), int(match.group(2))
            if not 1 <= lo <= hi <= count:
                return None
            picked.extend(range(lo - 1, hi))
            continue
        index = _index(token, count)
        if index is None:
            return None
        picked.append(index)
    return sorted(set(picked))


class Console:
    def __init__(
        self, input_fn: InputFn = input, output: TextIO = sys.stdout,
    ) -> None:
        self._input = input_fn
        self._out = output

    def say(self, text: str = "") -> None:
        print(text, file=self._out)

    def ask(self, prompt: str) -> str:
        self._out.write(prompt)
        self._out.flush()
        return self._input("").strip()

    def numbered(self, labels: Sequence[str]) -> None:
        for i, label in enumerate(labels, start=1):
            self.say(f"  {i}) {label}")

    def confirm(self, prompt: str, default: bool = False) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        while True:
            answer = self.ask(f"{prompt} {hint} ").lower()
            if not answer:
                return default
            if answer in ("y", "yes"):
                return True
            if answer in ("n", "no"):
                return False
            self.say("Answer y or n.")

    def choose(self, labels: Sequence[str], prompt: str) -> Optional[int]:
        """One numbered choice. Empty input cancels and returns None."""
        self.numbered(labels)
        while True:
            answer = self.ask(prompt)
            if not answer:
                return None
            index = _index(answer, len(labels))
            if index is not None:
                return index
            self.say(f"Enter a number from 1 to {len(labels)}, or nothing to cancel.")

    def choose_many(self, labels: Sequence[str], prompt: str) -> List[int]:
        """Numbers, ranges, ``all`` or ``none``. No default: empty asks again."""
        self.numbered(labels)
        while True:
            answer = self.ask(prompt).lower()
            if answer == "all":
                return list(range(len(labels)))
            if answer == "none":
                return []
            picked = _indices(answer, len(labels))
            if picked is not None:
                return picked
            self.say(
                f"Enter numbers from 1 to {len(labels)} (e.g. 1,3 or 2-4), all, or none."
            )


__all__ = ["Console", "InputFn"]