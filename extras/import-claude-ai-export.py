#!/usr/bin/env python3
"""Import a claude.ai data export (zip or extracted directory) into the hub.

Verbatim records (never edit) -> transcripts/claude-ai/
    conversations/YYYY/MM/YYYY-MM-DD-<slug>.md   readable per-conversation record
    projects/<slug>/PROJECT.md + docs/           project knowledge files
    design-chats/YYYY-MM-DD-<slug>.md
    generated/YYYY/MM/<conversation>/<title>.<ext>   artifacts + create_file outputs
    MISSING-FILES.md                             file refs with no content in the export
    raw/                                         original JSON, full fidelity
Distilled memory layer (for /file-inbox triage) -> inbox/
    <date>-claude-ai-memory-global.md
    <date>-claude-ai-memory-<project-slug>.md

Every file and directory name written is legal on Linux, macOS and Windows
(see portable_name). The import is one-shot: it refuses to run if
transcripts/claude-ai already exists, unless --force is given.
"""

import argparse
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import NamedTuple

TOOL_PREVIEW = 400

# claude.ai artifact mime -> file extension; falls back to language map then .md/.txt
ARTIFACT_EXT = {
    "text/markdown": ".md",
    "text/html": ".html",
    "image/svg+xml": ".svg",
    "application/vnd.ant.mermaid": ".mmd",
    "application/vnd.ant.react": ".jsx",
}
LANG_EXT = {
    "python": ".py", "javascript": ".js", "typescript": ".ts", "bash": ".sh",
    "sql": ".sql", "json": ".json", "yaml": ".yaml", "html": ".html", "css": ".css",
    "c": ".c", "cpp": ".cpp", "java": ".java", "rust": ".rs", "go": ".go",
    "markdown": ".md", "text": ".txt",
}

# --- the one home of the portable-filename rule -----------------------------------------

MAX_COMPONENT = 80  # leaves headroom under Windows' 260-character full-path limit
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]+')
_RESERVED_DEVICE = re.compile("(con|prn|aux|nul|(com|lpt)[1-9¹²³])", re.IGNORECASE)
_EXTENSION = re.compile(r"\.[A-Za-z0-9_+\-]{1,15}")
_DATE_PREFIX = re.compile(r"(\d{4})-(\d{2})-\d{2}")


def _split_extension(name):
    stem, ext = os.path.splitext(name)
    return (stem, ext) if _EXTENSION.fullmatch(ext) else (name, "")


def portable_name(raw, fallback="untitled", max_len=MAX_COMPONENT):
    """Turn any text into one path component legal on Linux, macOS and Windows.

    Replaces illegal characters, strips trailing dots/spaces, avoids reserved device
    names, bounds the length, and keeps a plausible file extension intact.
    """
    stem, ext = _split_extension(_ILLEGAL_CHARS.sub("-", raw or ""))
    ext = ext.rstrip(" .")
    stem = stem[: max(1, max_len - len(ext))].rstrip(" .-").lstrip(" ")
    if not stem:
        stem = fallback
    if _RESERVED_DEVICE.fullmatch(stem.split(".")[0].rstrip(" ")):
        stem = "_" + stem
    return stem + ext


def slugify(s, fallback="untitled", maxlen=60):
    slug = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:maxlen].rstrip("-")
    return portable_name(slug, fallback)


def basename(path_text):
    """Last component of a path written with either / or \\ separators."""
    return re.split(r"[\\/]", path_text or "")[-1]


def date_dir(iso):
    m = _DATE_PREFIX.match(iso or "")
    return Path(m[1], m[2]) if m else Path("undated")


class Deduper:
    """Hands out unique, portable file paths; collisions are detected case-insensitively."""

    def __init__(self):
        self.seen = {}

    def __call__(self, directory, name):
        name = portable_name(name)
        key = str(directory / name).casefold()
        n = self.seen.get(key, 0) + 1
        self.seen[key] = n
        if n == 1:
            return directory / name
        stem, ext = _split_extension(name)
        tag = f"-{n}"
        room = MAX_COMPONENT - len(ext) - len(tag)
        return self(directory, f"{stem[:room]}{tag}{ext}")


def write_text(path, text):
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_json(path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


# --- rendering ---------------------------------------------------------------------------

def day(iso):
    return (iso or "")[:10] or "unknown-date"


def hhmm(iso):
    return f"{day(iso)} {iso[11:16]}" if iso and len(iso) >= 16 else day(iso)


def block_quote(text, label):
    body = "\n".join("> " + line for line in (text or "").splitlines())
    return f"> **[{label}]**\n{body}"


def render_tool_result_content(content):
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return " ".join(parts)
    return str(content or "")


def gen_key(blk):
    """Identity for a generated artifact / created file, for dedup + md cross-reference."""
    if blk.get("type") != "tool_use":
        return None
    inp = blk.get("input")
    if not isinstance(inp, dict):
        return None
    if blk.get("name") == "artifacts":
        return ("artifact", inp.get("id") or inp.get("version_uuid") or inp.get("title"))
    if blk.get("name") == "create_file":
        return ("file", inp.get("path"))
    return None


def gen_filename(blk):
    inp = blk.get("input") or {}
    if blk.get("name") == "create_file":
        return basename(inp.get("path")) or "file"
    mime = inp.get("type") or ""
    ext = ARTIFACT_EXT.get(mime)
    if ext is None:
        ext = LANG_EXT.get((inp.get("language") or "").lower(), ".txt" if "code" in mime else ".md")
    return slugify(inp.get("title"), "artifact") + ext


def gen_content(blk):
    inp = blk.get("input") or {}
    c = inp.get("content") if blk.get("name") == "artifacts" else inp.get("file_text")
    return str(c) if c and str(c).strip() else None


def write_generated(conv, conv_md_path, folder, dedupe):
    """Write each unique generated artifact/file once (last content wins for re-edited ones).

    Returns {gen_key: relpath-from-conversation-md} for cross-referencing in the transcript.
    """
    order, specs = [], {}
    for m in conv.get("chat_messages") or []:
        for blk in m.get("content") or []:
            key = gen_key(blk)
            if not key or not key[1]:
                continue
            content = gen_content(blk)
            if content is None:
                continue
            if key not in specs:
                order.append(key)
            specs[key] = (gen_filename(blk), content)  # last wins
    lookup = {}
    if order:
        folder.mkdir(parents=True, exist_ok=True)
    for key in order:
        fname, content = specs[key]
        out = dedupe(folder, fname)
        write_text(out, content)
        lookup[key] = Path(os.path.relpath(out, conv_md_path.parent)).as_posix()
    return lookup


def render_block(blk, gen_lookup=None):
    t = blk.get("type")
    if t == "text":
        return blk.get("text") or ""
    if t == "thinking":
        return block_quote(blk.get("thinking"), "thinking")
    if t == "tool_use":
        name = blk.get("name")
        if gen_lookup is not None:
            ref = gen_lookup.get(gen_key(blk))
            if ref:
                inp = blk.get("input") or {}
                title = inp.get("title") or basename(inp.get("path")) or "generated file"
                return f"`[{name}]` generated **{title}** — full content in `{ref}`"
        inp = json.dumps(blk.get("input"), default=str) if not isinstance(blk.get("input"), str) else blk["input"]
        inp = (inp or "")[:TOOL_PREVIEW]
        return f"`[tool_use: {name}]` {inp}"
    if t == "tool_result":
        txt = render_tool_result_content(blk.get("content"))[:TOOL_PREVIEW]
        err = " (ERROR)" if blk.get("is_error") in (True, "True") else ""
        return f"`[tool_result: {blk.get('name')}{err}]` {txt}"
    return None  # token_budget and unknown types carry no record content


def render_message(m, gen_lookup=None):
    who = {"human": "User", "assistant": "Assistant"}.get(m.get("sender"), m.get("sender") or "?")
    out = [f"## {who} — {hhmm(m.get('created_at'))}", ""]
    blocks = [render_block(b, gen_lookup) for b in (m.get("content") or [])]
    blocks = [b for b in blocks if b]
    if not blocks and (m.get("text") or "").strip():
        blocks = [m["text"]]
    out.extend(b + "\n" for b in blocks)
    for a in m.get("attachments") or []:
        name = a.get("file_name") or "unnamed"
        out.append(f"--- attachment: {name} ({a.get('file_type')}, {a.get('file_size')} bytes) ---\n")
        if a.get("extracted_content"):
            out.append(a["extracted_content"] + "\n")
            out.append(f"--- end attachment: {name} ---\n")
    for f in m.get("files") or []:
        out.append(f"`[file: {f.get('file_name')}]` (binary not included in export)\n")
    return "\n".join(out)


def meta_line(pairs):
    return "*" + " · ".join(f"{k}: {v}" for k, v in pairs if v) + "*"


# --- writers -----------------------------------------------------------------------------

def write_conversation(conv, root, gen_root, dedupe):
    d = day(conv.get("created_at"))
    when = date_dir(conv.get("created_at"))
    out = dedupe(root / when, f"{d}-{slugify(conv.get('name'))}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    # folder == the conversation's (already-deduped) md stem, so two same-day same-title
    # conversations never share a generated/ folder
    folder = gen_root / when / portable_name(out.stem)
    gen_lookup = write_generated(conv, out, folder, dedupe)
    head = [
        f"# {conv.get('name') or '(untitled)'}",
        "",
        meta_line([
            ("source", "claude.ai export"),
            ("uuid", conv.get("uuid")),
            ("created", day(conv.get("created_at"))),
            ("updated", day(conv.get("updated_at"))),
            ("messages", len(conv.get("chat_messages") or [])),
            ("generated files", len(gen_lookup) or None),
        ]),
        "",
    ]
    if (conv.get("summary") or "").strip():
        head += ["**Export summary:** " + conv["summary"].strip(), ""]
    body = [render_message(m, gen_lookup) for m in conv.get("chat_messages") or []]
    write_text(out, "\n".join(head + body))
    return out, len(gen_lookup)


def write_project(p, root, dedupe):
    pdir = root / slugify(p.get("name"))
    pdir.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {p.get('name') or '(unnamed project)'}",
        "",
        meta_line([
            ("source", "claude.ai export"),
            ("uuid", p.get("uuid")),
            ("created", day(p.get("created_at"))),
            ("updated", day(p.get("updated_at"))),
            ("docs", len(p.get("docs") or [])),
        ]),
        "",
    ]
    if (p.get("description") or "").strip():
        lines += ["## Description", "", p["description"].strip(), ""]
    if (p.get("prompt_template") or "").strip():
        lines += ["## Project instructions (prompt template)", "", p["prompt_template"].strip(), ""]
    docs = []
    for doc in p.get("docs") or []:
        name = basename(doc.get("filename")) or "doc"
        if not Path(name).suffix:
            name += ".md"
        f = dedupe(pdir / "docs", name)
        f.parent.mkdir(parents=True, exist_ok=True)
        write_text(f, doc.get("content") or "")
        docs.append((f.name, day(doc.get("created_at"))))
    if docs:
        lines += ["## Knowledge docs", ""]
        lines += [f"- `docs/{n}` (added {d})" for n, d in docs]
        lines += [""]
    write_text(pdir / "PROJECT.md", "\n".join(lines))
    return pdir, len(docs)


def write_design_chat(d, root, dedupe):
    dd = day(d.get("created_at"))
    proj = (d.get("project") or {}).get("name")
    out = dedupe(root, f"{dd}-{slugify(d.get('title'))}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {d.get('title') or '(untitled design chat)'}",
        "",
        meta_line([
            ("source", "claude.ai export (design chat)"),
            ("project", proj),
            ("uuid", d.get("uuid")),
            ("created", dd),
            ("messages", len(d.get("messages") or [])),
        ]),
        "",
    ]
    for m in d.get("messages") or []:
        who = (m.get("role") or "?").capitalize()
        c = m.get("content")
        if isinstance(c, dict):
            c = c.get("content")
        lines += [f"## {who} — {hhmm(m.get('created_at'))}", "", str(c or "").strip(), ""]
    write_text(out, "\n".join(lines))
    return out


def memory_note(title, body, today, related, tags):
    fm = [
        "---",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"date: {today}",
        "type: note",
        "status: active",
        "area: inbox",
        f"tags: [{', '.join(tags)}]",
        f"related: [{', '.join(related)}]",
        "---",
        "",
        "> Verbatim memory blob from the claude.ai export — what claude.ai's memory",
        "> feature had distilled. Informs, does not decide: triage with /file-inbox,",
        "> promote durable facts to area notes/decisions, then archive this note.",
        "",
    ]
    return "\n".join(fm) + "\n" + (body or "").strip() + "\n"


def write_memory_notes(memories, inbox, today, project_dirs, dedupe):
    """Write the distilled memory blobs into inbox/; returns the paths written."""
    written = []
    tags = ["claude-ai", "import", "memory"]
    for mem in memories:
        inbox.mkdir(exist_ok=True)
        if (mem.get("conversations_memory") or "").strip():
            f = dedupe(inbox, f"{today}-claude-ai-memory-global.md")
            write_text(f, memory_note(
                "claude.ai memory — global (cross-conversation)",
                mem["conversations_memory"], today,
                ["transcripts/claude-ai/raw/memories.json"], tags))
            written.append(f)
        for uuid, body in (mem.get("project_memories") or {}).items():
            if not (body or "").strip():
                continue
            slug, name = project_dirs.get(uuid, (slugify(uuid), uuid))
            f = dedupe(inbox, f"{today}-claude-ai-memory-{slug}.md")
            write_text(f, memory_note(
                f"claude.ai memory — project: {name}",
                body, today,
                [f"transcripts/claude-ai/projects/{slug}/PROJECT.md"], tags))
            written.append(f)
    return written


def write_missing_manifest(convs, dest):
    """Record every chat file reference that carries NO content in the export.

    claude.ai's export stores uploaded binaries and presented files as name+uuid only.
    Some uploads survive as extracted text under attachments[]; the rest are unrecoverable
    from the export and must be sourced from local originals.
    """
    recovered = {a.get("file_name")
                 for conv in convs for m in conv.get("chat_messages") or []
                 for a in m.get("attachments") or [] if (a.get("extracted_content") or "").strip()}
    human_missing, human_recovered, assistant, unnamed = [], [], [], 0
    for conv in convs:
        cn, cd = conv.get("name") or "(untitled)", day(conv.get("created_at"))
        for m in conv.get("chat_messages") or []:
            for fl in m.get("files") or []:
                name = fl.get("file_name") or ""
                if not name:
                    unnamed += 1
                    continue
                row = (name, cn, cd)
                if m.get("sender") == "human":
                    (human_recovered if name in recovered else human_missing).append(row)
                else:
                    assistant.append(row)

    # one row per (file, conversation): a file cited in several messages is one upload
    human_missing = list(dict.fromkeys(human_missing))
    human_recovered = list(dict.fromkeys(human_recovered))
    assistant = list(dict.fromkeys(assistant))

    def table(rows):
        out = ["| File | Conversation | Date |", "| --- | --- | --- |"]
        for name, cn, cd in sorted(rows, key=lambda r: (r[2], r[0])):
            out.append(f"| `{name}` | {cn.replace('|', '/')} | {cd} |")
        return out

    lines = [
        "# Files referenced in chats but NOT captured by the export",
        "",
        meta_line([
            ("source", "claude.ai export"),
            ("uploads with no content (source locally)", len(human_missing)),
            ("uploads recovered as extracted text", len(human_recovered)),
            ("assistant-presented refs", len(assistant)),
            ("unnamed refs", unnamed or None),
        ]),
        "",
        "claude.ai exports uploaded files and presented files as a name + UUID only — no",
        "bytes. This manifest is the durable record of what the hub does **not** hold.",
        "",
        "## Uploaded by you — no content anywhere in the export (source from local originals)",
        "",
        "These are the real gap: original binaries are gone and no text was extracted.",
        "",
    ]
    lines += table(human_missing) if human_missing else ["*(none)*"]
    lines += [
        "",
        "## Uploaded by you — text recovered as an attachment extract",
        "",
        "Originals are gone, but the extracted text is inline in the relevant conversation `.md`.",
        "",
    ]
    lines += table(human_recovered) if human_recovered else ["*(none)*"]
    lines += [
        "",
        "## Presented/generated by Claude",
        "",
        ("Mostly rendered views of artifacts whose full content IS captured under "
         "`generated/` (or in `raw/conversations.json`). Listed for completeness."),
        "",
    ]
    lines += table(assistant) if assistant else ["*(none)*"]
    lines += [""]
    write_text(dest / "MISSING-FILES.md", "\n".join(lines) + "\n")
    return {"uploads_missing": len(human_missing), "uploads_recovered": len(human_recovered),
            "assistant_refs": len(assistant), "unnamed": unnamed}


# --- orchestration -----------------------------------------------------------------------

class Export(NamedTuple):
    conversations: list
    projects: list
    design_chats: list
    memories: list


def load_export(src):
    def load_all(folder):
        return [read_json(f) for f in sorted((src / folder).glob("*.json"))] if (src / folder).exists() else []

    memories_file = src / "memories.json"
    return Export(
        conversations=read_json(src / "conversations.json"),
        projects=load_all("projects"),
        design_chats=load_all("design_chats"),
        memories=read_json(memories_file) if memories_file.exists() else [],
    )


@contextlib.contextmanager
def export_directory(src):
    """Yield the extracted export directory; a zip is unpacked into a temporary one."""
    if not src.is_file():
        yield src
        return
    with tempfile.TemporaryDirectory(prefix="claude-export-") as tmp:
        with zipfile.ZipFile(src) as z:
            z.extractall(tmp)
        yield Path(tmp)


def copy_raw(src, raw):
    raw.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.is_dir():
            shutil.copytree(item, raw / item.name)
        else:
            shutil.copy2(item, raw / item.name)


def import_export(src, hub, skip_memory):
    """Write every record of the export at src into hub; returns the run summary."""
    export = load_export(src)
    dest = hub / "transcripts" / "claude-ai"
    dedupe = Deduper()
    stats = {"conversations": 0, "messages": 0, "generated_files": 0,
             "projects": 0, "project_docs": 0, "design_chats": 0, "memories": 0}

    for c in sorted(export.conversations, key=lambda c: c.get("created_at") or ""):
        _, ngen = write_conversation(c, dest / "conversations", dest / "generated", dedupe)
        stats["conversations"] += 1
        stats["messages"] += len(c.get("chat_messages") or [])
        stats["generated_files"] += ngen

    project_dirs = {}
    for p in export.projects:
        pdir, ndocs = write_project(p, dest / "projects", dedupe)
        project_dirs[p["uuid"]] = (pdir.name, p.get("name"))
        stats["projects"] += 1
        stats["project_docs"] += ndocs

    for d in export.design_chats:
        write_design_chat(d, dest / "design-chats", dedupe)
        stats["design_chats"] += 1

    missing = write_missing_manifest(export.conversations, dest)
    copy_raw(src, dest / "raw")

    written = [] if skip_memory else write_memory_notes(
        export.memories, hub / "inbox", date.today().isoformat(), project_dirs, dedupe)
    stats["memories"] = len(written)
    return {
        "stats": stats,
        "missing_files": missing,
        "skipped_memory": skip_memory,
        "inbox_notes": [str(p) for p in written],
    }


def build_parser():
    parser = argparse.ArgumentParser(
        description="Import a claude.ai data export into the hub: verbatim records under "
                    "transcripts/claude-ai/ and, unless skipped, distilled memory notes in inbox/.",
        epilog="The import is one-shot: it refuses to run if transcripts/claude-ai already exists "
               "in the hub (git is the undo). All written file and directory names are legal on "
               "Linux, macOS and Windows.",
    )
    parser.add_argument("export", type=Path,
                        help="the claude.ai export: a .zip file or an already-extracted directory "
                             "containing conversations.json")
    parser.add_argument("--hub", type=Path, required=True,
                        help="path to the hub (the existing directory that holds transcripts/ and inbox/)")
    parser.add_argument("--skip-memory", action="store_true",
                        help="leave inbox/ untouched; use when re-running after the memory notes "
                             "have already been triaged out of inbox/")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing transcripts/claude-ai tree")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    src, hub = args.export.expanduser(), args.hub.expanduser()
    if not hub.is_dir():
        parser.error(f"--hub {hub} is not an existing directory")
    if not src.exists():
        parser.error(f"export {src} does not exist")
    dest = hub / "transcripts" / "claude-ai"
    if dest.exists() and not args.force:
        sys.exit(f"refusing: {dest} already exists (pass --force to overwrite, or git revert first)")

    with export_directory(src) as export_dir:
        if not (export_dir / "conversations.json").is_file():
            parser.error(f"{src} has no conversations.json; is it a claude.ai export?")
        if dest.exists():
            shutil.rmtree(dest)
        summary = import_export(export_dir, hub, args.skip_memory)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
