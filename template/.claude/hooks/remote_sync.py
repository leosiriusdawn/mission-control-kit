"""Keep the hub's branch in step with the same-named branch on origin: fetch, fast-forward, push; never merge or force."""

from dataclasses import dataclass
from typing import Optional

from git_cli import Git
from hook_log import HookLog

REMOTE = "origin"
FETCH_TIMEOUT = 8.0


@dataclass(frozen=True)
class Divergence:
    branch: str
    local_only: int
    remote_only: int


def has_origin(git: Git) -> bool:
    return git.run("config", "--get", f"remote.{REMOTE}.url").ok


def catch_up(git: Git, branch: str, log: HookLog) -> Optional[Divergence]:
    """Fetch and fast-forward; return the divergence only when someone must reconcile it by hand."""
    fetched = git.run("fetch", "--quiet", REMOTE, timeout=FETCH_TIMEOUT)
    if not fetched.ok:
        log.write(f"fetch failed, continuing with what is known locally: {fetched.describe()}")
    divergence = measure(git, branch, log)
    if divergence is None or divergence.remote_only == 0:
        return None
    if divergence.local_only:
        log.write(f"{branch} has diverged from {REMOTE}: {divergence.local_only} local-only, {divergence.remote_only} remote-only")
        return divergence
    merged = git.run("merge", "--ff-only", "--quiet", _tracking_ref(branch))
    if merged.ok:
        log.write(f"fast-forwarded {branch} by {divergence.remote_only} commit(s) from {REMOTE}")
        return None
    log.write(f"fast-forward refused: {merged.describe()}")
    return divergence


def push_if_ahead(git: Git, branch: str, timeout: float, log: HookLog) -> None:
    if not has_origin(git) or not _resolves(git, "HEAD"):
        return
    divergence = measure(git, branch, log)
    if divergence is not None and divergence.local_only == 0:
        return
    pushed = git.run("push", "--quiet", REMOTE, f"HEAD:refs/heads/{branch}", timeout=timeout)
    if pushed.ok:
        log.write(f"pushed {branch} to {REMOTE}")
    else:
        log.write(f"push failed, left for a later run (never forced): {pushed.describe()}")


def measure(git: Git, branch: str, log: HookLog) -> Optional[Divergence]:
    tracking = _tracking_ref(branch)
    if not _resolves(git, tracking):
        return None
    if not _resolves(git, "HEAD"):
        counted = git.run("rev-list", "--count", tracking)
        counts = f"0 {counted.stdout}"
    else:
        counted = git.run("rev-list", "--left-right", "--count", f"HEAD...{tracking}")
        counts = counted.stdout
    fields = counts.split()
    if not counted.ok or len(fields) != 2 or not all(field.isdigit() for field in fields):
        log.write(f"cannot compare {branch} with {REMOTE}: {counted.describe()} (output {counts!r})")
        return None
    return Divergence(branch, int(fields[0]), int(fields[1]))


def _tracking_ref(branch: str) -> str:
    return f"refs/remotes/{REMOTE}/{branch}"


def _resolves(git: Git, revision: str) -> bool:
    return git.run("rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}").ok
