"""Decide which changed files are staged, deferred while still being written, or held out of commits and why."""

import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Optional

MAX_FILE_MB = 95
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
SETTLING_MIN_BYTES = 5 * 1024 * 1024
SETTLING_SECONDS = 60
WINDOWS_FORBIDDEN_CHARACTERS = '<>:"|?*\\'
WINDOWS_DEVICE_NAMES = ("CON", "PRN", "AUX", "NUL")
WINDOWS_NUMBERED_DEVICES = ("COM", "LPT")
WINDOWS_DEVICE_SUFFIXES = "0123456789¹²³"
WINDOWS_RESERVED_NAMES = frozenset(
    list(WINDOWS_DEVICE_NAMES)
    + [f"{device}{suffix}" for device in WINDOWS_NUMBERED_DEVICES for suffix in WINDOWS_DEVICE_SUFFIXES]
)


class Writer(Enum):
    HOOKS = "only the hooks, each file replaced whole by an atomic rename"
    ANYONE = "any program, possibly still writing"


class HoldReason(Enum):
    NESTED_REPOSITORY = "nested repository"
    OVERSIZE = "oversize"
    NOT_UTF8 = "not utf-8"
    NONPORTABLE_NAME = "nonportable name"
    CASE_COLLISION = "case collision"

    def describe(self) -> str:
        return {
            HoldReason.NESTED_REPOSITORY: "a separate git repository inside the hub",
            HoldReason.OVERSIZE: f"larger than {MAX_FILE_MB} MB",
            HoldReason.NOT_UTF8: "name is not valid UTF-8",
            HoldReason.NONPORTABLE_NAME: "name is not valid on Windows",
            HoldReason.CASE_COLLISION: "name differs only in letter case from another file in the hub",
        }[self]


@dataclass(frozen=True)
class Candidate:
    path: str
    size: Optional[int]
    modified_at: Optional[float]
    nested_repository: bool
    new: bool


@dataclass(frozen=True)
class HeldOut:
    path: str
    reason: HoldReason


@dataclass(frozen=True)
class Assessment:
    stage: tuple[str, ...]
    defer: tuple[str, ...]
    held: tuple[HeldOut, ...]


@dataclass(frozen=True)
class GuardPolicy:
    allow_nonportable_names: bool
    hook_written_dirs: tuple[str, ...]

    def writer(self, path: str) -> Writer:
        inside = any(path.startswith(directory.rstrip("/") + "/") for directory in self.hook_written_dirs)
        return Writer.HOOKS if inside else Writer.ANYONE

    def assess(self, candidates: Sequence[Candidate], tracked: Iterable[str], now: float) -> Assessment:
        colliding = set() if self.allow_nonportable_names else _case_collisions(candidates, tracked)
        stage: list[str] = []
        defer: list[str] = []
        held: list[HeldOut] = []
        for candidate in candidates:
            reason = self._hold_reason(candidate, candidate.path in colliding)
            if reason is not None:
                held.append(HeldOut(candidate.path, reason))
            elif self.writer(candidate.path) is Writer.ANYONE and _recently_modified_and_large(candidate, now):
                defer.append(candidate.path)
            else:
                stage.append(candidate.path)
        return Assessment(tuple(stage), tuple(defer), tuple(held))

    def _hold_reason(self, candidate: Candidate, colliding: bool) -> Optional[HoldReason]:
        if candidate.size is None:
            return None
        if candidate.nested_repository:
            return HoldReason.NESTED_REPOSITORY
        if candidate.size > MAX_FILE_BYTES:
            return HoldReason.OVERSIZE
        if self.allow_nonportable_names:
            return None
        if not _is_utf8(candidate.path):
            return HoldReason.NOT_UTF8
        if not is_portable_path(candidate.path):
            return HoldReason.NONPORTABLE_NAME
        return HoldReason.CASE_COLLISION if colliding else None


def is_portable_path(path: str) -> bool:
    return all(_is_portable_name(part) for part in path.split("/") if part)


def _is_portable_name(name: str) -> bool:
    if any(char in WINDOWS_FORBIDDEN_CHARACTERS or ord(char) < 32 for char in name):
        return False
    if name.endswith((".", " ")):
        return False
    device = name.split(".", 1)[0].rstrip(" ").upper()
    return device not in WINDOWS_RESERVED_NAMES


def _is_utf8(path: str) -> bool:
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _case_collisions(candidates: Sequence[Candidate], tracked: Iterable[str]) -> set[str]:
    new_paths = {candidate.path for candidate in candidates if candidate.new and candidate.size is not None}
    removed = {candidate.path for candidate in candidates if candidate.size is None}
    staying = Counter(_fold(path) for path in tracked if path not in new_paths and path not in removed)
    arriving = Counter(_fold(path) for path in new_paths)
    return {path for path in new_paths if staying[_fold(path)] or arriving[_fold(path)] > 1}


def _fold(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def _recently_modified_and_large(candidate: Candidate, now: float) -> bool:
    if candidate.size is None or candidate.modified_at is None or candidate.size < SETTLING_MIN_BYTES:
        return False
    return 0 <= now - candidate.modified_at < SETTLING_SECONDS
