"""Locate the hub's own git repository and read its state as typed values."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from git_cli import Git
from hook_log import HookLog

UNMERGED_CODES = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})
OPERATION_MARKERS = (
    ("MERGE_HEAD", "merge"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("sequencer", "cherry-pick or revert"),
)


@dataclass(frozen=True)
class Change:
    path: str
    staged: bool
    unmerged: bool


@dataclass(frozen=True)
class RepoState:
    git_dir: Path
    branch: Optional[str]
    operation: Optional[str]
    changes: tuple[Change, ...]

    @property
    def index_lock(self) -> Path:
        return self.git_dir / "index.lock"

    def commit_blocker(self) -> Optional[str]:
        if self.operation is not None:
            return f"a {self.operation} is in progress"
        conflicted = sum(1 for change in self.changes if change.unmerged)
        if conflicted:
            return f"{conflicted} file(s) have unresolved merge conflicts"
        if self.branch is None:
            return "HEAD is detached (the hub is not on a branch)"
        return None


def open_hub(root: Path, log: HookLog) -> Optional[Git]:
    git = Git(root)
    result = git.run("rev-parse", "--show-toplevel")
    if not result.ok:
        log.write(f"hub {root} is not a git work tree, so nothing is committed ({result.describe()})")
        return None
    toplevel = Path(result.stdout.strip())
    if not _same_directory(toplevel, root):
        log.write(
            f"hub {root} is inside the git repository at {toplevel} rather than being its root; "
            "refusing to commit to that repository"
        )
        return None
    return git


def read_state(git: Git, log: HookLog) -> Optional[RepoState]:
    git_dir = git.run("rev-parse", "--absolute-git-dir")
    status = git.run("--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    for result in (git_dir, status):
        if not result.ok:
            log.write(f"cannot read repository state: {result.describe()}")
            return None
    branch = git.run("symbolic-ref", "--quiet", "--short", "HEAD")
    directory = Path(git_dir.stdout.strip())
    return RepoState(
        git_dir=directory,
        branch=branch.stdout.strip() if branch.ok else None,
        operation=_operation_in_progress(directory),
        changes=_parse_status(status.stdout),
    )


def _operation_in_progress(git_dir: Path) -> Optional[str]:
    for marker, operation in OPERATION_MARKERS:
        if (git_dir / marker).exists():
            return operation
    return None


def _parse_status(output: str) -> tuple[Change, ...]:
    return tuple(
        Change(path=record[3:], staged=record[0] not in " ?", unmerged=record[:2] in UNMERGED_CODES)
        for record in output.split("\0")
        if len(record) > 3
    )


def _same_directory(first: Path, second: Path) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False
