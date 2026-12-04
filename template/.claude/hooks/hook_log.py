"""Append one timestamped line per notable hook event to the hook log (or stderr when there is none), rotating once."""

import datetime
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ROTATE_AT_BYTES = 1024 * 1024
ROTATED_SUFFIX = ".1"


@dataclass(frozen=True)
class HookLog:
    path: Optional[Path]
    label: str

    def labelled(self, label: str) -> "HookLog":
        return HookLog(self.path, label)

    def write(self, message: str) -> None:
        stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        flat = message.replace("\r", "").strip().replace("\n", " | ")
        line = f"{stamp} [{self.label}] {flat}\n"
        if self.path is None:
            _to_stderr(line)
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._rotate_if_full(self.path)
            with open(self.path, "a", encoding="utf-8", errors="backslashreplace", newline="\n") as handle:
                handle.write(line)
        except OSError as error:
            _to_stderr(f"cannot write hook log {self.path}: {error}\n{line}")

    @staticmethod
    def _rotate_if_full(path: Path) -> None:
        try:
            full = path.stat().st_size >= ROTATE_AT_BYTES
        except FileNotFoundError:
            return
        if full:
            os.replace(path, path.with_name(path.name + ROTATED_SUFFIX))


def _to_stderr(text: str) -> None:
    sys.stderr.buffer.write(text.encode("utf-8", "backslashreplace"))
    sys.stderr.flush()
