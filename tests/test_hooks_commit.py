"""turn-end and the shared commit path: commit everything but guarded files, push, never merge, never crash."""

import os
import re
import shutil
import subprocess
import sys
import unittest

from hub_fixture import HOOK_PROGRAM, TEMPLATE, World, new_session_id, session_payload, write, write_transcript

NONPORTABLE = ("notes/what?.md", "aux.md", "drafts/trailing.", "notes/a:b.md")
OVERSIZE_BYTES = 96 * 1024 * 1024


class TurnEndTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)
        self.session_id = new_session_id()

    def turn_end(self, *flags: str, payload=None) -> None:
        result = self.world.run_hook("turn-end", payload or {"session_id": self.session_id}, *flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_commits_all_changes_and_pushes(self) -> None:
        write(self.world.hub / "notes" / "with space.md", "text\n")

        self.turn_end()

        self.assertRegex(self.world.subjects(self.world.hub)[0], rf"^turn: \d{{4}}-\d{{2}}-\d{{2}} {self.session_id[:8]}$")
        self.assertIn("notes/with space.md", self.world.tracked(self.world.hub))
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))

    def test_does_not_archive_transcripts(self) -> None:
        transcript = write_transcript(self.world.sources, self.session_id)

        self.turn_end(payload=session_payload(self.session_id, transcript))

        self.assertFalse((self.world.hub / "transcripts").exists())

    def test_push_rejected_because_other_machine_pushed_first_is_left_unmerged(self) -> None:
        self.world.clone_other()
        theirs = self.world.commit_file(self.world.other, "notes/theirs.md", "theirs\n", push=True)
        write(self.world.hub / "notes" / "mine.md", "mine\n")

        self.turn_end()

        self.assertEqual(self.world.origin_head(), theirs)
        self.assertIn("notes/mine.md", self.world.tracked(self.world.hub))
        parents = self.world.git(self.world.hub, "rev-list", "--parents", "-n", "1", "HEAD").split()
        self.assertEqual(len(parents), 2, "the local commit must have exactly one parent: no merge commit")
        self.assertIn("push failed", self.world.hook_log())

    def test_merge_in_progress_blocks_commit(self) -> None:
        self.world.clone_other()
        self.world.commit_file(self.world.other, "notes/shared.md", "their line\n", push=True)
        self.world.commit_file(self.world.hub, "notes/shared.md", "my line\n")
        self.world.git(self.world.hub, "fetch", "-q", "origin")
        self.world.git(self.world.hub, "merge", "origin/main", check=False)
        before = self.world.head(self.world.hub)

        self.turn_end()

        self.assertEqual(self.world.head(self.world.hub), before)
        self.assertTrue((self.world.hub / ".git" / "MERGE_HEAD").exists())
        self.assertIn("merge is in progress", self.world.hook_log())

    def test_index_lock_held_by_another_process_defers_the_commit(self) -> None:
        lock = self.world.hub / ".git" / "index.lock"
        lock.write_text("")
        write(self.world.hub / "notes" / "pending.md", "pending\n")
        before = self.world.head(self.world.hub)

        self.turn_end()

        self.assertEqual(self.world.head(self.world.hub), before)
        self.assertEqual(self.world.git(self.world.hub, "diff", "--cached", "--name-only"), "")
        self.assertIn("index.lock is held by another process", self.world.hook_log())
        lock.unlink()
        self.turn_end()
        self.assertIn("notes/pending.md", self.world.tracked(self.world.hub))

    def test_unreachable_remote_is_logged_and_the_commit_kept(self) -> None:
        self.world.git(self.world.hub, "remote", "set-url", "origin", str(self.world.base / "no such remote.git"))
        write(self.world.hub / "notes" / "offline.md", "offline\n")

        self.turn_end()

        self.assertIn("notes/offline.md", self.world.tracked(self.world.hub))
        self.assertIn("push failed", self.world.hook_log())

    @unittest.skipIf(os.name == "nt", "these names cannot be created on Windows")
    def test_nonportable_names_are_held_out_even_when_already_staged(self) -> None:
        for name in NONPORTABLE:
            write(self.world.hub / name, "x\n")
        write(self.world.hub / "notes" / "fine.md", "fine\n")
        self.world.git(self.world.hub, "add", "--", "aux.md")

        self.turn_end()

        tracked = self.world.tracked(self.world.hub)
        self.assertIn("notes/fine.md", tracked)
        self.assertEqual([name for name in NONPORTABLE if name in tracked], [])
        self.assertIn("aux.md (name is not valid on Windows)", self.world.hook_log())

    @unittest.skipIf(os.name == "nt", "these names cannot be created on Windows")
    def test_nonportable_names_commit_when_allowed(self) -> None:
        for name in NONPORTABLE:
            write(self.world.hub / name, "x\n")

        self.turn_end("--allow-nonportable-names")

        tracked = self.world.tracked(self.world.hub)
        self.assertEqual([name for name in NONPORTABLE if name in tracked], list(NONPORTABLE))

    def test_oversize_file_is_held_out_even_when_nonportable_names_are_allowed(self) -> None:
        with open(self.world.hub / "huge.bin", "wb") as handle:
            handle.truncate(OVERSIZE_BYTES)
        write(self.world.hub / "small.md", "small\n")

        self.turn_end("--allow-nonportable-names")

        tracked = self.world.tracked(self.world.hub)
        self.assertIn("small.md", tracked)
        self.assertNotIn("huge.bin", tracked)
        self.assertIn("huge.bin (larger than 95 MB)", self.world.hook_log())

    def test_stdin_that_is_not_json_is_logged_and_the_turn_still_commits(self) -> None:
        write(self.world.hub / "notes" / "x.md", "x\n")

        self.turn_end(payload="this is {not json")

        self.assertIn("hook stdin is not JSON", self.world.hook_log())
        self.assertRegex(self.world.subjects(self.world.hub)[0], r"^turn: \S+ unknown$")

    def test_unknown_event_exits_zero_and_is_logged(self) -> None:
        result = self.world.run_hook("pre-compact", {})

        self.assertEqual(result.returncode, 0)
        self.assertIn("bad arguments", self.world.hook_log())

    def test_gitattributes_union_merges_decision_logs_at_any_depth_and_never_converts_text(self) -> None:
        attributes = self.world.git(self.world.hub, "check-attr", "merge", "text", "--", "a/b/decisions.md", "x.jsonl")

        self.assertEqual(
            attributes.splitlines(),
            ["a/b/decisions.md: merge: union", "a/b/decisions.md: text: unset", "x.jsonl: merge: unspecified", "x.jsonl: text: unset"],
        )


class NoOriginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World(with_origin=False)
        self.addCleanup(self.world.close)

    def test_every_event_works_without_a_remote(self) -> None:
        session_id = new_session_id()
        write(self.world.hub / "notes" / "local.md", "local\n")
        transcript = write_transcript(self.world.sources, session_id)

        start = self.world.run_hook("session-start", {"session_id": session_id})
        turn = self.world.run_hook("turn-end", {"session_id": session_id})
        end = self.world.run_hook("session-end", session_payload(session_id, transcript))

        self.assertEqual([start.returncode, turn.returncode, end.returncode], [0, 0, 0])
        self.assertEqual(start.stdout, b"")
        self.assertIn("notes/local.md", self.world.tracked(self.world.hub))
        self.assertTrue(any(path.endswith(f"{session_id[:8]}.jsonl") for path in self.world.tracked(self.world.hub)))


class HubInsideAnotherRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World(with_origin=False)
        self.addCleanup(self.world.close)

    def test_hub_without_its_own_repository_never_commits_to_an_enclosing_one(self) -> None:
        enclosing = self.world.hub
        nested = enclosing / "copied hub"
        shutil.copytree(TEMPLATE, nested, ignore=shutil.ignore_patterns("hooks.log", "__pycache__"))
        write(nested / "notes" / "stray.md", "stray\n")
        before = self.world.head(enclosing)

        result = subprocess.run(
            [sys.executable, str(nested / HOOK_PROGRAM), "turn-end"],
            input=b"{}", env=self.world.env, cwd=nested, capture_output=True, check=False,
        )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.world.head(enclosing), before)
        log = (nested / ".claude" / "hooks" / "hooks.log").read_text(encoding="utf-8")
        self.assertTrue(re.search(r"refusing to commit to that repository", log), log)


if __name__ == "__main__":
    unittest.main()
