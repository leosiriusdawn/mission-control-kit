"""Locate the hub's own git repository and read its state as typed values."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from git_cli import Git, GitResult

OPERATION_MARKERS = (
    ("MERGE_HEAD", "merge"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("sequencer", "cherry-pick or revert"),
)
RUNTIME_DIR = "hub-hooks"
ORDINARY_FIELDS = 9
UNMERGED_FIELDS = 11


@dataclass(frozen=True)
class Change:
    path: str
    staged: bool
    unmerged: bool
    nested_repository: bool
    untracked: bool
    added: bool
    unstaged: bool


@dataclass(frozen=True)
class RepoState:
    git_dir: Path
    branch: Optional[str]
    has_commits: bool
    operation: Optional[str]
    changes: tuple[Change, ...]
    tracked: tuple[str, ...]

    @property
    def index_lock(self) -> Path:
        return self.git_dir / "index.lock"

    def commit_blocker(self) -> Optional[str]:
        conflicted = sum(1 for change in self.changes if change.unmerged)
        return _blocker(self.operation, conflicted, self.branch)


@dataclass(frozen=True)
class Hub:
    git: Git
    git_dir: Path

    @property
    def runtime_dir(self) -> Path:
        """Where the hooks keep their own state: inside the git directory, so none of it can ever be staged."""
        return self.git_dir / RUNTIME_DIR


def open_hub(root: Path) -> Union[Hub, str]:
    """The hub's own repository, or why there is none (the reason is returned, since no log exists yet)."""
    git = Git.open(root)
    toplevel = git.run("rev-parse", "--show-toplevel")
    if not toplevel.ok:
        return f"hub {root} is not a git work tree, so nothing is committed ({toplevel.describe()})"
    if not _same_directory(Path(toplevel.stdout.strip()), root):
        return f"hub {root} is inside the git repository at {toplevel.stdout.strip()} rather than its root; not committing"
    git_dir = git.run("rev-parse", "--absolute-git-dir")
    if not git_dir.ok:
        return f"cannot locate the git directory of {root}: {git_dir.describe()}"
    return Hub(git, Path(git_dir.stdout.strip()))


def read_state(git: Git) -> Union[RepoState, GitResult]:
    git_dir = git.run("rev-parse", "--absolute-git-dir")
    if not git_dir.ok:
        return git_dir
    status = git.run("--no-optional-locks", "status", "--porcelain=v2", "-z", "--untracked-files=all", "--no-renames")
    if not status.ok:
        return status
    tracked = git.run("ls-files", "-z")
    if not tracked.ok:
        return tracked
    directory = Path(git_dir.stdout.strip())
    return RepoState(
        git_dir=directory,
        branch=current_branch(git),
        has_commits=has_commits(git),
        operation=_operation_in_progress(directory),
        changes=_parse_status(status.stdout),
        tracked=tuple(path for path in tracked.stdout.split("\0") if path),
    )


def has_commits(git: Git) -> bool:
    return git.run("rev-parse", "--verify", "--quiet", "HEAD^{commit}").ok


def current_branch(git: Git) -> Optional[str]:
    branch = git.run("symbolic-ref", "--quiet", "--short", "HEAD")
    return branch.stdout.strip() if branch.ok else None


def blocker_now(git: Git, git_dir: Path, expected_branch: str) -> Optional[str]:
    """Re-check, just before writing, what commit_blocker saw earlier, plus whether the branch has changed since."""
    branch = current_branch(git)
    if branch is not None and branch != expected_branch:
        return f"the hub switched from branch '{expected_branch}' to '{branch}' during the commit"
    unmerged = git.run("ls-files", "--unmerged", "-z")
    conflicted = len({record.split("\t", 1)[-1] for record in unmerged.stdout.split("\0") if record})
    return _blocker(_operation_in_progress(git_dir), conflicted, branch)


def _blocker(operation: Optional[str], conflicted: int, branch: Optional[str]) -> Optional[str]:
    if operation is not None:
        return f"a {operation} is in progress"
    if conflicted:
        return f"{conflicted} file(s) have unresolved merge conflicts"
    if branch is None:
        return "HEAD is detached (the hub is not on a branch)"
    return None


def _operation_in_progress(git_dir: Path) -> Optional[str]:
    for marker, operation in OPERATION_MARKERS:
        if (git_dir / marker).exists():
            return operation
    return None


def _parse_status(output: str) -> tuple[Change, ...]:
    changes = (_parse_record(record) for record in output.split("\0") if record)
    return tuple(change for change in changes if change is not None)


def _parse_record(record: str) -> Optional[Change]:
    kind = record[:1]
    if kind == "?":
        path = record[2:]
        return Change(
            path, staged=False, unmerged=False, nested_repository=path.endswith("/"), untracked=True, added=False,
            unstaged=True,
        )
    if kind == "1":
        fields = record.split(" ", ORDINARY_FIELDS - 1)
        if len(fields) == ORDINARY_FIELDS:
            xy, submodule, path = fields[1], fields[2], fields[-1]
            nested = submodule.startswith("S")
            return Change(
                path, xy[0] != ".", unmerged=False, nested_repository=nested, untracked=False, added=xy[0] == "A",
                unstaged=xy[1] != ".",
            )
    if kind == "u":
        fields = record.split(" ", UNMERGED_FIELDS - 1)
        if len(fields) == UNMERGED_FIELDS:
            return Change(
                fields[-1], True, unmerged=True, nested_repository=False, untracked=False, added=False, unstaged=True
            )
    return None


def _same_directory(first: Path, second: Path) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False
