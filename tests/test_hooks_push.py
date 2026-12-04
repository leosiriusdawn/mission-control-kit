"""Pushing: one push per hub at a time, only to origin's branch of the same name, and never an interactive prompt."""

import http.server
import os
import shlex
import stat
import threading
import time
import unittest
from pathlib import Path

from hub_fixture import BRANCH, World, copy_template, new_session_id, write

FIFO_WAIT_SECONDS = 60
PROMPT_FREE_BOUND_SECONDS = 30


class PushLockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes to hold a push open")
    def test_a_commit_made_while_a_push_is_in_flight_reaches_origin_without_another_run(self) -> None:
        started, release = self.world.base / "push started", self.world.base / "release push"
        os.mkfifo(started)
        os.mkfifo(release)
        held_once = self.world.base / "held once"
        hook = self.world.origin / "hooks" / "pre-receive"
        hook.write_text(
            f"#!/bin/sh\ncat >/dev/null\n[ -e {shlex.quote(str(held_once))} ] && exit 0\n"
            f": > {shlex.quote(str(held_once))}\n"
            f"echo started > {shlex.quote(str(started))}\nread line < {shlex.quote(str(release))}\n",
            encoding="utf-8",
        )
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        origin_before = self.world.origin_head()

        write(self.world.hub / "notes" / "first.md", "first\n")
        first = self.world.start_hook("turn-end", {"session_id": new_session_id()})
        self.assertEqual(_read_fifo(started), "started\n")
        write(self.world.hub / "notes" / "second.md", "second\n")
        second = self.world.run_hook("turn-end", {"session_id": new_session_id()})
        origin_while_held = self.world.origin_head()
        release.write_text("go\n")
        first.communicate(timeout=FIFO_WAIT_SECONDS)

        self.assertEqual(second.returncode, 0)
        self.assertEqual(origin_while_held, origin_before)
        self.assertIn("notes/second.md", self.world.tracked(self.world.hub))
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))


class BranchRuleTest(unittest.TestCase):
    def test_a_branch_origin_lacks_is_committed_but_never_pushed(self) -> None:
        world = World()
        self.addCleanup(world.close)
        world.git(world.hub, "switch", "-q", "-c", "drafts")
        write(world.hub / "notes" / "draft.md", "draft\n")

        world.run_hook("turn-end", {})

        self.assertIn("notes/draft.md", world.tracked(world.hub))
        self.assertEqual(world.origin_branches(), [BRANCH])

    def test_the_first_push_creates_the_branch_on_an_empty_origin(self) -> None:
        world = World(publish=False)
        self.addCleanup(world.close)

        world.run_hook("turn-end", {})

        self.assertEqual(world.origin_branches(), [BRANCH])
        self.assertEqual(world.origin_head(), world.head(world.hub))

    def test_a_folder_set_up_without_cloning_makes_no_root_commit(self) -> None:
        world = World()
        self.addCleanup(world.close)
        second = world.base / "second machine"
        copy_template(second)
        world.git(second, "init", "-q", "-b", BRANCH)
        world.git(second, "remote", "add", "origin", str(world.origin))
        origin_before = world.origin_head()

        world.run_hook("turn-end", {}, hub=second)

        self.assertEqual(world.git(second, "rev-parse", "--verify", "--quiet", "HEAD", check=False), "")
        self.assertEqual(world.origin_head(), origin_before)


class _Unauthorised(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="hub"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, format: str, *args: object) -> None:
        pass


@unittest.skipIf(os.name == "nt", "the prompt recorders are POSIX scripts")
class CredentialPromptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Unauthorised)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/hub.git"
        self.world.git(self.world.hub, "remote", "set-url", "origin", url)
        self.prompted = self.world.base / "prompted"
        prompter = _recording_script(self.world.base / "prompter.sh", self.prompted, "echo secret")
        self.world.env.update(GIT_ASKPASS=str(prompter), SSH_ASKPASS=str(prompter), DISPLAY=":0")
        self.world.git(self.world.hub, "config", "core.askPass", str(prompter))

    def test_rejected_credentials_fail_fast_without_any_prompt(self) -> None:
        write(self.world.hub / "notes" / "x.md", "x\n")

        began = time.monotonic()
        result = self.world.run_hook("turn-end", {})
        elapsed = time.monotonic() - began

        self.assertEqual(result.returncode, 0)
        self.assertIn("notes/x.md", self.world.tracked(self.world.hub))
        self.assertFalse(self.prompted.exists())
        self.assertLess(elapsed, PROMPT_FREE_BOUND_SECONDS)

    def test_stored_credentials_are_still_offered(self) -> None:
        consulted = self.world.base / "helper consulted"
        helper = _recording_script(self.world.base / "helper.sh", consulted, "echo username=me; echo password=stored")
        self.world.git(self.world.hub, "config", "credential.helper", "!" + shlex.quote(str(helper)))
        write(self.world.hub / "notes" / "x.md", "x\n")

        self.world.run_hook("turn-end", {})

        self.assertTrue(consulted.exists())
        self.assertFalse(self.prompted.exists())


def _recording_script(path: Path, marker: Path, reply: str) -> Path:
    path.write_text(f"#!/bin/sh\necho \"$@\" >> {shlex.quote(str(marker))}\n{reply}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _read_fifo(path: Path) -> str:
    received: list[str] = []
    reader = threading.Thread(target=lambda: received.append(path.read_text()), daemon=True)
    reader.start()
    reader.join(FIFO_WAIT_SECONDS)
    if not received:
        raise AssertionError(f"nothing arrived on {path} within {FIFO_WAIT_SECONDS}s")
    return received[0]


if __name__ == "__main__":
    unittest.main()
