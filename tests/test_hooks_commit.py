"""turn-end and the shared commit path: commit everything the guards pass, push, never merge, never crash."""

import os
import threading
import time
import unittest

from hub_fixture import (
    HOOK_LOG,
    World,
    age,
    case_sensitive_filesystem,
    copy_template,
    failing_pre_commit_hook,
    new_session_id,
    session_payload,
    sparse_file,
    write,
    write_transcript,
)

NONPORTABLE = ("notes/what?.md", "aux.md", "drafts/trailing.", "notes/a:b.md")
OVERSIZE_BYTES = 96 * 1024 * 1024
SETTLING_SIZE_BYTES = 6 * 1024 * 1024
HOUR = 3600
LOCK_RELEASED_AFTER_SECONDS = 3.0
DETERMINISTIC_FAILURE_BOUND_SECONDS = 30.0
ROTATION_FILL_BYTES = 1100 * 1024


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

    def test_changes_already_staged_by_git_rm_and_git_mv_are_committed(self) -> None:
        hub = self.world.hub
        self.world.commit_file(hub, "notes/removed.md", "going\n")
        self.world.commit_file(hub, "inbox/moved.md", "filed\n")
        self.world.git(hub, "rm", "-q", "notes/removed.md")
        self.world.git(hub, "mv", "inbox/moved.md", "archive/moved.md")
        write(hub / "notes" / "edited after staging.md", "one\n")
        self.world.git(hub, "add", "--", "notes/edited after staging.md")
        write(hub / "notes" / "edited after staging.md", "two\n")

        self.turn_end()

        tracked = self.world.tracked(hub)
        self.assertNotIn("notes/removed.md", tracked)
        self.assertNotIn("inbox/moved.md", tracked)
        self.assertIn("archive/moved.md", tracked)
        self.assertEqual(self.world.git(hub, "show", "HEAD:notes/edited after staging.md"), "two")
        self.assertEqual(self.world.status(hub), "")
        self.assertEqual(self.world.origin_head(), self.world.head(hub))

    def test_does_not_archive_transcripts(self) -> None:
        transcript = write_transcript(self.world.sources, self.session_id)

        self.turn_end(payload=session_payload(self.session_id, transcript))

        self.assertFalse((self.world.hub / "transcripts").exists())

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
        self.assertIn("<<<<<<<", (self.world.hub / "notes" / "shared.md").read_text(encoding="utf-8"))

    def test_unreachable_remote_keeps_the_commit(self) -> None:
        self.world.git(self.world.hub, "remote", "set-url", "origin", str(self.world.base / "no such remote.git"))
        write(self.world.hub / "notes" / "offline.md", "offline\n")

        self.turn_end()

        self.assertIn("notes/offline.md", self.world.tracked(self.world.hub))

    def test_nested_repositories_are_never_staged_and_everything_else_commits(self) -> None:
        self.world.nested_repository("drafts/empty repo", with_commit=False)
        self.world.nested_repository("tools/full repo", with_commit=True)
        write(self.world.hub / "notes" / "beside.md", "beside\n")

        self.turn_end()

        tracked = self.world.tracked(self.world.hub)
        self.assertIn("notes/beside.md", tracked)
        self.assertEqual([path for path in tracked if path.startswith(("drafts/", "tools/"))], [])
        self.assertEqual(self.world.gitlinks(self.world.hub), [])

    def test_a_tracked_gitlink_is_never_updated(self) -> None:
        nested = self.world.nested_repository("tools/linked", with_commit=True)
        self.world.git(self.world.hub, "add", "tools/linked")
        self.world.git(self.world.hub, "commit", "-q", "-m", "an old gitlink")
        linked_before = self.world.git(self.world.hub, "rev-parse", "HEAD:tools/linked")
        self.world.commit_file(nested, "inner.md", "moved on\n")
        write(self.world.hub / "notes" / "beside.md", "beside\n")

        self.turn_end()

        self.assertIn("notes/beside.md", self.world.tracked(self.world.hub))
        self.assertEqual(self.world.git(self.world.hub, "rev-parse", "HEAD:tools/linked"), linked_before)

    def test_a_large_file_still_being_written_waits_until_it_settles(self) -> None:
        recording = self.world.hub / "notes" / "recording.wav"
        sparse_file(recording, SETTLING_SIZE_BYTES)
        write(self.world.hub / "notes" / "small.md", "small\n")

        self.turn_end()

        tracked = self.world.tracked(self.world.hub)
        self.assertIn("notes/small.md", tracked)
        self.assertNotIn("notes/recording.wav", tracked)
        age(recording, 2 * 60)
        self.turn_end()
        self.assertIn("notes/recording.wav", self.world.tracked(self.world.hub))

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

    @unittest.skipIf(os.name == "nt", "these names cannot be created on Windows")
    def test_nonportable_names_commit_when_allowed(self) -> None:
        for name in NONPORTABLE:
            write(self.world.hub / name, "x\n")

        self.turn_end("--allow-nonportable-names")

        tracked = self.world.tracked(self.world.hub)
        self.assertEqual([name for name in NONPORTABLE if name in tracked], list(NONPORTABLE))

    def test_names_differing_only_in_case_are_held_out_unless_allowed(self) -> None:
        if not case_sensitive_filesystem(self.world.hub):
            self.skipTest("this filesystem cannot hold names that differ only in case")
        self.world.commit_file(self.world.hub, "notes/Plan.md", "plan\n")
        for name in ("notes/plan.md", "ideas/X.md", "ideas/x.md"):
            write(self.world.hub / name, "x\n")
        write(self.world.hub / "notes/fine.md", "fine\n")

        self.turn_end()
        held_back = [name for name in ("notes/plan.md", "ideas/X.md", "ideas/x.md") if name in self.world.tracked(self.world.hub)]
        self.turn_end("--allow-nonportable-names")

        self.assertEqual(held_back, [])
        self.assertIn("notes/fine.md", self.world.tracked(self.world.hub))
        self.assertIn("ideas/x.md", self.world.tracked(self.world.hub))

    def test_names_that_are_not_utf8_are_held_out_unless_allowed(self) -> None:
        raw_name = os.fsencode(self.world.hub / "notes") + b"/caf\xe9.md"
        os.makedirs(self.world.hub / "notes", exist_ok=True)
        try:
            with open(raw_name, "wb") as handle:
                handle.write(b"x\n")
        except (OSError, UnicodeDecodeError):
            self.skipTest("this filesystem only stores valid UTF-8 names")
        write(self.world.hub / "notes" / "fine.md", "fine\n")

        self.turn_end()
        held_back = self.world.git(self.world.hub, "ls-files", "notes/")
        self.turn_end("--allow-nonportable-names")

        self.assertEqual(held_back, "notes/fine.md")
        self.assertEqual(len(self.world.git(self.world.hub, "ls-files", "notes/").splitlines()), 2)

    def test_oversize_file_is_held_out_even_when_nonportable_names_are_allowed(self) -> None:
        sparse_file(self.world.hub / "huge.bin", OVERSIZE_BYTES, age_seconds=HOUR)
        write(self.world.hub / "small.md", "small\n")

        self.turn_end("--allow-nonportable-names")

        tracked = self.world.tracked(self.world.hub)
        self.assertIn("small.md", tracked)
        self.assertNotIn("huge.bin", tracked)

    def test_waits_out_an_index_lock_another_process_releases(self) -> None:
        lock = self.world.hub / ".git" / "index.lock"
        lock.write_text("")
        release = threading.Timer(LOCK_RELEASED_AFTER_SECONDS, lock.unlink)
        self.addCleanup(release.cancel)
        write(self.world.hub / "notes" / "pending.md", "pending\n")

        release.start()
        self.turn_end()

        self.assertIn("notes/pending.md", self.world.tracked(self.world.hub))
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))

    def test_index_lock_held_throughout_defers_the_commit_without_a_partial_one(self) -> None:
        lock = self.world.hub / ".git" / "index.lock"
        lock.write_text("")
        age(lock, HOUR)
        write(self.world.hub / "notes" / "pending.md", "pending\n")
        before = self.world.head(self.world.hub)

        self.turn_end()

        self.assertEqual(self.world.head(self.world.hub), before)
        self.assertEqual(self.world.git(self.world.hub, "diff", "--cached", "--name-only"), "")
        lock.unlink()
        self.turn_end()
        self.assertIn("notes/pending.md", self.world.tracked(self.world.hub))

    def test_a_deterministic_commit_failure_gives_up_without_spending_the_retry_budget(self) -> None:
        failing_pre_commit_hook(self.world.hub, "policy says no")
        write(self.world.hub / "notes" / "refused.md", "refused\n")
        before = self.world.head(self.world.hub)

        began = time.monotonic()
        self.turn_end()
        elapsed = time.monotonic() - began

        self.assertEqual(self.world.head(self.world.hub), before)
        self.assertLess(elapsed, DETERMINISTIC_FAILURE_BOUND_SECONDS)

    def test_stdin_that_is_not_json_still_commits(self) -> None:
        write(self.world.hub / "notes" / "x.md", "x\n")

        self.turn_end(payload="this is {not json")

        self.assertRegex(self.world.subjects(self.world.hub)[0], r"^turn: \S+ unknown$")

    def test_unknown_event_exits_zero_commits_nothing_and_logs_the_event(self) -> None:
        write(self.world.hub / "notes" / "x.md", "x\n")
        before = self.world.head(self.world.hub)

        result = self.world.run_hook("pre-compact", {})

        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.world.head(self.world.hub), before)
        self.assertIn("pre-compact", self.world.hook_log())

    def test_log_rotates_at_its_size_limit(self) -> None:
        log = self.world.hub / HOOK_LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(b"x" * ROTATION_FILL_BYTES)

        self.turn_end(payload="not json, so something is logged")

        rotated = log.with_name(log.name + ".1")
        self.assertGreaterEqual(rotated.stat().st_size, ROTATION_FILL_BYTES)
        self.assertLess(log.stat().st_size, ROTATION_FILL_BYTES)

    def test_runtime_state_never_reaches_a_commit_even_without_gitignore_lines(self) -> None:
        self.world.commit_file(self.world.hub, ".gitignore", "")
        self.world.git(self.world.hub, "remote", "set-url", "origin", str(self.world.base / "no such remote.git"))
        for number in range(3):
            write(self.world.hub / "notes" / f"{number}.md", "x\n")
            self.turn_end(payload="not json, so something is logged")
        self.world.run_hook("session-start", {})

        committed = self.world.git(self.world.hub, "log", "--all", "--format=", "--name-only").splitlines()
        self.assertEqual([path for path in committed if path.startswith(".claude/hooks/") and not path.endswith(".py")
                          and not path.endswith("/run")], [])
        self.assertEqual(self.world.git(self.world.hub, "status", "--porcelain", "--", ".claude"), "")
        self.assertIn("notes/2.md", committed)

    def test_a_large_file_with_a_future_timestamp_is_not_deferred(self) -> None:
        clip = self.world.hub / "notes" / "clip.mov"
        sparse_file(clip, SETTLING_SIZE_BYTES, age_seconds=-24 * HOUR)

        self.turn_end()

        self.assertIn("notes/clip.mov", self.world.tracked(self.world.hub))

    def test_gitattributes_union_merges_decision_logs_at_any_depth_and_never_converts_text(self) -> None:
        attributes = self.world.git(self.world.hub, "check-attr", "merge", "text", "--", "a/b/decisions.md", "x.jsonl")

        self.assertEqual(
            attributes.splitlines(),
            ["a/b/decisions.md: merge: union", "a/b/decisions.md: text: unset", "x.jsonl: merge: unspecified", "x.jsonl: text: unset"],
        )


class ConcurrentHooksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)

    def test_overlapping_session_end_and_turn_end_converge(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id)
        for number in range(40):
            write(self.world.hub / "notes" / f"note {number}.md", f"{number}\n")

        processes = [
            self.world.start_hook("session-end", session_payload(session_id, transcript)),
            self.world.start_hook("turn-end", {"session_id": new_session_id()}),
            self.world.start_hook("turn-end", {"session_id": new_session_id()}),
        ]
        for process in processes:
            process.communicate(timeout=120)
        exit_codes = [process.returncode for process in processes]

        self.assertEqual(exit_codes, [0, 0, 0])
        self.assertEqual(self.world.status(self.world.hub), "")
        self.assertEqual(self.world.git(self.world.hub, "rev-list", "--min-parents=2", "HEAD"), "")
        self.world.git(self.world.hub, "fsck", "--no-progress")
        self.assertFalse((self.world.hub / ".git" / "index.lock").exists())
        self.world.run_hook("turn-end", {})
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))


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
        copy_template(nested)
        write(nested / "notes" / "stray.md", "stray\n")
        before = self.world.head(enclosing)

        result = self.world.run_hook("turn-end", {}, hub=nested)

        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.world.head(enclosing), before)
        self.assertNotIn("copied hub/notes/stray.md", self.world.tracked(enclosing))


if __name__ == "__main__":
    unittest.main()
