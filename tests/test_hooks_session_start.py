"""session-start: fetch, fast-forward when strictly behind, and otherwise tell Claude what needs attention."""

import os
import socket
import time
import unittest
from pathlib import Path
from typing import Optional

from hub_fixture import (
    BRANCH,
    SYNC_STATUS,
    World,
    age,
    copy_template,
    failing_pre_commit_hook,
    new_session_id,
    sparse_file,
    write,
)

BRIEF_LIMIT = 1500
HANG_BOUND_SECONDS = 60
HOUR = 3600
MINUTE = 60
PERSISTENT_FAILURES = 3


class SessionStartTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)
        self.world.clone_other()

    def session_start(self, *flags: str, hub: Optional[Path] = None) -> str:
        payload = {"session_id": new_session_id(), "source": "startup"}
        result = self.world.run_hook("session-start", payload, *flags, hub=hub)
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
        self.assertLess(len(output), BRIEF_LIMIT)

    def test_reports_a_refused_fast_forward_and_keeps_local_edits(self) -> None:
        self.world.commit_file(self.world.other, "notes/shared.md", "their version\n", push=True)
        write(self.world.hub / "notes" / "shared.md", "my uncommitted version\n")

        output = self.session_start()

        self.assertIn("fast-forward was refused", output)
        self.assertEqual((self.world.hub / "notes" / "shared.md").read_text(encoding="utf-8"), "my uncommitted version\n")

    def test_reports_an_unfinished_merge(self) -> None:
        self.world.commit_file(self.world.other, "notes/shared.md", "their line\n", push=True)
        self.world.commit_file(self.world.hub, "notes/shared.md", "my line\n")
        self.world.git(self.world.hub, "fetch", "-q", "origin")
        self.world.git(self.world.hub, "merge", "origin/main", check=False)

        output = self.session_start()

        self.assertIn("paused because a merge is in progress", output)

    def test_reports_a_stale_index_lock(self) -> None:
        lock = self.world.hub / ".git" / "index.lock"
        lock.write_text("")
        age(lock, HOUR)

        output = self.session_start()

        self.assertIn("index.lock has existed for 60 minutes", output)

    def test_reports_a_branch_origin_does_not_have_and_names_origins_branches(self) -> None:
        self.world.git(self.world.hub, "switch", "-q", "-c", "drafts")

        output = self.session_start()

        self.assertIn("on branch 'drafts', but origin has no branch of that name (it has 'main')", output)
        self.assertLess(len(output), BRIEF_LIMIT)

    def test_a_folder_set_up_without_cloning_is_told_to_clone_not_merge(self) -> None:
        second = self.world.base / "second machine"
        copy_template(second)
        self.world.git(second, "init", "-q", "-b", BRANCH)
        self.world.git(second, "remote", "add", "origin", str(self.world.origin))

        output = self.session_start(hub=second)

        self.assertIn("this folder was not cloned from the hub's remote", output)
        self.assertIn("has no commits of its own", output)
        self.assertNotIn("git merge", output)
        self.assertLess(len(output), BRIEF_LIMIT)

    def test_unrelated_histories_are_told_to_clone_not_merge(self) -> None:
        second = self.world.base / "second machine"
        copy_template(second)
        self.world.git(second, "init", "-q", "-b", BRANCH)
        self.world.commit_file(second, "notes/own.md", "own root\n")
        self.world.git(second, "remote", "add", "origin", str(self.world.origin))

        output = self.session_start(hub=second)

        self.assertIn("this folder was not cloned from the hub's remote", output)
        self.assertNotIn("git merge", output)

    def test_lists_files_held_out_of_commits(self) -> None:
        self.world.nested_repository("tools/other project", with_commit=True)
        sparse_file(self.world.hub / "huge.bin", 96 * 1024 * 1024, age_seconds=HOUR)
        sparse_file(self.world.hub / "recording.wav", 6 * 1024 * 1024)

        output = self.session_start()

        self.assertIn("- tools/other project/ (a separate git repository inside the hub)", output)
        self.assertIn("- huge.bin (larger than 95 MB)", output)
        self.assertNotIn("recording.wav", output)

    @unittest.skipIf(os.name == "nt", "these names cannot be created on Windows")
    def test_lists_nonportable_names_unless_allowed(self) -> None:
        write(self.world.hub / "notes" / "what?.md", "x\n")

        self.assertIn("- notes/what?.md (name is not valid on Windows)", self.session_start())
        self.assertNotIn("what?.md", self.session_start("--allow-nonportable-names"))

    def test_reports_commits_failing_several_times_running_only_once_ten_minutes_have_passed(self) -> None:
        failing_pre_commit_hook(self.world.hub, "pre-commit check rejected the change")
        write(self.world.hub / "notes" / "x.md", "x\n")
        for _ in range(PERSISTENT_FAILURES):
            self.world.run_hook("turn-end", {})

        quickly = self.session_start()
        self.world.backdate_failures("commit", 11 * MINUTE)
        later = self.session_start()

        self.assertNotIn("Hub sync: automatic commits", quickly)
        self.assertIn(f"Hub sync: automatic commits of this hub have failed {PERSISTENT_FAILURES} times", later)
        self.assertIn("git commit", later)
        self.assertIn("<<<git output\n", later)
        self.assertIn("pre-commit check rejected the change", later)

    def test_a_successful_commit_clears_the_failure_report(self) -> None:
        hook = self.world.hub / ".git" / "hooks" / "pre-commit"
        failing_pre_commit_hook(self.world.hub, "no")
        write(self.world.hub / "notes" / "x.md", "x\n")
        for _ in range(PERSISTENT_FAILURES):
            self.world.run_hook("turn-end", {})
        self.world.backdate_failures("commit", HOUR)
        hook.unlink()

        self.world.run_hook("turn-end", {})

        self.assertNotIn("Hub sync: automatic commits", self.session_start())

    def test_reports_pushes_failing_only_after_twelve_hours_and_allows_for_being_offline(self) -> None:
        self.world.git(self.world.hub, "remote", "set-url", "origin", str(self.world.base / "gone.git"))
        for number in range(PERSISTENT_FAILURES):
            write(self.world.hub / "notes" / f"{number}.md", "x\n")
            self.world.run_hook("turn-end", {})

        on_the_train = self.session_start()
        self.world.backdate_failures("push", 13 * HOUR)
        output = self.session_start()

        self.assertNotIn("Hub sync: automatic pushes", on_the_train)
        self.assertIn(f"Hub sync: automatic pushes of this hub have failed {PERSISTENT_FAILURES} times", output)
        self.assertIn("If this machine has simply been offline, nothing needs fixing", output)
        self.assertIn("git push", output)
        self.assertLess(len(output), BRIEF_LIMIT)

    @unittest.skipIf(os.name == "nt", "the refusing pre-push hook is a POSIX script")
    def test_credentials_in_a_url_never_reach_the_record_or_the_note(self) -> None:
        hook = self.world.hub / ".git" / "hooks" / "pre-push"
        refusal = "push to https://me:s3cret@example.invalid/hub.git refused"
        hook.write_text(f'#!/bin/sh\necho "{refusal}" >&2\nexit 1\n', encoding="utf-8")
        hook.chmod(0o755)
        for number in range(PERSISTENT_FAILURES):
            write(self.world.hub / "notes" / f"{number}.md", "x\n")
            self.world.run_hook("turn-end", {})
        self.world.backdate_failures("push", 13 * HOUR)

        output = self.session_start()

        self.assertIn("push to https://***@example.invalid/hub.git refused", output)
        self.assertNotIn("s3cret", output)
        self.assertNotIn("s3cret", (self.world.hub / SYNC_STATUS).read_text(encoding="utf-8"))

    def test_a_name_that_is_not_utf8_does_not_silence_the_other_notes(self) -> None:
        os.makedirs(self.world.hub / "notes", exist_ok=True)
        try:
            with open(os.fsencode(self.world.hub / "notes") + b"/caf\xe9.md", "wb") as handle:
                handle.write(b"x\n")
        except (OSError, UnicodeDecodeError):
            self.skipTest("this filesystem only stores valid UTF-8 names")
        self.world.commit_file(self.world.other, "notes/theirs.md", "theirs\n", push=True)
        self.world.commit_file(self.world.hub, "notes/mine.md", "mine\n")

        output = self.session_start()

        self.assertIn("Hub sync: this machine's 'main' branch and origin/main have diverged", output)
        self.assertIn("- notes/caf\\udce9.md (name is not valid UTF-8)", output)

    def test_an_unborn_hub_whose_remote_is_unreachable_says_so_and_makes_no_commit(self) -> None:
        unborn = World(publish=False)
        self.addCleanup(unborn.close)
        unborn.git(unborn.hub, "remote", "set-url", "origin", str(unborn.base / "unreachable.git"))

        unborn.run_hook("turn-end", {})
        result = unborn.run_hook("session-start", {})

        self.assertEqual(unborn.git(unborn.hub, "rev-parse", "--verify", "--quiet", "HEAD", check=False), "")
        self.assertIn("cannot be reached to check whether the folder should have been cloned", result.stdout.decode())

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


if __name__ == "__main__":
    unittest.main()
