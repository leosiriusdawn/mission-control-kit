"""session-start: fetch, fast-forward when strictly behind, and otherwise tell Claude what needs a human-grade merge."""

import os
import socket
import time
import unittest

from hub_fixture import World, age, new_session_id, write

BRIEF_LIMIT = 1500
HANG_BOUND_SECONDS = 60
HOUR = 3600


class SessionStartTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)
        self.world.clone_other()

    def session_start(self, *flags: str) -> str:
        result = self.world.run_hook("session-start", {"session_id": new_session_id(), "source": "startup"}, *flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode("utf-8")

    def test_says_nothing_when_in_step(self) -> None:
        self.assertEqual(self.session_start(), "")

    def test_fast_forwards_when_strictly_behind(self) -> None:
        theirs = self.world.commit_file(self.world.other, "notes/theirs.md", "theirs\n", push=True)

        output = self.session_start()

        self.assertEqual(output, "")
        self.assertEqual(self.world.head(self.world.hub), theirs)
        self.assertTrue((self.world.hub / "notes" / "theirs.md").exists())

    def test_reports_divergence_without_merging(self) -> None:
        self.world.commit_file(self.world.other, "notes/theirs.md", "theirs\n", push=True)
        self.world.commit_file(self.world.other, "notes/theirs2.md", "theirs\n", push=True)
        mine = self.world.commit_file(self.world.hub, "notes/mine.md", "mine\n")

        output = self.session_start()

        self.assertEqual(self.world.head(self.world.hub), mine)
        self.assertIn("1 commit(s) exist only here and 2 only on origin", output)
        self.assertIn("git merge origin/main", output)
        self.assertIn("keeping the content from both sides", output)
        self.assertLess(len(output), BRIEF_LIMIT)

    def test_reports_a_refused_fast_forward_and_keeps_local_edits(self) -> None:
        self.world.commit_file(self.world.other, "notes/shared.md", "their version\n", push=True)
        write(self.world.hub / "notes" / "shared.md", "my uncommitted version\n")

        output = self.session_start()

        self.assertIn("fast-forward was refused", output)
        self.assertIn("git merge origin/main", output)
        self.assertEqual((self.world.hub / "notes" / "shared.md").read_text(encoding="utf-8"), "my uncommitted version\n")

    def test_reports_an_unfinished_merge(self) -> None:
        self.world.commit_file(self.world.other, "notes/shared.md", "their line\n", push=True)
        self.world.commit_file(self.world.hub, "notes/shared.md", "my line\n")
        self.world.git(self.world.hub, "fetch", "-q", "origin")
        self.world.git(self.world.hub, "merge", "origin/main", check=False)

        output = self.session_start()

        self.assertIn("automatic commits of this hub are paused because a merge is in progress", output)

    def test_reports_a_stale_index_lock(self) -> None:
        lock = self.world.hub / ".git" / "index.lock"
        lock.write_text("")
        age(lock, HOUR)

        output = self.session_start()

        self.assertIn("index.lock has existed for 60 minutes", output)

    @unittest.skipIf(os.name == "nt", "these names cannot be created on Windows")
    def test_lists_files_held_out_of_commits(self) -> None:
        write(self.world.hub / "notes" / "what?.md", "x\n")
        with open(self.world.hub / "huge.bin", "wb") as handle:
            handle.truncate(96 * 1024 * 1024)

        output = self.session_start()

        self.assertIn("- notes/what?.md (name is not valid on Windows)", output)
        self.assertIn("- huge.bin (larger than 95 MB)", output)
        self.assertNotIn("what?.md", self.session_start("--allow-nonportable-names"))

    def test_unresponsive_remote_is_abandoned_within_the_fetch_bound(self) -> None:
        silent = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(silent.close)
        silent.bind(("127.0.0.1", 0))
        silent.listen(8)
        port = silent.getsockname()[1]
        self.world.git(self.world.hub, "remote", "set-url", "origin", f"git://127.0.0.1:{port}/hub.git")

        began = time.monotonic()
        output = self.session_start()
        elapsed = time.monotonic() - began

        self.assertEqual(output, "")
        self.assertLess(elapsed, HANG_BOUND_SECONDS)
        self.assertIn("timed out after 8s", self.world.hook_log())


if __name__ == "__main__":
    unittest.main()
