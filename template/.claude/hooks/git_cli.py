"""Run git in one repository, non-interactively and with a hard time bound, returning the outcome as a value."""

import contextlib
import os
import re
import signal
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

QUERY_TIMEOUT = 20.0
KILL_GRACE = 2.0
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
REPOSITORY_OVERRIDES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)
NO_PROMPTS = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS": "",
    "SSH_ASKPASS_REQUIRE": "never",
    "GCM_INTERACTIVE": "never",
}
USER_SSH_SETTINGS = ("GIT_SSH_COMMAND", "GIT_SSH")
BATCH_SSH = "ssh -o BatchMode=yes"
URL_USERINFO = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*://)[^/@\s'\"]+@")
REDACTED_USERINFO = "***@"


@dataclass(frozen=True)
class GitResult:
    args: tuple[str, ...]
    returncode: Optional[int]
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def command(self) -> str:
        return redact_credentials("git " + " ".join(self.args))

    @property
    def error(self) -> str:
        if self.returncode is None:
            return redact_credentials(self.stderr)
        return redact_credentials(f"exit {self.returncode}: {self.stderr.strip()}")

    def describe(self) -> str:
        return f"{self.command}: {self.error}"


@dataclass(frozen=True)
class Git:
    root: Path
    env: Mapping[str, str] = field(repr=False)

    @classmethod
    def open(cls, root: Path) -> "Git":
        quiet = Git(root, _quiet_environment())
        if any(name in quiet.env for name in USER_SSH_SETTINGS) or quiet.run("config", "--get", "core.sshCommand").ok:
            return quiet
        return Git(root, {**quiet.env, "GIT_SSH_COMMAND": BATCH_SSH})

    def run(self, *args: str, timeout: float = QUERY_TIMEOUT, stdin: str = "") -> GitResult:
        try:
            process = subprocess.Popen(
                ["git", *args],
                cwd=self.root,
                env=dict(self.env),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=sys.platform != "win32",
                creationflags=NO_WINDOW,
            )
        except OSError as error:
            return GitResult(args, None, "", f"could not start git: {error}")
        try:
            out, err = process.communicate(_encode(stdin), timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_tree(process)
            return GitResult(args, None, "", f"timed out after {timeout:.0f}s and was stopped")
        return GitResult(args, process.returncode, _decode(out), _decode(err))


def redact_credentials(text: str) -> str:
    """Replace the user:secret@ part of every URL in text, so tokens never reach a log, a record or Claude."""
    return URL_USERINFO.sub(lambda match: match.group("scheme") + REDACTED_USERINFO, text)


def _quiet_environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in REPOSITORY_OVERRIDES}
    env.update(NO_PROMPTS)
    return env


def _stop_tree(process: "subprocess.Popen[bytes]") -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
            creationflags=NO_WINDOW,
        )
    else:
        _signal_group(process.pid, signal.SIGTERM)
        try:
            process.wait(KILL_GRACE)
        except subprocess.TimeoutExpired:
            _signal_group(process.pid, signal.SIGKILL)
    try:
        process.communicate(timeout=KILL_GRACE)
    except subprocess.TimeoutExpired:
        process.kill()


def _signal_group(group: int, signum: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(group, signum)


def _encode(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def _decode(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape")
