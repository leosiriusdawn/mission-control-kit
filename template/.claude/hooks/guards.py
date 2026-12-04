"""Decide which changed files must be held out of commits: names Windows cannot hold, and files GitHub would reject."""

from dataclasses import dataclass
from enum import Enum
from typing import Optional

MAX_FILE_BYTES = 95 * 1024 * 1024
WINDOWS_FORBIDDEN_CHARACTERS = frozenset('<>:"|?*\\')
WINDOWS_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"{device}{suffix}" for device in ("COM", "LPT") for suffix in "0123456789¹²³"]
)


class HoldReason(Enum):
    NONPORTABLE_NAME = "name is not valid on Windows"
    OVERSIZE = "larger than 95 MB"


@dataclass(frozen=True)
class GuardPolicy:
    allow_nonportable_names: bool

    def hold_reason(self, path: str, size: int) -> Optional[HoldReason]:
        if size > MAX_FILE_BYTES:
            return HoldReason.OVERSIZE
        if not self.allow_nonportable_names and not is_portable_path(path):
            return HoldReason.NONPORTABLE_NAME
        return None


def is_portable_path(path: str) -> bool:
    return all(_is_portable_name(part) for part in path.split("/") if part)


def _is_portable_name(name: str) -> bool:
    if any(char in WINDOWS_FORBIDDEN_CHARACTERS or ord(char) < 32 for char in name):
        return False
    if name.endswith((".", " ")):
        return False
    device = name.split(".", 1)[0].rstrip(" ").upper()
    return device not in WINDOWS_RESERVED_NAMES
