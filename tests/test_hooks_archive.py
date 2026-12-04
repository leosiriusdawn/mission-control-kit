"""session-end: transcripts archived once per session, rendered, swept up when missed, then committed and pushed."""

import unittest

from hub_fixture import (
    ARCHIVE_FOLDER,
    World,
    age,
    append_turn,
    jsonl_files,
    new_session_id,
    session_payload,
    write,
    write_transcript,
)

HOUR = 3600
LARGE_TRANSCRIPT_BYTES = 5 * 1024 * 1024


class SessionEndArchiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)

    def end_session(self, session_id: str, transcript) -> None:
        result = self.world.run_hook("session-end", session_payload(session_id, transcript))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_archives_verbatim_copy_and_conversation_render_then_pushes(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id)

        self.end_session(session_id, transcript)

        archived = self.world.hub / ARCHIVE_FOLDER / f"2026-03-01-{session_id[:8]}.jsonl"
        self.assertEqual(archived.read_bytes(), transcript.read_bytes())
        render = archived.with_suffix(".md").read_text(encoding="utf-8")
        self.assertIn("## User — 2026-03-01 12:00\n\nhello\n", render)
        self.assertIn("## Assistant — 2026-03-01 12:00\n\nhi there\n", render)
        self.assertNotIn("private musing", render)
        self.assertNotIn("tool output text", render)
        self.assertRegex(self.world.subjects(self.world.hub)[0], rf"^session: \d{{4}}-\d{{2}}-\d{{2}} {session_id[:8]}$")
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))

    def test_a_large_transcript_is_committed_by_the_session_end_that_archives_it(self) -> None:
        session_id = new_session_id()
        long_turns = tuple(("user", f"long message {number} " + "x" * 100_000) for number in range(60))
        transcript = write_transcript(self.world.sources, session_id, turns=long_turns)
        self.assertGreater(transcript.stat().st_size, LARGE_TRANSCRIPT_BYTES)

        self.end_session(session_id, transcript)

        archived = f"transcripts/2026/03/2026-03-01-{session_id[:8]}"
        tracked = self.world.tracked(self.world.hub)
        self.assertIn(f"{archived}.jsonl", tracked)
        self.assertIn(f"{archived}.md", tracked)
        self.assertEqual(self.world.status(self.world.hub), "")
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))

    def test_resumed_session_updates_its_archive_in_place(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id)
        self.end_session(session_id, transcript)
        append_turn(transcript, session_id, "user", "back again a month later")

        self.end_session(session_id, transcript)

        archives = jsonl_files(self.world.hub)
        self.assertEqual([path.name for path in archives], [f"2026-03-01-{session_id[:8]}.jsonl"])
        self.assertEqual(archives[0].read_bytes(), transcript.read_bytes())
        self.assertIn("back again a month later", archives[0].with_suffix(".md").read_text(encoding="utf-8"))

    def test_resumed_session_updates_an_archive_named_by_the_old_run_date_scheme(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id)
        old_archive = self.world.hub / "transcripts" / "2026" / "04" / f"2026-04-02-{session_id[:8]}.jsonl"
        write(old_archive, transcript.read_text(encoding="utf-8"))
        self.world.git(self.world.hub, "add", "-A")
        self.world.git(self.world.hub, "commit", "-q", "-m", "old scheme archive")
        append_turn(transcript, session_id, "user", "resumed")

        self.end_session(session_id, transcript)

        self.assertEqual(jsonl_files(self.world.hub), [old_archive])
        self.assertEqual(old_archive.read_bytes(), transcript.read_bytes())
        self.assertTrue(old_archive.with_suffix(".md").exists())

    def test_of_several_old_scheme_archives_the_largest_is_updated_and_none_deleted(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id, turns=(("user", "one"), ("assistant", "two")))
        full = transcript.read_text(encoding="utf-8")
        old = self.world.hub / "transcripts" / "2026"
        partial_latest = old / "04" / f"2026-04-20-{session_id[:8]}.jsonl"
        full_later = old / "04" / f"2026-04-02-{session_id[:8]}.jsonl"
        full_earlier = old / "03" / f"2026-03-30-{session_id[:8]}.jsonl"
        write(partial_latest, full.splitlines(keepends=True)[0])
        write(full_later, full)
        write(full_earlier, full)
        append_turn(transcript, session_id, "user", "resumed once more")

        self.end_session(session_id, transcript)

        self.assertEqual(full_later.read_bytes(), transcript.read_bytes())
        self.assertEqual(full_earlier.read_text(encoding="utf-8"), full)
        self.assertEqual(partial_latest.read_text(encoding="utf-8"), full.splitlines(keepends=True)[0])
        self.assertEqual(len(jsonl_files(self.world.hub)), 3)

    def test_session_start_archives_a_tail_written_after_session_end_without_committing(self) -> None:
        ended_id = new_session_id()
        ended = write_transcript(self.world.sources, ended_id)
        self.end_session(ended_id, ended)
        append_turn(ended, ended_id, "assistant", "the final reply, written after SessionEnd")
        age(ended, 2 * HOUR)
        head_before = self.world.head(self.world.hub)
        next_id = new_session_id()
        next_transcript = write_transcript(self.world.sources, next_id)

        start = self.world.run_hook("session-start", {"session_id": next_id, "transcript_path": str(next_transcript)})

        archive = self.world.hub / ARCHIVE_FOLDER / f"2026-03-01-{ended_id[:8]}.jsonl"
        self.assertEqual(start.returncode, 0)
        self.assertEqual(archive.read_bytes(), ended.read_bytes())
        self.assertIn("the final reply", archive.with_suffix(".md").read_text(encoding="utf-8"))
        self.assertEqual(self.world.head(self.world.hub), head_before)
        self.world.run_hook("turn-end", {"session_id": next_id})
        self.assertEqual(self.world.status(self.world.hub), "")

    def test_existing_archive_larger_than_its_source_is_never_overwritten(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id)
        self.end_session(session_id, transcript)
        archived = jsonl_files(self.world.hub)[0]
        fuller = archived.read_bytes()
        write_transcript(self.world.sources, session_id, turns=(("user", "x"),))

        self.end_session(session_id, transcript)

        self.assertEqual(archived.read_bytes(), fuller)

    def test_sessions_sharing_an_eight_character_prefix_get_separate_archives(self) -> None:
        first_id = new_session_id("abcdef12")
        second_id = new_session_id("abcdef12")
        first = write_transcript(self.world.sources, first_id, turns=(("user", "first session"),))
        second = write_transcript(self.world.sources, second_id, turns=(("user", "second session"),))
        self.end_session(first_id, first)
        first_archive = jsonl_files(self.world.hub)[0]

        self.end_session(second_id, second)

        archives = jsonl_files(self.world.hub)
        self.assertEqual(len(archives), 2)
        self.assertEqual(first_archive.read_bytes(), first.read_bytes())
        self.assertIn(f"2026-03-01-{second_id}.jsonl", [path.name for path in archives])

    def test_sweep_archives_settled_missed_sessions_and_leaves_live_ones(self) -> None:
        current_id, missed_id, live_id, nested_id = (new_session_id() for _ in range(4))
        current = write_transcript(self.world.sources, current_id)
        age(write_transcript(self.world.sources, missed_id), 2 * HOUR)
        write_transcript(self.world.sources, live_id)
        nested = self.world.sources / current_id / "subagents"
        nested.mkdir(parents=True)
        age(write_transcript(nested, nested_id), 2 * HOUR)
        age(write_transcript(self.world.sources, "agent-1234abcd"), 2 * HOUR)

        self.end_session(current_id, current)

        archived = sorted(path.stem[-8:] for path in jsonl_files(self.world.hub))
        self.assertEqual(archived, sorted([current_id[:8], missed_id[:8]]))
        self.assertIn(f"{missed_id[:8]}.jsonl", self.world.git(self.world.hub, "ls-files"))

    def test_sweep_refreshes_an_out_of_date_archive_of_a_settled_session(self) -> None:
        missed_id = new_session_id()
        missed = write_transcript(self.world.sources, missed_id)
        self.end_session(missed_id, missed)
        append_turn(missed, missed_id, "assistant", "a reply the crash never archived")
        age(missed, 2 * HOUR)
        current_id = new_session_id()

        self.end_session(current_id, write_transcript(self.world.sources, current_id))

        archive = self.world.hub / ARCHIVE_FOLDER / f"2026-03-01-{missed_id[:8]}.jsonl"
        self.assertEqual(archive.read_bytes(), missed.read_bytes())

    def test_missing_transcript_path_is_logged_and_changes_still_commit_and_push(self) -> None:
        write(self.world.hub / "notes" / "idea.md", "an idea\n")
        session_id = new_session_id()

        self.end_session(session_id, None)

        self.assertIn("notes/idea.md", self.world.tracked(self.world.hub))
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))

    def test_empty_transcript_is_logged_not_archived(self) -> None:
        session_id = new_session_id()
        empty = self.world.sources / f"{session_id}.jsonl"
        empty.write_text("")

        self.end_session(session_id, empty)

        self.assertEqual(jsonl_files(self.world.hub), [])


if __name__ == "__main__":
    unittest.main()
