"""Compose the plain-text notes session-start hands to Claude about the hub's sync state."""

from collections.abc import Sequence

from committer import HeldOut
from remote_sync import REMOTE, Divergence

HELD_OUT_LISTED = 15


def divergence_note(divergence: Divergence) -> str:
    branch = divergence.branch
    remote_branch = f"{REMOTE}/{branch}"
    if divergence.local_only:
        state = (
            f"this machine's '{branch}' branch and {remote_branch} have diverged: "
            f"{divergence.local_only} commit(s) exist only here and {divergence.remote_only} only on {REMOTE}."
        )
    else:
        state = (
            f"{remote_branch} has {divergence.remote_only} commit(s) this machine lacks, and the automatic "
            "fast-forward was refused, usually because uncommitted edits here touch the same files."
        )
    return (
        f"Hub sync: {state} Automatic commits continue, but they cannot be pushed until this is resolved. "
        "Before any other work: commit any uncommitted changes, run "
        f"`git merge {remote_branch}`, resolve every conflict by keeping the content from both sides "
        f"(never discard either side), commit the merge, then `git push {REMOTE} {branch}`. "
        "Tell the user briefly what you merged."
    )


def blocked_note(blocker: str) -> str:
    return (
        f"Hub sync: automatic commits of this hub are paused because {blocker}. "
        "Before any other work, finish it: resolve each conflict by keeping the content from both sides, "
        "`git add` the resolved files and commit (or check out the branch if HEAD is detached), then push. "
        "Tell the user briefly what you did."
    )


def stale_lock_note(lock_path: str, minutes: int) -> str:
    return (
        f"Hub sync: automatic commits are failing because the git lock file {lock_path} has existed for "
        f"{minutes} minutes, probably left by a git process that crashed. If no git command is running, "
        "delete that file, then tell the user."
    )


def held_out_note(held: Sequence[HeldOut]) -> str:
    listed = [f"- {item.path} ({item.reason.value})" for item in held[:HELD_OUT_LISTED]]
    if len(held) > HELD_OUT_LISTED:
        listed.append(f"- and {len(held) - HELD_OUT_LISTED} more (see .claude/hooks/hooks.log)")
    heading = (
        "Hub sync: these files are being kept out of commits, so they are not backed up or shared "
        "with the user's other machines:"
    )
    remedy = (
        "Fix: rename files whose names Windows cannot use (avoid < > : \" | ? * \\, a trailing dot or "
        "space, and names such as CON, NUL, AUX, COM1, LPT1); move files over 95 MB into a gitignored "
        "media folder such as <area>/outputs/media/. Ask the user before moving or renaming anything. "
        "A session record under transcripts/ that is over 95 MB stays where it is: tell the user it "
        "exists only on this machine."
    )
    return "\n".join([heading, *listed, remedy])
