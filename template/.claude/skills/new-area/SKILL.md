---
name: new-area
description: Scaffold a new top-level project area in the hub with the standard spine and register it everywhere it needs to be known. Use when the user says /new-area <name>, "add a new area", or "new project area for X". NOT for a one-off project or topic that belongs inside an existing area (write a note there instead), and NOT for filing inbox items (that is /file-inbox).
---

# /new-area — scaffold a project area

An area is a lasting domain of the user's life or work, not a task that will be finished next month. Start with few; add one when material keeps arriving that no routing rule covers.

## Steps

1. **Name**: kebab-case, short, unambiguous (like `house-build`). Confirm it does not collide with an existing top-level directory, including by letter case.
2. **State the routing rule first**, in the mechanical form "X, Y, Z → `<name>/`". If you cannot state it mechanically, or it overlaps an existing rule, the area is probably mis-scoped: raise that with the user instead of creating it.
3. **Create the spine**: `<name>/STATUS.md` and `<name>/decisions.md` only, in the layouts under "Spine files" below. `sources/`, `notes/`, `outputs/` are created on first use, not now.
4. **Register**:
   - Add the area to the Map in CLAUDE.md and its rule to the routing rules there. Where the new rule narrows an existing one, edit the old rule so the two do not overlap.
   - Add a row to the table in the root `INDEX.md`.
5. **Commit** everything with the message `new-area: <name>`. If git says the index is locked, a hook is committing: wait a moment and retry.

## Spine files

`<name>/STATUS.md`:

```markdown
---
title: <Area name> status
date: <today, YYYY-MM-DD>
type: status
status: active
area: <name>
tags: []
related: []
---

# <Area name> — status

## Current phase

<one or two lines on where this area stands today>

## Blockers

None recorded.

## Next actions

- <the first concrete next step, or "None recorded.">
```

`<name>/decisions.md`:

```markdown
---
title: <Area name> decisions
date: <today, YYYY-MM-DD>
type: decision
status: active
area: <name>
tags: []
related: []
---

# <Area name> — decisions

Append-only. One entry per decision, newest last, headed `## YYYY-MM-DD — <decision>` and followed by its rationale. An earlier entry is never rewritten; a reversal is recorded as a new entry.
```
