"""The three hook events, each composed from archive, repository-state, commit and remote-sync steps."""

import datetime
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import briefing
from archive import archive_session
from committer import commit_changes, plan_staging
from guards import GuardPolicy
from hook_log import HookLog
from remote_sync import catch_up, has_origin, push_if_ahead
from worktree import open_hub, read_state

TURN_PUSH_TIMEOUT = 60.0
SESSION_END_ARCHIVE_SECONDS = 20.0
SESSION_END_BUDGET_SECONDS = 50.0
MIN_PUSH_TIMEOUT = 5.0
STALE_LOCK_SECONDS = 10 * 60


@dataclass(frozen=True)
class Invocation:
    hub: Path
    session_id: Optional[str]
    transcript_path: Optional[Path]
    policy: GuardPolicy
    log: HookLog

    def commit_message(self, kind: str) -> str:
        short_id = self.session_id[:8] if self.session_id else "unknown"
        return f"{kind}: {datetime.date.today().isoformat()} {short_id}"


def session_start(invocation: Invocation) -> str:
    git = open_hub(invocation.hub, invocation.log)
    state = read_state(git, invocation.log) if git else None
    if git is None or state is None:
        return ""
    notes: list[str] = []
    blocker = state.commit_blocker()
    if blocker is not None:
        notes.append(briefing.blocked_note(blocker))
    elif state.branch is not None and has_origin(git):
        divergence = catch_up(git, state.branch, invocation.log)
        if divergence is not None:
            notes.append(briefing.divergence_note(divergence))
    lock_age = _age_seconds(state.index_lock)
    if lock_age is not None and lock_age > STALE_LOCK_SECONDS:
        notes.append(briefing.stale_lock_note(str(state.index_lock), int(lock_age // 60)))
    held = plan_staging(invocation.hub, state.changes, invocation.policy).held
    if held:
        notes.append(briefing.held_out_note(held))
    return "\n\n".join(notes)


def turn_end(invocation: Invocation) -> str:
    _commit_and_push(invocation, "turn", TURN_PUSH_TIMEOUT)
    return ""


def session_end(invocation: Invocation) -> str:
    started = time.monotonic()
    archive_session(
        invocation.transcript_path, invocation.hub, started + SESSION_END_ARCHIVE_SECONDS, invocation.log
    )
    remaining = started + SESSION_END_BUDGET_SECONDS - time.monotonic()
    _commit_and_push(invocation, "session", max(MIN_PUSH_TIMEOUT, remaining))
    return ""


EVENTS: dict[str, Callable[[Invocation], str]] = {
    "session-start": session_start,
    "turn-end": turn_end,
    "session-end": session_end,
}


def _commit_and_push(invocation: Invocation, kind: str, push_timeout: float) -> None:
    git = open_hub(invocation.hub, invocation.log)
    state = read_state(git, invocation.log) if git else None
    if git is None or state is None:
        return
    commit_changes(git, state, invocation.policy, invocation.commit_message(kind), invocation.log)
    if state.commit_blocker() is None and state.branch is not None:
        push_if_ahead(git, state.branch, push_timeout, invocation.log)


def _age_seconds(path: Path) -> Optional[float]:
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return None
