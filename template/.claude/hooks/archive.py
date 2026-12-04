"""Keep one archived copy and markdown render per Claude Code session under the hub's transcripts/ directory."""

import datetime
import os
import shutil
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from hook_log import HookLog
from transcript_jsonl import first_string_field, render_markdown

ARCHIVE_DIR = "transcripts"
FRESH_SECONDS = 30 * 60
SWEEP_WRITE_LIMIT = 25


class ArchiveAction(Enum):
    COPY = "copy"
    NONE_NEEDED = "already archived"
    KEEP_LARGER_ARCHIVE = "kept the existing archive because it is larger than the source"


@dataclass(frozen=True)
class Transcript:
    path: Path
    session_id: str

    @property
    def short_id(self) -> str:
        return self.session_id[:8]


@dataclass(frozen=True)
class ArchiveIndex:
    by_short_id: Mapping[str, tuple[Path, ...]]

    def including(self, path: Path, short_id: str) -> "ArchiveIndex":
        known = self.by_short_id.get(short_id, ())
        if path in known:
            return self
        return ArchiveIndex({**self.by_short_id, short_id: tuple(sorted(known + (path,)))})


def parse_session_id(text: object) -> Optional[str]:
    if not isinstance(text, str):
        return None
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return None


def archive_session(source: Optional[Path], root: Path, deadline: float, log: HookLog) -> None:
    """Archive this session's transcript, then sweep up settled transcripts beside it."""
    if source is None:
        log.write("hook input has no transcript_path; nothing to archive")
        return
    index = _index_archives(root)
    current = _transcript_at(source)
    if current is None or not _has_content(source):
        log.write(f"transcript {source} is missing, empty or not named by a session id; not archived")
    else:
        index, _ = _archive_logged(current, root, index, log)
    _sweep(source, root, index, deadline, log)


def sweep_settled(source: Optional[Path], root: Path, deadline: float, log: HookLog) -> None:
    """Archive the settled transcripts beside this session's, catching missed sessions and late-written tails."""
    if source is not None:
        _sweep(source, root, _index_archives(root), deadline, log)


def _index_archives(root: Path) -> ArchiveIndex:
    found: dict[str, list[Path]] = {}
    base = root / ARCHIVE_DIR
    for path in base.rglob("*.jsonl") if base.is_dir() else ():
        session_part = _archived_session_part(path.stem)
        if session_part is not None:
            found.setdefault(session_part[:8], []).append(path)
    return ArchiveIndex({short_id: tuple(sorted(archives)) for short_id, archives in found.items()})


def _archive_stem(day: datetime.date, session_part: str) -> str:
    return f"{day.isoformat()}-{session_part}"


def _archived_session_part(stem: str) -> Optional[str]:
    try:
        datetime.date.fromisoformat(stem[:10])
    except ValueError:
        return None
    session_part = stem[11:]
    return session_part if stem[10:11] == "-" and len(session_part) >= 8 else None


def _archive_transcript(transcript: Transcript, root: Path, index: ArchiveIndex) -> tuple[ArchiveAction, Path]:
    target = _archive_path(transcript, root, index)
    action = _action_needed(transcript.path, target)
    if action is ArchiveAction.COPY:
        target.parent.mkdir(parents=True, exist_ok=True)
        _replace_atomically(target, lambda temporary: shutil.copyfile(transcript.path, temporary))
        _replace_atomically(target.with_suffix(".md"), lambda temporary: _write_text(temporary, render_markdown(target)))
    return action, target


def _archive_logged(transcript: Transcript, root: Path, index: ArchiveIndex, log: HookLog) -> tuple[ArchiveIndex, bool]:
    try:
        action, target = _archive_transcript(transcript, root, index)
    except OSError as error:
        log.write(f"archiving {transcript.path} failed: {error}")
        return index, False
    if action is ArchiveAction.COPY:
        log.write(f"archived {transcript.path} -> {target}")
    elif action is ArchiveAction.KEEP_LARGER_ARCHIVE:
        log.write(f"{action.value}: {transcript.path} -> {target}")
    return index.including(target, transcript.short_id), action is ArchiveAction.COPY


def _sweep(source: Path, root: Path, index: ArchiveIndex, deadline: float, log: HookLog) -> None:
    writes = 0
    for transcript in _settled_siblings(source):
        if writes >= SWEEP_WRITE_LIMIT or time.monotonic() > deadline:
            log.write(f"catch-up sweep stopped after {writes} archive(s); the rest wait for a later run")
            return
        index, written = _archive_logged(transcript, root, index, log)
        writes += written


def _settled_siblings(source: Path) -> list[Transcript]:
    """Top-level transcripts beside this session's, untouched for FRESH_SECONDS so live parallel sessions are left alone."""
    settled_before = time.time() - FRESH_SECONDS
    found: list[tuple[float, Transcript]] = []
    try:
        siblings = list(source.parent.glob("*.jsonl"))
    except OSError:
        return []
    for path in siblings:
        transcript = _transcript_at(path)
        if transcript is None or path.name == source.name or not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > 0 and stat.st_mtime < settled_before:
            found.append((stat.st_mtime, transcript))
    return [transcript for _, transcript in sorted(found, key=lambda item: item[0])]


def _archive_path(transcript: Transcript, root: Path, index: ArchiveIndex) -> Path:
    identity = first_string_field(transcript.path, "sessionId")
    same_session = [
        existing
        for existing in index.by_short_id.get(transcript.short_id, ())
        if identity is None or first_string_field(existing, "sessionId") in (None, identity)
    ]
    if same_session:
        return max(same_session, key=lambda existing: (_size_or_zero(existing), existing.name))
    day = _start_date(transcript.path)
    folder = root / ARCHIVE_DIR / f"{day:%Y}" / f"{day:%m}"
    target = folder / f"{_archive_stem(day, transcript.short_id)}.jsonl"
    if target.exists():
        target = folder / f"{_archive_stem(day, transcript.session_id)}.jsonl"
    return target


def _start_date(path: Path) -> datetime.date:
    stamp = first_string_field(path, "timestamp") or ""
    try:
        started = datetime.datetime.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return datetime.date.today()
    return started.replace(tzinfo=datetime.timezone.utc).astimezone().date()


def _action_needed(source: Path, target: Path) -> ArchiveAction:
    if not target.exists():
        return ArchiveAction.COPY
    source_size = source.stat().st_size
    archived_size = target.stat().st_size
    if archived_size > source_size:
        return ArchiveAction.KEEP_LARGER_ARCHIVE
    if archived_size == source_size and target.with_suffix(".md").exists():
        return ArchiveAction.NONE_NEEDED
    return ArchiveAction.COPY


def _transcript_at(path: Path) -> Optional[Transcript]:
    session_id = parse_session_id(path.stem)
    if session_id is None or path.suffix != ".jsonl":
        return None
    return Transcript(path, session_id)


def _has_content(path: Path) -> bool:
    return _size_or_zero(path) > 0


def _size_or_zero(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _replace_atomically(target: Path, write: Callable[[Path], object]) -> None:
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        write(temporary)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def _write_text(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
