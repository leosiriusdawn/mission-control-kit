"""Append one timestamped line per notable hook event to the hub's hook log."""

import datetime
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HookLog:
    path: Path
    label: str

    def labelled(self, label: str) -> "HookLog":
        return HookLog(self.path, label)

    def write(self, message: str) -> None:
        stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        flat = message.replace("\r", "").strip().replace("\n", " | ")
        line = f"{stamp} [{self.label}] {flat}\n"
        try:
            with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)
        except OSError as error:
            sys.stderr.write(f"cannot write hook log {self.path}: {error}\n{line}")
