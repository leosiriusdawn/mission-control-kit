"""session-end: transcripts archived once per session, rendered, swept up when missed, then committed and pushed."""

import re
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

    def test_existing_archive_larger_than_its_source_is_never_overwritten(self) -> None:
        session_id = new_session_id()
        transcript = write_transcript(self.world.sources, session_id)
        self.end_session(session_id, transcript)
        archived = jsonl_files(self.world.hub)[0]
        fuller = archived.read_bytes()
        write_transcript(self.world.sources, session_id, turns=(("user", "x"),))

        self.end_session(session_id, transcript)

        self.assertEqual(archived.read_bytes(), fuller)
        self.assertIn("larger than the source", self.world.hook_log())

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

        self.assertIn("no transcript_path", self.world.hook_log())
        self.assertIn("notes/idea.md", self.world.tracked(self.world.hub))
        self.assertEqual(self.world.origin_head(), self.world.head(self.world.hub))

    def test_empty_transcript_is_logged_not_archived(self) -> None:
        session_id = new_session_id()
        empty = self.world.sources / f"{session_id}.jsonl"
        empty.write_text("")

        self.end_session(session_id, empty)

        self.assertEqual(jsonl_files(self.world.hub), [])
        self.assertTrue(re.search(r"missing, empty", self.world.hook_log()))


if __name__ == "__main__":
    unittest.main()
