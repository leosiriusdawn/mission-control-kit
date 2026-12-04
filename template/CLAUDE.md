# The hub
<!-- SETUP: replace the title above with the name the user chose for their hub, then delete this line. -->

Local, file-backed knowledge hub belonging to one person. **Files are the only source of truth**; indexes and anything generated are rebuildable caches. Design rationale: `DESIGN.md`.

## Map

- `inbox/` — unfiled capture. Anything goes here first if filing is unclear. `/file-inbox` triages.
- `sessions/` — distilled per-session notes (`type: session`), written by `/wrap`. Not dialogue.
- `transcripts/YYYY/MM/` — verbatim session records (raw `.jsonl` + readable `.md`), written by the session-end hook. **Never edit or delete.**
- `synthesis/themes/` — living cross-area theme notes, written by `/synthesise`.
<!-- SETUP: add one line naming the project areas, e.g. "- `house-build/`, `writing/` — project areas, identical spine." Then delete this line. -->
- `archive/` — finished or dead material. Excluded from default search.

## Area spine

Every area: `STATUS.md` (current phase, blockers, next actions), `decisions.md` (append-only, dated entries with rationale), `sources/` (immutable reference material), `notes/` (synthesis notes), `outputs/` (deliverables). Create `sources/`, `notes/`, `outputs/` on first use, not in advance. Add an area only with `/new-area`.

## Routing rules (mechanical — never infer)

<!-- SETUP: add one rule per area in the form "- X, Y, Z → `area/`", written from the interview. Then delete this line. -->
- Cross-area insight → `synthesis/themes/`
- Raw recordings, video, editor projects and other large media → `<area>/outputs/media/`, or `inbox/media/` until the area is decided. Both are gitignored: the transcript or edit is the versioned artefact, the capture is not, and it stays on the machine that made it.
- Genuinely ambiguous → `inbox/`, flagged in your report. Never guess a location. A pile of unroutable items means a rule is missing: propose one.

## Frontmatter (mandatory on every note)

```yaml
---
title: Heat pump vs MVHR sizing decision
date: 2026-06-11          # ISO, creation date
type: note                 # note | decision | source | output | session | status | index
status: active             # active | draft | done | archived
area: house-build          # top-level dir (`inbox` for a note not yet filed)
tags: [heating, regs-part-l]
related: []                # paths to related notes, relative to this note's folder
---
```

Not required on `CLAUDE.md`, `DESIGN.md` or anything under `.claude/`. A source that cannot carry it (PDF, image) goes without.

## Filenames

- kebab-case: lower-case letters, digits and hyphens, one dot before the extension. `YYYY-MM-DD-` prefix on dated notes (sessions, reports, journal-like) only, not evergreen notes.
- Every name must be legal on Windows, whichever machine you are on, because the hub may be opened on any of them: none of `< > : " / \ | ? *`, no trailing dot or space, and no two names in one folder that differ only by case.
- Material that arrives under another name is renamed when it is filed. Renaming a source is not editing it.

## Search

- Default searches exclude raw capture and archive: with the Grep tool, pass the glob `!{transcripts,archive}/**`. Lift it only when explicitly searching everything.
- Trust rule: **transcripts and sessions inform; curated notes decide.** Never present transcript content as a settled decision; confirm against `notes/` or `decisions.md` first.
- Frontmatter is queryable: Grep for `^area: house-build` or `^type: decision`, listing the matching files.
- There is no search index. If you report "not found" for something that was present, or routinely need more than three or four search rounds, tell the user: that is the evidence for building one (`DESIGN.md`, "Staged search").

## Capture, commit and sync (automatic)

Three hooks wired in `.claude/settings.json` do this. Do not replicate them by hand.

- The hooks run only in a session started in the hub's root folder. If this session's starting directory is a folder inside the hub, nothing is being committed or archived: tell the user at once and ask them to restart from the root.

- **Session start**: fetches the remote and fast-forwards when this machine is behind.
- **After every turn**: commits every change in the hub and pushes.
- **Session end**: archives the session transcript into `transcripts/`, catches up any session whose end was missed, commits and pushes.
- If the session-start hook reports that the hub has **diverged** from its remote: before any other work, merge the remote branch, keep both sides' content in every conflict (ask the user only where two versions genuinely contradict), commit and push. Never force-push, rebase or discard commits.
- If it lists files **held out of commits**: rename a file whose name is illegal on Windows; move a file over 95 MB into a gitignored media folder. Tell the user either way, because until it is fixed that file is not backed up.
- Any other note from the hooks beginning `Hub sync:` (commits or pushes that keep failing, the wrong branch, a folder that was not cloned from the remote): do what it says before other work, and tell the user.
- Git is the undo for everything. End substantive sessions with `/wrap`.
- Hook trouble: read `.git/hub-hooks/hooks.log`. The hooks keep their log and working files there, outside the hub's content.

## Prohibitions

- `sources/` is immutable: add files, never edit or overwrite them. Synthesis lives in `notes/`, adjacent.
- Never edit or delete anything under `transcripts/`.
- Do not write hub knowledge to Claude's auto-memory: it stays on one machine. Auto-memory is for working preferences only; knowledge goes in hub files.
- Never ask the user to type or paste a password, token or key into a session, and never echo one. Every session is committed verbatim and pushed.
- No absolute paths in notes or skills. Machine-specific settings, such as extra folders Claude may read, go in `.claude/settings.local.json`, which is not committed.
- The hub must not live inside a cloud-synced folder (Dropbox, OneDrive, iCloud Drive). Sync services corrupt git repositories; the remote is the sync.
- `INDEX.md` is a generated artefact. If it is more than a week old, search instead of trusting it.
- Do not edit the code in `.claude/hooks/`: `/hub-update` replaces it. A fix belongs in the kit.

## Skills

`/wrap`, `/file-inbox`, `/new-area`, `/synthesise`, `/hub-update` — in `.claude/skills/`. These are the hub's verbs; prefer them over ad-hoc procedure. `/hub-update` brings in later versions of the hooks and skills from the kit recorded in `.claude/kit.json`.
