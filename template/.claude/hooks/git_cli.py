"""Run git in one repository with a hard time bound, returning the outcome as a value."""

import contextlib
import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

LOCAL_TIMEOUT = 20.0
KILL_GRACE = 2.0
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


@dataclass(frozen=True)
class GitResult:
    args: tuple[str, ...]
    returncode: Optional[int]
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def describe(self) -> str:
        command = "git " + " ".join(self.args)
        if self.returncode is None:
            return f"{command}: {self.stderr}"
        return f"{command}: exit {self.returncode}: {self.stderr.strip()}"


@dataclass(frozen=True)
class Git:
    root: Path

    def run(self, *args: str, timeout: float = LOCAL_TIMEOUT, stdin: str = "") -> GitResult:
        try:
            process = subprocess.Popen(
                ["git", *args],
                cwd=self.root,
                env=_environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=sys.platform != "win32",
            )
        except OSError as error:
            return GitResult(args, None, "", f"could not start git: {error}")
        try:
            out, err = process.communicate(_encode(stdin), timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_tree(process)
            return GitResult(args, None, "", f"timed out after {timeout:g}s and was stopped")
        return GitResult(args, process.returncode, _decode(out), _decode(err))


def _environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in REPOSITORY_OVERRIDES}
    env["GIT_TERMINAL_PROMPT"] = "0"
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
