"""Commit every change in the hub that the guards pass, retrying only while another git process holds the index."""

import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

from git_cli import Git, GitResult
from guards import Assessment, Candidate, GuardPolicy
from hook_log import HookLog
from worktree import RepoState, blocker_now, read_state

FIRST_RETRY_DELAY = 0.1
LONGEST_RETRY_DELAY = 1.0
UNEXPLAINED_FAILURES_TOLERATED = 1


class CommitKind(Enum):
    COMMITTED = "committed"
    NOTHING_TO_COMMIT = "nothing to commit"
    BLOCKED = "blocked"
    CONTENDED = "index busy"
    FAILED = "failed"


@dataclass(frozen=True)
class CommitResult:
    kind: CommitKind
    detail: str = ""
    failure: Optional[GitResult] = None


@dataclass(frozen=True)
class CommitLimits:
    step_timeout: float
    retry_until: float


def assess_changes(root: Path, state: RepoState, policy: GuardPolicy) -> Assessment:
    candidates = [_candidate(root, change.path, change.nested_repository, change.untracked or change.added)
                  for change in state.changes]
    return policy.assess(candidates, state.tracked, time.time())


def commit_changes(git: Git, policy: GuardPolicy, message: str, limits: CommitLimits, log: HookLog) -> CommitResult:
    delay = FIRST_RETRY_DELAY
    unexplained = 0
    while True:
        result, lock = _attempt(git, policy, message, limits.step_timeout, log)
        if result.kind is not CommitKind.FAILED:
            return _logged(result, message, log)
        contended = lock is not None and lock.exists()
        unexplained = 0 if contended else unexplained + 1
        out_of_time = time.monotonic() + delay > limits.retry_until
        if unexplained > UNEXPLAINED_FAILURES_TOLERATED or out_of_time:
            kind = CommitKind.CONTENDED if contended else CommitKind.FAILED
            return _logged(CommitResult(kind, f"lock {lock}" if contended else "", result.failure), message, log)
        time.sleep(delay)
        delay = min(delay * 2, LONGEST_RETRY_DELAY)


def _attempt(
    git: Git, policy: GuardPolicy, message: str, timeout: float, log: HookLog
) -> tuple[CommitResult, Optional[Path]]:
    state = read_state(git)
    if isinstance(state, GitResult):
        return CommitResult(CommitKind.FAILED, failure=state), None
    blocker = state.commit_blocker()
    if blocker is not None or state.branch is None:
        return CommitResult(CommitKind.BLOCKED, blocker or ""), state.index_lock
    plan = assess_changes(git.root, state, policy)
    _log_plan(plan, log)
    staged_paths = {change.path for change in state.changes if change.staged}
    excluded = plan.defer + tuple(item.path for item in plan.held)
    unstage = tuple(path for path in excluded if path in staged_paths)
    unstaged_paths = {change.path for change in state.changes if change.unstaged}
    stage = tuple(path for path in plan.stage if path in unstaged_paths)
    for command, paths in ((("reset", "-q"), unstage), (("add", "-A"), stage)):
        failure = _run_with_paths(git, command, paths, timeout)
        if failure is not None:
            return CommitResult(CommitKind.FAILED, failure=failure), state.index_lock
    staged = git.run("diff", "--cached", "--quiet", timeout=timeout)
    if staged.returncode == 0:
        return CommitResult(CommitKind.NOTHING_TO_COMMIT), state.index_lock
    if staged.returncode != 1:
        return CommitResult(CommitKind.FAILED, failure=staged), state.index_lock
    late_blocker = blocker_now(git, state.git_dir, state.branch)
    if late_blocker is not None:
        return CommitResult(CommitKind.BLOCKED, late_blocker), state.index_lock
    commit = git.run("commit", "-q", "-m", message, timeout=timeout)
    kind = CommitKind.COMMITTED if commit.ok else CommitKind.FAILED
    return CommitResult(kind, failure=None if commit.ok else commit), state.index_lock


def _logged(result: CommitResult, message: str, log: HookLog) -> CommitResult:
    if result.kind is CommitKind.COMMITTED:
        log.write(f"committed '{message}'")
    elif result.kind is not CommitKind.NOTHING_TO_COMMIT:
        failure = f": {result.failure.describe()}" if result.failure else ""
        log.write(f"commit '{message}' not made ({result.kind.value} {result.detail}){failure}; left for a later run")
    return result


def _log_plan(plan: Assessment, log: HookLog) -> None:
    if plan.held:
        log.write(f"{len(plan.held)} file(s) held out of the commit (session start lists them)")
    if plan.defer:
        log.write("deferred while still being written: " + "; ".join(plan.defer))


def _run_with_paths(git: Git, command: tuple[str, ...], paths: tuple[str, ...], timeout: float) -> Optional[GitResult]:
    if not paths:
        return None
    result = git.run(
        "--literal-pathspecs", *command, "--pathspec-from-file=-", "--pathspec-file-nul",
        stdin="\0".join(paths), timeout=timeout,
    )
    return None if result.ok else result


def _candidate(root: Path, path: str, nested_repository: bool, new: bool) -> Candidate:
    stat = _stat(root / path)
    return Candidate(
        path=path,
        size=None if stat is None else stat[0],
        modified_at=None if stat is None else stat[1],
        nested_repository=nested_repository,
        new=new,
    )


def _stat(path: Path) -> Optional[tuple[int, float]]:
    try:
        info = path.lstat()
    except OSError:
        return None
    return info.st_size, info.st_mtime
