"""Real-git fixtures for driving the hub hooks through their command line: a hub, its origin, and a second machine."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Optional, Union

KIT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = KIT_ROOT / "template"
HOOKS = Path(".claude") / "hooks"
LAUNCHER = HOOKS / "run"
HOOK_PROGRAM = HOOKS / "hub_hook.py"
RUNTIME = Path(".git") / "hub-hooks"
HOOK_LOG = RUNTIME / "hooks.log"
SYNC_STATUS = RUNTIME / "sync-status.json"
BRANCH = "main"
START = "2026-03-01T12:00:00.000Z"
ARCHIVE_FOLDER = Path("transcripts") / "2026" / "03"
HOOK_TIMEOUT = 120
GIT_REPOSITORY_VARIABLES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)

Payload = Union[dict[str, Any], str, None]


class World:
    """A temp directory holding origin.git, the hub under test, another machine's clone, and Claude's transcript folder."""

    def __init__(self, with_origin: bool = True, publish: bool = True) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="hub hooks "))
        self.home = self.base / "home dir"
        self.home.mkdir()
        (self.home / ".gitconfig").write_text("")
        self.env = _isolated_environment(self.home)
        self.origin = self.base / "origin.git"
        self.hub = self.base / "my hub"
        self.other = self.base / "other machine"
        self.sources = self.base / "claude home" / "projects" / "-my hub"
        self.sources.mkdir(parents=True)
        self._create_hub(with_origin, publish)

    def close(self) -> None:
        if sys.version_info >= (3, 12):
            shutil.rmtree(self.base, onexc=_make_writable_and_retry)
        else:
            shutil.rmtree(self.base, onerror=_make_writable_and_retry)

    def git(self, repo: Path, *args: str, check: bool = True, stdin: str = "") -> str:
        result = subprocess.run(
            ["git", *args], cwd=repo, env=self.env, input=stdin.encode(), capture_output=True, check=False
        )
        if check and result.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} in {repo} failed: {result.stderr.decode(errors='replace')}")
        return result.stdout.decode("utf-8", "replace").strip()

    def run_hook(
        self, event: str, payload: Payload = None, *flags: str, hub: Optional[Path] = None
    ) -> "subprocess.CompletedProcess[bytes]":
        command = [sys.executable, "-B", str((hub or self.hub) / HOOK_PROGRAM), event, *flags]
        return self._run(command, payload, hub)

    def run_launcher(
        self, event: str, payload: Payload = None, launcher: Optional[Path] = None, path_prefix: Optional[Path] = None
    ) -> "subprocess.CompletedProcess[bytes]":
        sh = shutil.which("sh")
        assert sh is not None
        env = dict(self.env)
        if path_prefix is not None:
            env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
        return self._run([sh, str(launcher or self.hub / LAUNCHER), event], payload, None, env)

    def start_hook(self, event: str, payload: Payload = None, *flags: str) -> "subprocess.Popen[bytes]":
        """Start a hook without waiting for it; finish it with communicate()."""
        descriptor, stdin_name = tempfile.mkstemp(dir=self.base, suffix=".json")
        with os.fdopen(descriptor, "wb") as stdin_file:
            stdin_file.write(_payload_bytes(payload))
        with open(stdin_name, "rb") as stdin:
            return subprocess.Popen(
                [sys.executable, "-B", str(self.hub / HOOK_PROGRAM), event, *flags],
                cwd=self.hub, env=self.env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )

    def _run(
        self, command: list[str], payload: Payload, cwd: Optional[Path], env: Optional[dict[str, str]] = None
    ) -> "subprocess.CompletedProcess[bytes]":
        return subprocess.run(
            command,
            cwd=cwd or self.hub,
            env=env or self.env,
            input=_payload_bytes(payload),
            capture_output=True,
            timeout=HOOK_TIMEOUT,
            check=False,
        )

    def backdate_failures(self, activity: str, seconds: float) -> None:
        """Move the start of a recorded run of failures into the past, as os.utime ages a file."""
        path = self.hub / SYNC_STATUS
        status = json.loads(path.read_text(encoding="utf-8"))
        status[activity]["failing_since"] -= seconds
        path.write_text(json.dumps(status), encoding="utf-8")

    def hook_log(self) -> str:
        path = self.hub / HOOK_LOG
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def head(self, repo: Path) -> str:
        return self.git(repo, "rev-parse", "HEAD")

    def origin_head(self) -> str:
        return self.git(self.origin, "rev-parse", BRANCH)

    def origin_branches(self) -> list[str]:
        return self.git(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads/").splitlines()

    def status(self, repo: Path) -> str:
        return self.git(repo, "status", "--porcelain")

    def gitlinks(self, repo: Path) -> list[str]:
        return [line for line in self.git(repo, "ls-files", "-s").splitlines() if line.startswith("160000")]

    def nested_repository(self, relative: str, with_commit: bool) -> Path:
        path = self.hub / relative
        path.mkdir(parents=True)
        self.git(path, "init", "-q", "-b", BRANCH)
        if with_commit:
            self.commit_file(path, "inner.md", "inner\n")
        return path

    def subjects(self, repo: Path) -> list[str]:
        return self.git(repo, "log", "--format=%s").splitlines()

    def tracked(self, repo: Path) -> list[str]:
        return self.git(repo, "ls-files", "-z").split("\0")

    def commit_file(self, repo: Path, relative: str, text: str, push: bool = False) -> str:
        write(repo / relative, text)
        self.git(repo, "add", "--", relative)
        self.git(repo, "commit", "-q", "-m", f"edit {relative}")
        if push:
            self.git(repo, "push", "-q", "origin", BRANCH)
        return self.head(repo)

    def clone_other(self) -> None:
        self.git(self.base, "clone", "-q", str(self.origin), str(self.other))

    def _create_hub(self, with_origin: bool, publish: bool) -> None:
        copy_template(self.hub)
        self.git(self.hub, "init", "-q", "-b", BRANCH)
        if publish:
            self.git(self.hub, "add", "-A")
            self.git(self.hub, "commit", "-q", "-m", "hub skeleton")
        if with_origin:
            self.git(self.base, "init", "-q", "--bare", "-b", BRANCH, str(self.origin))
            self.git(self.hub, "remote", "add", "origin", str(self.origin))
        if with_origin and publish:
            self.git(self.hub, "push", "-q", "-u", "origin", BRANCH)


def copy_template(destination: Path) -> None:
    runtime = ("hooks.log*", "sync-status.*", "push.lock", "__pycache__")
    shutil.copytree(TEMPLATE, destination, ignore=shutil.ignore_patterns(*runtime))


def session_payload(session_id: str, transcript: Optional[Path]) -> dict[str, Any]:
    payload: dict[str, Any] = {"session_id": session_id, "hook_event_name": "SessionEnd", "reason": "other"}
    if transcript is not None:
        payload["transcript_path"] = str(transcript)
        payload["cwd"] = str(transcript.parent)
    return payload


def new_session_id(prefix: str = "") -> str:
    generated = str(uuid.uuid4())
    return prefix + generated[len(prefix):]


def write_transcript(
    folder: Path, session_id: str, turns: Sequence[tuple[str, str]] = (("user", "hello"), ("assistant", "hi there")),
    start: str = START,
) -> Path:
    path = folder / f"{session_id}.jsonl"
    lines = [json.dumps({"type": "summary", "summary": "a session"})]
    lines += [json.dumps(_message(session_id, role, text, start)) for role, text in turns]
    lines.append(json.dumps(_tool_exchange(session_id, start)))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def append_turn(transcript: Path, session_id: str, role: str, text: str) -> None:
    with open(transcript, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(_message(session_id, role, text, "2026-04-02T09:30:00.000Z")) + "\n")


def sparse_file(path: Path, size: int, age_seconds: float = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.truncate(size)
    age(path, age_seconds)


def age(path: Path, seconds: float) -> None:
    when = time.time() - seconds
    os.utime(path, (when, when))


def failing_pre_commit_hook(repo: Path, message: str) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f'#!/bin/sh\necho "{message}" >&2\nexit 1\n', encoding="utf-8")
    hook.chmod(0o755)


def case_sensitive_filesystem(folder: Path) -> bool:
    probe = folder / "case-probe-a"
    probe.write_text("")
    try:
        return not (folder / "CASE-PROBE-A").exists()
    finally:
        probe.unlink()


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def jsonl_files(root: Path) -> list[Path]:
    folder = root / "transcripts"
    return sorted(folder.rglob("*.jsonl")) if folder.exists() else []


def stub_programs(folder: Path, names: Iterable[str], real_python: Optional[str] = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        stub = folder / name
        stub.write_text('#!/bin/sh\necho "Python was not found; run without arguments to install" >&2\nexit 9009\n')
        stub.chmod(0o755)
    if real_python is not None:
        (folder / "python").symlink_to(real_python)
    return folder


def _payload_bytes(payload: Payload) -> bytes:
    return (payload if isinstance(payload, str) else json.dumps(payload or {})).encode("utf-8")


def _message(session_id: str, role: str, text: str, timestamp: str) -> dict[str, Any]:
    content: Any = text if role == "user" else [{"type": "thinking", "thinking": "private musing"}, {"type": "text", "text": text}]
    return {"type": role, "sessionId": session_id, "timestamp": timestamp, "message": {"role": role, "content": content}}


def _tool_exchange(session_id: str, timestamp: str) -> dict[str, Any]:
    return {
        "type": "user",
        "sessionId": session_id,
        "timestamp": timestamp,
        "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "tool output text"}]},
    }


def _isolated_environment(home: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in GIT_REPOSITORY_VARIABLES}
    env.update(
        HOME=str(home),
        GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="Hub Test",
        GIT_AUTHOR_EMAIL="hub-test@example.invalid",
        GIT_COMMITTER_NAME="Hub Test",
        GIT_COMMITTER_EMAIL="hub-test@example.invalid",
    )
    return env


def _make_writable_and_retry(function: Any, path: str, _info: Any) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)
