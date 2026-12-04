---
name: file-inbox
description: Triage everything in the hub's inbox/ into the right area using the mechanical routing rules in CLAUDE.md — add frontmatter, rename to convention, move, cross-link, report. Use when the user says /file-inbox, "triage the inbox", "file these notes", or has dropped items in inbox/ and wants them organised. NOT for filing anything outside the hub, and NOT for creating a new area (that is /new-area).
---

# /file-inbox — triage the inbox

## Steps

1. List `inbox/` (ignore `.gitkeep` and `inbox/media/`). For each item, in order:
2. **Route mechanically** using the CLAUDE.md routing rules. If no rule decides it, LEAVE IT in the inbox and flag it in the report. Never guess. A pile of unroutable items means the routing rules need a new one: suggest it.
3. **Destination by type**: reference material you would never edit → `<area>/sources/`; thinking and knowledge → `<area>/notes/`; deliverable drafts → `<area>/outputs/`. Create spine subdirectories on first use.
4. **Normalise**: rename to the CLAUDE.md filename rules (kebab-case, legal on Windows, date prefix only on a dated item); add or complete frontmatter per the CLAUDE.md schema. For `sources/` items, rename freely but never alter the content. If the format cannot carry frontmatter (PDF, image), describe the source in a sidecar note in `notes/`.
5. **Cross-link**: if the item obviously relates to existing notes, add it to their `related:` lists (additive only).
6. **Report**: one line per item, such as `inbox/foo → house-build/notes/bar.md (note)`, plus anything left behind and why.
7. **Commit** everything with the message `file-inbox: YYYY-MM-DD (<n> items)`. If git says the index is locked, a hook is committing: wait a moment and retry.

## Rules

- Move tracked files with `git mv`, so history follows.
- Never delete an inbox item. If it is junk, say so in the report and let the user delete it.
