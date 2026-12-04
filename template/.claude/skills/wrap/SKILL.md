---
name: wrap
description: End-of-session distillation for the hub — write a ~30-line session note to sessions/, promote durable facts into area notes/ and decisions.md, update STATUS.md, lint frontmatter, commit, confirm the hub is in sync with its remote. Use when the user says /wrap, "wrap up this session", "distill this session", or is finishing a work session in the hub. NOT a replacement for the automatic transcript capture (the session-end hook archives raw dialogue regardless), and NOT for reflecting on work done outside the hub.
---

# /wrap — distill the session

The hooks capture everything verbatim and commit every turn; /wrap converts this session into durable, searchable signal. Keep the note under ~30 lines: distillation, not dialogue.

## Steps

1. **Review the session.** What was decided, learned, produced, left open? Use `git log --oneline -20` to see what has been committed since the last `wrap:` commit, and `git status` for anything not yet committed.
2. **Write the session note** to `sessions/YYYY-MM-DD-<slug>.md` (slug = the session's topic, kebab-case). Frontmatter per CLAUDE.md with `type: session`, `area:` = the primary area touched (or `synthesis`). Body sections: **Decisions** (one-line rationale each), **Learned**, **Open questions**, **Files touched**, and `related:` links to every note created or updated.
3. **Promote durable facts.** This is the step that matters:
   - Decisions → append to the relevant `<area>/decisions.md`: `## YYYY-MM-DD — <decision>`, the rationale, and a link to the session note. Append-only; never rewrite old entries.
   - Reusable knowledge → a new frontmattered note in `<area>/notes/` (create `notes/` on first use).
   - Update `STATUS.md` of each area touched: current phase, blockers, next actions.
4. **Lint** every markdown file created or edited this session: valid frontmatter per the CLAUDE.md schema (title, date, type, status, area, tags, related) and a filename that follows the CLAUDE.md filename rules. Fix violations now; inconsistent frontmatter breaks all later search and synthesis.
5. **Commit** everything with the message `wrap: YYYY-MM-DD <slug>`. The hooks would commit it anyway; the labelled commit marks where this session's distillation ends. If git says the index is locked, a hook is committing: wait a moment and retry.
6. **Check sync.** Run `git fetch`, then `git status -sb`, and tell the user the result in one line. Ahead of the remote: `git push` (if that fails because the machine is offline, say so and move on; the hooks push on the next turn). Behind or diverged: follow "Capture, commit and sync" in CLAUDE.md.

## Rules

- A session note records what happened. It never silently overwrites or contradicts area notes: if the session reversed an earlier decision, append the reversal to `decisions.md` explicitly.
- If nothing durable happened, say so. A two-line session note is fine. Do not pad.
