"""Command-line tests for extras/import-claude-ai-export.py, using a synthetic export."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "extras" / "import-claude-ai-export.py"

ILLEGAL_CHARS = re.compile(r'[<>:"|?*\\\x00-\x1f]')
RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])", re.IGNORECASE)
MAX_REASONABLE_COMPONENT = 120

LONG_TITLE = "An extremely long title " * 30
TRICKY_DOC_TITLES = [
    "Plan: Q1/Q2 budget? <draft>.md",
    "CON",
    "aux.txt",
    "Trailing dot.",
    "Résumé – naïve 日本語.md",
    "Notes.md",
    "notes.md",
    LONG_TITLE + ".md",
]
TRICKY_CONV_TITLES = ["What is 2+2?", "CON", "Ends with dots...", "日本語 の 会話", LONG_TITLE, "a/b\\c:d"]


def _artifact(title, content="body"):
    return {"type": "tool_use", "name": "artifacts",
            "input": {"id": "id-" + title[:10], "title": title, "type": "text/markdown", "content": content}}


def _conversation(index, title):
    return {
        "uuid": f"conv-{index}",
        "name": title,
        "created_at": f"2025-03-{10 + index:02d}T12:30:00Z",
        "updated_at": "2025-03-30T00:00:00Z",
        "summary": "",
        "chat_messages": [
            {"sender": "human", "created_at": "2025-03-10T12:30:00Z", "text": "hello", "content": []},
            {"sender": "assistant", "created_at": "2025-03-10T12:31:00Z", "content": [
                {"type": "text", "text": "hi"},
                _artifact(title),
                {"type": "tool_use", "name": "create_file",
                 "input": {"path": "C:\\work\\out: report?.txt", "file_text": "file body"}},
            ]},
        ],
    }


def build_export(root):
    """Write a small synthetic claude.ai export into the directory root."""
    root.mkdir(parents=True, exist_ok=True)
    conversations = [_conversation(i, t) for i, t in enumerate(TRICKY_CONV_TITLES)]
    conversations.append({"uuid": "conv-undated", "name": "No date", "created_at": None,
                          "chat_messages": []})
    (root / "conversations.json").write_text(json.dumps(conversations), encoding="utf-8")
    (root / "projects").mkdir()
    for n, name in enumerate(["Kitchen: plan?", "CON"]):
        project = {
            "uuid": f"proj-{n}", "name": name, "created_at": "2025-01-01T00:00:00Z",
            "description": "desc", "prompt_template": "",
            "docs": [{"filename": t, "content": "doc body", "created_at": "2025-01-02T00:00:00Z"}
                     for t in TRICKY_DOC_TITLES],
        }
        (root / "projects" / f"proj-{n}.json").write_text(json.dumps(project), encoding="utf-8")
    (root / "design_chats").mkdir()
    design = {"uuid": "d1", "title": "Design: what/why?", "created_at": "2025-02-02T00:00:00Z",
              "project": {"name": "Kitchen: plan?"},
              "messages": [{"role": "user", "content": "hi", "created_at": "2025-02-02T00:00:00Z"}]}
    (root / "design_chats" / "d1.json").write_text(json.dumps(design), encoding="utf-8")
    memories = [{"conversations_memory": "global memory",
                 "project_memories": {"proj-0": "kitchen memory", "proj-1": "con memory", "proj-x": ""}}]
    (root / "memories.json").write_text(json.dumps(memories), encoding="utf-8")
    return root


def run_import(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          check=False, capture_output=True, text=True, encoding="utf-8")


def illegal_reason(component):
    """Why a path component is not legal on Windows, or None if it is."""
    if ILLEGAL_CHARS.search(component):
        return "illegal character"
    if component != component.rstrip(" ."):
        return "trailing dot or space"
    if RESERVED.fullmatch(component.split(".")[0].rstrip(" ")):
        return "reserved device name"
    if len(component) > MAX_REASONABLE_COMPONENT:
        return "too long"
    return None


class ImportTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.export = build_export(self.tmp / "export")
        self.hub = self.tmp / "hub"
        self.hub.mkdir()
        self.dest = self.hub / "transcripts" / "claude-ai"

    def import_ok(self, *extra, source=None):
        result = run_import(source or self.export, "--hub", self.hub, *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class OutputTreeTests(ImportTestCase):
    def test_expected_files_exist(self):
        summary = self.import_ok()
        self.assertEqual(summary["stats"]["conversations"], len(TRICKY_CONV_TITLES) + 1)
        self.assertEqual(summary["stats"]["projects"], 2)
        self.assertEqual(summary["stats"]["project_docs"], 2 * len(TRICKY_DOC_TITLES))
        self.assertEqual(summary["stats"]["design_chats"], 1)
        self.assertEqual(summary["stats"]["memories"], 3)
        self.assertTrue((self.dest / "MISSING-FILES.md").is_file())
        self.assertTrue((self.dest / "raw" / "conversations.json").is_file())
        self.assertTrue((self.dest / "projects" / "kitchen-plan" / "PROJECT.md").is_file())
        self.assertTrue(list((self.dest / "conversations" / "2025" / "03").glob("2025-03-10-what-is-2-2.md")))
        self.assertTrue(list((self.dest / "design-chats").glob("2025-02-02-*.md")))
        self.assertTrue(list((self.dest / "generated").rglob("*.md")))

    def test_every_created_path_component_is_windows_legal(self):
        self.import_ok()
        created = [p for p in self.hub.rglob("*")]
        self.assertGreater(len(created), 50)
        problems = [(p.relative_to(self.hub).as_posix(), illegal_reason(p.name))
                    for p in created if illegal_reason(p.name)]
        self.assertEqual(problems, [])

    def test_tricky_doc_titles_keep_extensions_and_content(self):
        self.import_ok()
        names = [p.name for p in (self.dest / "projects" / "kitchen-plan" / "docs").iterdir()]
        self.assertEqual(len(names), len(TRICKY_DOC_TITLES))
        self.assertTrue(any(n.endswith(".txt") and n.lower().startswith("_aux") for n in names), names)
        self.assertTrue(any("naïve" in n and n.endswith(".md") for n in names), names)
        self.assertTrue(all(n.endswith((".md", ".txt")) for n in names), names)

    def test_names_differing_only_in_case_stay_distinct_when_casefolded(self):
        self.import_ok()
        names = [p.name.casefold() for p in (self.dest / "projects" / "kitchen-plan" / "docs").iterdir()]
        self.assertEqual(len(names), len(set(names)))

    def test_project_page_lists_the_names_actually_written(self):
        self.import_ok()
        pdir = self.dest / "projects" / "kitchen-plan"
        page = (pdir / "PROJECT.md").read_text(encoding="utf-8")
        for doc in (pdir / "docs").iterdir():
            self.assertIn(f"`docs/{doc.name}`", page)

    def test_conversation_links_to_generated_file_with_forward_slashes(self):
        self.import_ok()
        text = next((self.dest / "conversations" / "2025" / "03").glob("2025-03-10-what-is-2-2.md")
                    ).read_text(encoding="utf-8")
        links = re.findall(r"full content in `([^`]+)`", text)
        self.assertTrue(links)
        for link in links:
            self.assertNotIn("\\", link)
            target = (self.dest / "conversations" / "2025" / "03" / link).resolve()
            self.assertTrue(target.is_file(), target)

    def test_files_use_unix_newlines_and_utf8(self):
        self.import_ok()
        for path in self.dest.rglob("*.md"):
            data = path.read_bytes()
            self.assertNotIn(b"\r\n", data, path)
            data.decode("utf-8")

    def test_zip_input_gives_same_stats_as_directory_input(self):
        from_dir = self.import_ok()
        archive = self.tmp / "export.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for path in self.export.rglob("*"):
                if path.is_file():
                    z.write(path, path.relative_to(self.export).as_posix())
        second_hub = self.tmp / "hub2"
        second_hub.mkdir()
        result = run_import(archive, "--hub", second_hub)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["stats"], from_dir["stats"])


class MemoryNoteTests(ImportTestCase):
    def test_memory_notes_land_in_inbox_with_quoted_title(self):
        summary = self.import_ok()
        notes = sorted((self.hub / "inbox").glob("*.md"))
        self.assertEqual(len(notes), 3)
        self.assertEqual(len(summary["inbox_notes"]), 3)
        kitchen = next(n for n in notes if n.name.endswith("kitchen-plan.md"))
        self.assertIn('title: "claude.ai memory — project: Kitchen: plan?"', kitchen.read_text(encoding="utf-8"))
        self.assertTrue(any(n.name.endswith("memory-_con.md") for n in notes), [n.name for n in notes])

    def test_skip_memory_leaves_inbox_untouched(self):
        summary = self.import_ok("--skip-memory")
        self.assertFalse((self.hub / "inbox").exists())
        self.assertTrue(summary["skipped_memory"])
        self.assertEqual(summary["stats"]["memories"], 0)
        self.assertEqual(summary["inbox_notes"], [])
        self.assertTrue(self.dest.is_dir())


class OverwriteTests(ImportTestCase):
    def test_refuses_to_overwrite_without_force(self):
        self.import_ok()
        sentinel = self.dest / "sentinel.txt"
        sentinel.write_text("keep", encoding="utf-8")
        result = run_import(self.export, "--hub", self.hub)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--force", result.stderr)
        self.assertTrue(sentinel.is_file())

    def test_force_replaces_the_existing_tree(self):
        self.import_ok()
        sentinel = self.dest / "sentinel.txt"
        sentinel.write_text("stale", encoding="utf-8")
        self.import_ok("--force")
        self.assertFalse(sentinel.exists())
        self.assertTrue((self.dest / "MISSING-FILES.md").is_file())

    def test_force_with_skip_memory_keeps_triaged_inbox_notes(self):
        self.import_ok()
        triaged = self.hub / "inbox" / "mine.md"
        triaged.write_text("untouched", encoding="utf-8")
        for note in (self.hub / "inbox").glob("*claude-ai-memory*"):
            note.unlink()
        self.import_ok("--force", "--skip-memory")
        self.assertEqual([p.name for p in (self.hub / "inbox").iterdir()], ["mine.md"])

    def test_invalid_export_does_not_destroy_existing_tree(self):
        self.import_ok()
        empty = self.tmp / "empty"
        empty.mkdir()
        result = run_import(empty, "--hub", self.hub, "--force")
        self.assertEqual(result.returncode, 2)
        self.assertTrue((self.dest / "MISSING-FILES.md").is_file())


class CommandLineTests(ImportTestCase):
    def test_missing_hub_is_a_usage_error(self):
        result = run_import(self.export)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--hub", result.stderr)

    def test_missing_export_is_a_usage_error(self):
        result = run_import("--hub", self.hub)
        self.assertEqual(result.returncode, 2)

    def test_nonexistent_hub_is_a_usage_error(self):
        result = run_import(self.export, "--hub", self.tmp / "no-such-hub")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.tmp / "no-such-hub").exists())

    def test_help_documents_options_and_names_no_machine_paths(self):
        result = run_import("--help")
        self.assertEqual(result.returncode, 0)
        for option in ("--hub", "--skip-memory", "--force"):
            self.assertIn(option, result.stdout)
        self.assertNotIn("/home/", result.stdout)
        self.assertNotIn("mission-control", result.stdout)


if __name__ == "__main__":
    unittest.main()
