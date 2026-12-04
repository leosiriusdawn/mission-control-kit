"""Command-line entry for the hub's Claude Code hooks: read the event and hook JSON, run it, always exit 0."""

import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Optional

from archive import ARCHIVE_DIR, parse_session_id
from events import EVENTS, Invocation
from guards import GuardPolicy
from hook_log import HookLog
from worktree import Hub, open_hub

HUB = Path(__file__).resolve().parent.parent.parent
LOG_FILE = "hooks.log"
STDIN_EXCERPT = 200


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:
        raise UsageError(message)


def main(argv: list[str]) -> int:
    log = HookLog(None, "hook")
    try:
        located = open_hub(HUB)
        repo = located if isinstance(located, Hub) else None
        log = HookLog(repo.runtime_dir / LOG_FILE if repo else None, "hook")
        if repo is None:
            log.write(str(located))
        output = _run(argv, repo, log)
        if output:
            sys.stdout.buffer.write(output.encode("utf-8", "backslashreplace") + b"\n")
            sys.stdout.flush()
    except BaseException as error:  # noqa: BLE001
        log.write(f"unexpected {type(error).__name__}: {error} (argv={argv}) {_origin(error)}")
    return 0


def _run(argv: list[str], repo: Optional[Hub], log: HookLog) -> str:
    parser = _Parser(prog="hub_hook.py")
    parser.add_argument("event", choices=sorted(EVENTS))
    parser.add_argument("--allow-nonportable-names", action="store_true")
    try:
        arguments = parser.parse_args(argv)
    except UsageError as error:
        log.write(f"bad arguments {argv}: {error}")
        return ""
    payload = _read_payload(sys.stdin.buffer.read() if sys.stdin else b"", log)
    session_id = parse_session_id(payload.get("session_id"))
    invocation = Invocation(
        hub=HUB,
        repo=repo,
        session_id=session_id,
        transcript_path=_transcript_path(payload.get("transcript_path")),
        policy=GuardPolicy(allow_nonportable_names=arguments.allow_nonportable_names, hook_written_dirs=(ARCHIVE_DIR,)),
        log=log.labelled(f"{arguments.event} {session_id[:8] if session_id else 'unknown'}"),
    )
    return EVENTS[arguments.event](invocation)


def _read_payload(data: bytes, log: HookLog) -> dict[str, Any]:
    text = data.decode("utf-8", "replace")
    try:
        payload = json.loads(text)
    except ValueError as error:
        log.write(f"hook stdin is not JSON ({error}): {text[:STDIN_EXCERPT]!r}")
        return {}
    if not isinstance(payload, dict):
        log.write(f"hook stdin is not a JSON object: {text[:STDIN_EXCERPT]!r}")
        return {}
    return payload


def _transcript_path(value: Any) -> Optional[Path]:
    return Path(value) if isinstance(value, str) and value else None


def _origin(error: BaseException) -> str:
    frames = traceback.extract_tb(error.__traceback__)
    return f"at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
