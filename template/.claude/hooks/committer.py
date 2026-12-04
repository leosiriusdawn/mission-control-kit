"""Commit every change in the hub except the files the guards hold out, tolerating a busy index."""

import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from git_cli import Git, GitResult
from guards import GuardPolicy, HoldReason
from hook_log import HookLog
from worktree import Change, RepoState

LOCK_RETRY_DELAYS = (0.25, 0.5, 1.0)


@dataclass(frozen=True)
class HeldOut:
    path: str
    reason: HoldReason


@dataclass(frozen=True)
class StagingPlan:
    stage: tuple[str, ...]
    unstage: tuple[str, ...]
    held: tuple[HeldOut, ...]


@dataclass(frozen=True)
class Attempt:
    committed: bool
    failure: Optional[GitResult]


def plan_staging(root: Path, changes: Iterable[Change], policy: GuardPolicy) -> StagingPlan:
    stage: list[str] = []
    unstage: list[str] = []
    held: list[HeldOut] = []
    for change in changes:
        size = _size_if_present(root / change.path)
        reason = None if size is None else policy.hold_reason(change.path, size)
        if reason is None:
            stage.append(change.path)
            continue
        held.append(HeldOut(change.path, reason))
        if change.staged:
            unstage.append(change.path)
    return StagingPlan(tuple(stage), tuple(unstage), tuple(held))


def commit_changes(git: Git, state: RepoState, policy: GuardPolicy, message: str, log: HookLog) -> bool:
    blocker = state.commit_blocker()
    if blocker is not None:
        log.write(f"not committing because {blocker}")
        return False
    plan = plan_staging(git.root, state.changes, policy)
    if plan.held:
        log.write("held out of the commit: " + "; ".join(f"{item.path} ({item.reason.value})" for item in plan.held))
    attempt = _commit_once(git, plan, message)
    for delay in LOCK_RETRY_DELAYS:
        if attempt.failure is None or not state.index_lock.exists():
            break
        time.sleep(delay)
        attempt = _commit_once(git, plan, message)
    if attempt.failure is not None:
        lock = f"; {state.index_lock} is held by another process" if state.index_lock.exists() else ""
        log.write(f"commit '{message}' not made, left for a later run: {attempt.failure.describe()}{lock}")
    elif attempt.committed:
        log.write(f"committed '{message}'")
    return attempt.committed


def _commit_once(git: Git, plan: StagingPlan, message: str) -> Attempt:
    for command, paths in ((("reset", "-q"), plan.unstage), (("add", "-A"), plan.stage)):
        result = _run_with_paths(git, command, paths)
        if result is not None and not result.ok:
            return Attempt(False, result)
    staged = git.run("diff", "--cached", "--quiet")
    if staged.returncode == 0:
        return Attempt(False, None)
    if staged.returncode != 1:
        return Attempt(False, staged)
    commit = git.run("commit", "-q", "-m", message)
    return Attempt(commit.ok, None if commit.ok else commit)


def _run_with_paths(git: Git, command: tuple[str, ...], paths: tuple[str, ...]) -> Optional[GitResult]:
    if not paths:
        return None
    return git.run(
        "--literal-pathspecs", *command, "--pathspec-from-file=-", "--pathspec-file-nul", stdin="\0".join(paths)
    )


def _size_if_present(path: Path) -> Optional[int]:
    try:
        return path.lstat().st_size
    except OSError:
        return None
