"""The three hook events, each composed from archive, repository-state, commit, remote-sync and status steps."""

import datetime
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

import briefing
from archive import archive_session, sweep_settled
from committer import CommitKind, CommitLimits, assess_changes, commit_changes
from git_cli import Git, GitResult
from guards import GuardPolicy
from hook_log import HookLog
from remote_sync import PushKind, catch_up, has_origin, origin_has_history, push_to_origin
from sync_status import Activity, persistent_failures, record
from worktree import Hub, RepoState, has_commits, read_state

TURN_STEP_TIMEOUT = 10 * 60.0
TURN_RETRY_SECONDS = 60.0
TURN_PUSH_SECONDS = 20 * 60.0
SESSION_END_BUDGET_SECONDS = 50.0
SESSION_END_ARCHIVE_SECONDS = 20.0
SESSION_END_PUSH_RESERVE = 10.0
MIN_STEP_TIMEOUT = 5.0
SESSION_START_SWEEP_SECONDS = 3.0
STALE_LOCK_SECONDS = 10 * 60


class FirstCommit(Enum):
    NOT_FIRST = "the hub already has commits"
    ALLOWED = "origin is absent or empty"
    WOULD_SPLIT_HISTORY = "origin already has history, so this folder should have been cloned"
    ORIGIN_UNREACHABLE = "origin cannot be reached to check whether this folder should have been cloned"


@dataclass(frozen=True)
class Invocation:
    hub: Path
    repo: Optional[Hub]
    session_id: Optional[str]
    transcript_path: Optional[Path]
    policy: GuardPolicy
    log: HookLog

    def commit_message(self, kind: str) -> str:
        short_id = self.session_id[:8] if self.session_id else "unknown"
        return f"{kind}: {datetime.date.today().isoformat()} {short_id}"


@dataclass(frozen=True)
class Budget:
    """How long committing and pushing may take: generous without a deadline, else what the deadline leaves."""

    deadline: Optional[float]

    def commit_limits(self) -> CommitLimits:
        if self.deadline is None:
            return CommitLimits(TURN_STEP_TIMEOUT, time.monotonic() + TURN_RETRY_SECONDS)
        commit_until = self.deadline - SESSION_END_PUSH_RESERVE
        return CommitLimits(max(MIN_STEP_TIMEOUT, commit_until - time.monotonic()), commit_until)

    def push_lock_wait(self) -> float:
        if self.deadline is None:
            return 0.0
        return max(0.0, self.deadline - SESSION_END_PUSH_RESERVE - time.monotonic())

    def push_until(self) -> float:
        now = time.monotonic()
        if self.deadline is None:
            return now + TURN_PUSH_SECONDS
        return max(now + MIN_STEP_TIMEOUT, self.deadline)


def session_start(invocation: Invocation) -> str:
    log, repo = invocation.log, invocation.repo
    if repo is None:
        return ""
    state = read_state(repo.git)
    if isinstance(state, GitResult):
        _log_unreadable(state, log)
        return ""
    notes: list[str] = []
    attention = None
    blocker = state.commit_blocker()
    if blocker is not None:
        notes.append(briefing.blocked_note(blocker))
    elif state.branch is not None and has_origin(repo.git):
        attention = catch_up(repo.git, state.branch, log)
        if attention is not None:
            notes.append(briefing.comparison_note(attention))
        elif _first_commit(repo.git) is FirstCommit.ORIGIN_UNREACHABLE:
            notes.append(briefing.unreachable_before_first_commit_note())
    sweep_settled(invocation.transcript_path, invocation.hub, time.monotonic() + SESSION_START_SWEEP_SECONDS, log)
    notes.extend(_stale_lock_notes(state))
    for failure in persistent_failures(repo.runtime_dir, time.time(), log):
        if failure.activity is Activity.COMMIT or attention is None:
            notes.append(briefing.persistent_failure_note(failure, time.time()))
    notes.extend(_held_out_notes(repo.git, invocation.policy, log))
    return "\n\n".join(notes)


def turn_end(invocation: Invocation) -> str:
    _commit_and_push(invocation, "turn", Budget(None))
    return ""


def session_end(invocation: Invocation) -> str:
    started = time.monotonic()
    archive_session(
        invocation.transcript_path, invocation.hub, started + SESSION_END_ARCHIVE_SECONDS, invocation.log
    )
    _commit_and_push(invocation, "session", Budget(started + SESSION_END_BUDGET_SECONDS))
    return ""


EVENTS: dict[str, Callable[[Invocation], str]] = {
    "session-start": session_start,
    "turn-end": turn_end,
    "session-end": session_end,
}


def _commit_and_push(invocation: Invocation, kind: str, budget: Budget) -> None:
    log, repo = invocation.log, invocation.repo
    if repo is None:
        return
    first_commit = _first_commit(repo.git)
    if first_commit in (FirstCommit.WOULD_SPLIT_HISTORY, FirstCommit.ORIGIN_UNREACHABLE):
        log.write(f"not committing: this folder has no commits yet and {first_commit.value}")
    else:
        message = invocation.commit_message(kind)
        committed = commit_changes(repo.git, invocation.policy, message, budget.commit_limits(), log)
        if committed.kind in (CommitKind.COMMITTED, CommitKind.NOTHING_TO_COMMIT, CommitKind.FAILED):
            record(repo.runtime_dir, Activity.COMMIT, committed.failure, log)
    pushed = push_to_origin(repo.git, repo.runtime_dir, budget.push_lock_wait(), budget.push_until(), log)
    if pushed.kind in (PushKind.PUSHED, PushKind.NOT_NEEDED, PushKind.FAILED):
        record(repo.runtime_dir, Activity.PUSH, pushed.failure, log)


def _first_commit(git: Git) -> FirstCommit:
    if has_commits(git):
        return FirstCommit.NOT_FIRST
    if not has_origin(git):
        return FirstCommit.ALLOWED
    history = origin_has_history(git)
    if history is None:
        return FirstCommit.ORIGIN_UNREACHABLE
    return FirstCommit.WOULD_SPLIT_HISTORY if history else FirstCommit.ALLOWED


def _stale_lock_notes(state: RepoState) -> list[str]:
    try:
        age = time.time() - state.index_lock.stat().st_mtime
    except OSError:
        return []
    return [briefing.stale_lock_note(str(state.index_lock), int(age // 60))] if age > STALE_LOCK_SECONDS else []


def _held_out_notes(git: Git, policy: GuardPolicy, log: HookLog) -> list[str]:
    state = read_state(git)
    if isinstance(state, GitResult):
        _log_unreadable(state, log)
        return []
    held = assess_changes(git.root, state, policy).held
    return [briefing.held_out_note(held)] if held else []


def _log_unreadable(failure: GitResult, log: HookLog) -> None:
    log.write(f"cannot read repository state: {failure.describe()}")
