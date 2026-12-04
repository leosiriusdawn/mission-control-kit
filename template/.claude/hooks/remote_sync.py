"""Keep the hub's branch in step with the same-named branch on origin: fetch, fast-forward, push; never merge or force."""

import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional, Union

from git_cli import Git, GitResult
from hook_log import HookLog
from process_lock import exclusive
from worktree import read_state

REMOTE = "origin"
NETWORK_QUERY_TIMEOUT = 8.0
PUSH_LOCK_FILE = "push.lock"
PUSH_ROUNDS = 3
TRACKING_PREFIX = f"refs/remotes/{REMOTE}/"
HEADS_PREFIX = "refs/heads/"


@dataclass(frozen=True)
class Divergence:
    branch: str
    local_only: int
    remote_only: int
    shared_history: bool


@dataclass(frozen=True)
class MissingRemoteBranch:
    branch: str
    remote_branches: tuple[str, ...]


@dataclass(frozen=True)
class Incomparable:
    branch: str
    failure: GitResult


Comparison = Union[Divergence, MissingRemoteBranch, Incomparable]


class PushKind(Enum):
    PUSHED = "pushed"
    NOT_NEEDED = "nothing to push"
    BUSY = "another hook is pushing"
    HELD_BACK = "held back"
    FAILED = "failed"


@dataclass(frozen=True)
class PushResult:
    kind: PushKind
    failure: Optional[GitResult] = None


def has_origin(git: Git) -> bool:
    return git.run("config", "--get", f"remote.{REMOTE}.url").ok


def catch_up(git: Git, branch: str, log: HookLog) -> Optional[Union[Divergence, MissingRemoteBranch]]:
    """Fetch and fast-forward; return the comparison only when someone must act on it."""
    fetched = git.run("fetch", "--prune", "--quiet", REMOTE, timeout=NETWORK_QUERY_TIMEOUT)
    if not fetched.ok:
        log.write(f"fetch failed, continuing with what is known locally: {fetched.describe()}")
    comparison = compare(git, branch)
    if isinstance(comparison, Incomparable):
        log.write(f"cannot compare {branch} with {REMOTE}: {comparison.failure.describe()}")
        return None
    if isinstance(comparison, MissingRemoteBranch):
        return comparison if comparison.remote_branches else None
    if comparison.remote_only == 0:
        return None
    if comparison.local_only:
        log.write(f"{branch} and {REMOTE}/{branch} differ: {comparison}")
        return comparison
    merged = git.run("merge", "--ff-only", "--quiet", _tracking_ref(branch))
    if merged.ok:
        log.write(f"fast-forwarded {branch} by {comparison.remote_only} commit(s) from {REMOTE}")
        return None
    log.write(f"fast-forward refused: {merged.describe()}")
    return comparison


def compare(git: Git, branch: str) -> Comparison:
    tracking = _tracking_ref(branch)
    if not _resolves(git, tracking):
        return MissingRemoteBranch(branch, _tracking_branches(git))
    if not _resolves(git, "HEAD"):
        counted = git.run("rev-list", "--count", tracking)
        remote_only = _counts(counted.stdout, 1)
        if not counted.ok or remote_only is None:
            return Incomparable(branch, counted)
        return Divergence(branch, 0, remote_only[0], shared_history=False)
    counted = git.run("rev-list", "--left-right", "--count", f"HEAD...{tracking}")
    counts = _counts(counted.stdout, 2)
    if not counted.ok or counts is None:
        return Incomparable(branch, counted)
    base = git.run("merge-base", "HEAD", tracking)
    if base.returncode not in (0, 1):
        return Incomparable(branch, base)
    return Divergence(branch, counts[0], counts[1], shared_history=base.ok)


def origin_has_history(git: Git) -> Optional[bool]:
    """Whether origin holds any branch, from local knowledge first, else by asking origin; None if unknowable."""
    if _tracking_branches(git):
        return True
    heads = _remote_heads(git)
    return None if isinstance(heads, GitResult) else bool(heads)


def push_to_origin(git: Git, lock_dir: Path, lock_wait: float, push_until: float, log: HookLog) -> PushResult:
    """Push until origin has every local commit, including ones made while this push ran; never two pushes at once."""
    if not has_origin(git):
        return PushResult(PushKind.NOT_NEEDED)
    with exclusive(lock_dir / PUSH_LOCK_FILE, lock_wait) as acquired:
        if not acquired:
            log.write("another hook is pushing; it pushes this commit too once its own push finishes")
            return PushResult(PushKind.BUSY)
        result = _push_rounds(git, push_until, log)
    if result.kind is PushKind.FAILED and result.failure is not None:
        log.write(f"push failed, left for a later run (never forced): {result.failure.describe()}")
    return result


def _push_rounds(git: Git, push_until: float, log: HookLog) -> PushResult:
    outcome = PushResult(PushKind.NOT_NEEDED)
    for _ in range(PUSH_ROUNDS):
        remaining = push_until - time.monotonic()
        if remaining <= 0:
            log.write("push time used up; any commits still unpushed wait for a later run")
            return outcome
        round_result = _push_if_allowed(git, remaining, log)
        if round_result.kind is not PushKind.PUSHED:
            return outcome if round_result.kind is PushKind.NOT_NEEDED else round_result
        outcome = round_result
    return outcome


def _push_if_allowed(git: Git, timeout: float, log: HookLog) -> PushResult:
    state = read_state(git)
    if isinstance(state, GitResult):
        return PushResult(PushKind.FAILED, state)
    blocker = state.commit_blocker()
    if blocker is not None or state.branch is None:
        log.write(f"not pushing because {blocker}")
        return PushResult(PushKind.HELD_BACK)
    if not state.has_commits:
        return PushResult(PushKind.NOT_NEEDED)
    branch = state.branch
    comparison = compare(git, branch)
    if isinstance(comparison, Incomparable):
        return PushResult(PushKind.FAILED, comparison.failure)
    if isinstance(comparison, Divergence):
        if comparison.local_only == 0:
            return PushResult(PushKind.NOT_NEEDED)
        if comparison.remote_only or not comparison.shared_history:
            log.write(f"not pushing {branch}: it must be reconciled with {REMOTE}/{branch} first ({comparison})")
            return PushResult(PushKind.HELD_BACK)
    else:
        heads = _remote_heads(git)
        if isinstance(heads, GitResult):
            return PushResult(PushKind.FAILED, heads)
        if heads and branch not in heads:
            log.write(f"not pushing {branch}: {REMOTE} has no branch of that name, only {', '.join(heads)}")
            return PushResult(PushKind.HELD_BACK)
    pushed = git.run("push", "--quiet", REMOTE, f"HEAD:{HEADS_PREFIX}{branch}", timeout=timeout)
    if not pushed.ok:
        return PushResult(PushKind.FAILED, pushed)
    log.write(f"pushed {branch} to {REMOTE}")
    return PushResult(PushKind.PUSHED)


def _tracking_branches(git: Git) -> tuple[str, ...]:
    listed = git.run("for-each-ref", "--format=%(refname)", TRACKING_PREFIX)
    names = (line[len(TRACKING_PREFIX):] for line in listed.stdout.splitlines() if line.startswith(TRACKING_PREFIX))
    return tuple(name for name in names if name != "HEAD")


def _remote_heads(git: Git) -> Union[tuple[str, ...], GitResult]:
    listed = git.run("ls-remote", "--heads", REMOTE, timeout=NETWORK_QUERY_TIMEOUT)
    if not listed.ok:
        return listed
    refs = (line.partition("\t")[2] for line in listed.stdout.splitlines())
    return tuple(ref[len(HEADS_PREFIX):] for ref in refs if ref.startswith(HEADS_PREFIX))


def _counts(output: str, expected: int) -> Optional[tuple[int, ...]]:
    fields = output.split()
    if len(fields) != expected or not all(field.isdigit() for field in fields):
        return None
    return tuple(int(field) for field in fields)


def _tracking_ref(branch: str) -> str:
    return f"{TRACKING_PREFIX}{branch}"


def _resolves(git: Git, revision: str) -> bool:
    return git.run("rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}").ok
