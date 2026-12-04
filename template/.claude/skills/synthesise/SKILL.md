---
name: synthesise
description: Cross-area synthesis across the hub — read STATUS.md files, recent session notes, and topic-relevant notes across ALL areas, then write or update a theme note in synthesis/themes/. Use when the user says /synthesise <topic>, "synthesise across areas", "what connects X across my projects", "cross-area review", or asks how work in one area bears on another. NOT for single-area summaries (just read that area), and NOT for end-of-session distillation (that is /wrap).
---

# /synthesise — cross-area synthesis

This is the hub's reason to exist: the connections between areas that no single area's notes show.

## Steps

1. **Scope.** A topic from the user, or, for a general review, every area's `STATUS.md` plus the last two weeks or so of `sessions/`.
2. **Sweep all areas.** From the hub root, search with the Grep tool for the topic's terms, iterating synonyms, with the glob `!{transcripts,archive}/**` so raw capture and archive are excluded. Read each area's `STATUS.md` and `decisions.md` as well. You MAY search `sessions/` (distilled notes are fair game). Search raw `transcripts/` only if the curated tiers come up empty, and treat anything found there as unconfirmed until checked against notes.
3. **Read what matters.** Follow `related:` links one hop.
4. **Write or update** `synthesis/themes/<topic-slug>.md`: frontmatter (`type: note`, `area: synthesis`, `related:` listing every contributing note, grouped by area); body = the synthesis itself. State claims with a confidence level where evidence is thin, call out contradictions between areas explicitly, and give concrete implications per area ("for house-build this means…").
5. **Back-link additively**: add the theme note to the `related:` list of each contributing note. Never modify their content.
6. **Surface next actions**: if the synthesis changes what an area should do next, propose the `STATUS.md` edits and apply them if the user agrees.
7. **Commit** everything with the message `synthesise: <topic-slug>`. If git says the index is locked, a hook is committing: wait a moment and retry.

## Rules

- Theme notes are living documents: update in place, with a dated `## Changelog` line per revision at the bottom.
- A theme note cites its sources by relative path. Flag an uncited claim as speculation.
