"""Own the hub's small record of recent automatic commit and push outcomes, so persistent failures can be reported."""

import json
import os
import time
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from git_cli import GitResult
from hook_log import HookLog
from process_lock import exclusive

STATUS_FILE = "sync-status.json"
LOCK_FILE = "sync-status.lock"
LOCK_WAIT_SECONDS = 5.0
ERROR_CHARACTERS_KEPT = 600


class Activity(Enum):
    COMMIT = "commit"
    PUSH = "push"


@dataclass(frozen=True)
class Persistence:
    failures: int
    seconds: float


PERSISTENT = {
    Activity.COMMIT: Persistence(failures=3, seconds=10 * 60),
    Activity.PUSH: Persistence(failures=3, seconds=12 * 60 * 60),
}


@dataclass(frozen=True)
class Track:
    failures: int = 0
    failing_since: Optional[float] = None
    command: str = ""
    error: str = ""

    def after(self, failure: Optional[GitResult], now: float) -> "Track":
        """The track once one more attempt has finished; GitResult text arrives with URL credentials redacted."""
        if failure is None:
            return Track()
        since = self.failing_since if self.failures and self.failing_since is not None else now
        return Track(self.failures + 1, since, failure.command, failure.error[-ERROR_CHARACTERS_KEPT:])


@dataclass(frozen=True)
class PersistentFailure:
    activity: Activity
    track: Track


def record(directory: Path, activity: Activity, failure: Optional[GitResult], log: HookLog) -> None:
    """Note one finished attempt: a failure extends the activity's run of failures, a success clears it."""
    try:
        with exclusive(directory / LOCK_FILE, LOCK_WAIT_SECONDS) as acquired:
            if not acquired:
                log.write(f"could not lock {directory / LOCK_FILE}; {activity.value} outcome not recorded")
                return
            tracks = _read(directory / STATUS_FILE, log)
            updated = tracks.get(activity, Track()).after(failure, time.time())
            if updated != tracks.get(activity, Track()):
                _write(directory / STATUS_FILE, {**tracks, activity: updated})
    except OSError as error:
        log.write(f"cannot update {directory / STATUS_FILE}: {error}")


def persistent_failures(directory: Path, now: float, log: HookLog) -> list[PersistentFailure]:
    """Activities that have failed both several times running and for long enough to rule out a passing blip."""
    try:
        with exclusive(directory / LOCK_FILE, LOCK_WAIT_SECONDS):
            tracks = _read(directory / STATUS_FILE, log)
    except OSError as error:
        log.write(f"cannot read {directory / STATUS_FILE}: {error}")
        return []
    return [PersistentFailure(activity, track) for activity, track in tracks.items() if _persistent(activity, track, now)]


def _persistent(activity: Activity, track: Track, now: float) -> bool:
    threshold = PERSISTENT[activity]
    since = track.failing_since if track.failing_since is not None else now
    return track.failures >= threshold.failures and now - since >= threshold.seconds


def _read(path: Path, log: HookLog) -> dict[Activity, Track]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        log.write(f"ignoring unreadable {path}: {error}")
        return {}
    if not isinstance(raw, dict):
        log.write(f"ignoring {path}: expected a JSON object, found {type(raw).__name__}")
        return {}
    tracks = {activity: _track(raw.get(activity.value)) for activity in Activity}
    return {activity: track for activity, track in tracks.items() if track is not None}


def _track(value: Any) -> Optional[Track]:
    if not isinstance(value, dict):
        return None
    failures, since = value.get("failures"), value.get("failing_since")
    command, error = value.get("command"), value.get("error")
    valid = (
        isinstance(failures, int)
        and (since is None or isinstance(since, (int, float)))
        and isinstance(command, str)
        and isinstance(error, str)
    )
    return Track(failures, None if since is None else float(since), command, error) if valid else None


def _write(path: Path, tracks: dict[Activity, Track]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    payload = {activity.value: asdict(track) for activity, track in tracks.items()}
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
