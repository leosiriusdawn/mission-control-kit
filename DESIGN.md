# Hub design

Why the hub is shaped the way it is. The operating rules live in the hub's `CLAUDE.md`; this file holds the reasons, so that whoever changes a rule later can see what it was protecting.

The design was first built as one person's hub on a single Linux machine and used daily for six months before this kit was cut from it. "What six months of use changed" below records what that use confirmed and what it removed.

## Principles

1. **Files are the only source of truth.** Markdown and git. Anything else (an index, an embedding store, a memory service) is a disposable cache that can be rebuilt from the files.
2. **Two tiers of record.** Raw capture is complete, immutable and noisy. Curated notes are distilled, carry frontmatter and can be quoted. The two are stored, searched and trusted differently.
3. **Structure must be mechanical, not clever.** If Claude needs judgment to decide where something goes, filing will differ from one session to the next. Every routing rule has the form "X goes in Y".
4. **Add tooling only on observed misses.** Every index or tool is maintenance carried forever, while plain search over a curated corpus improves for free as models improve. Wait for evidence that something is being missed.
5. **One source of truth per class of fact.** A fact kept in two systems diverges, and the stale copy is eventually the one retrieved.

## Layout: flat areas, identical spine

```
hub/
├── CLAUDE.md          the constitution: map, routing rules, conventions, prohibitions
├── INDEX.md           one line per area; generated
├── inbox/             all unfiled capture
├── sessions/          distilled per-session notes, about 30 lines each
├── transcripts/       verbatim session records, by year and month
├── synthesis/themes/  living cross-area theme notes
├── <area>/            every area has the same spine:
│   ├── STATUS.md        current phase, blockers, next actions
│   ├── decisions.md     append-only decision log, dated, with rationale
│   ├── sources/         immutable reference material
│   ├── notes/           synthesis notes
│   └── outputs/         deliverables
└── archive/           finished or dead material, excluded from default search
```

The identical spine is the highest-value convention in the design. One set of skills works in every area, and Claude never has to infer where anything goes.

The hub is one git repository. Areas organise; they do not isolate. A session started at the hub root can read every area, which is what makes cross-area synthesis possible.

`sources/`, `notes/` and `outputs/` appear inside an area on first use. Empty scaffolding is premature taxonomy.

Alternatives considered and rejected:

- **Numbered lifecycle folders** (projects, areas, resources, archive). The top-level domains of a life are mostly permanent, not completable, so material straddles the categories and forces exactly the ambiguous filing decisions that structure is meant to remove.
- **One flat pile of notes**, with structure carried only by frontmatter and generated indexes. It suits search, but binary material (drawings, quotes, PDFs) does not fit, a person cannot browse it, and it stops working the day index regeneration lapses.

## Two tiers of record and the trust rule

Every session is archived verbatim into `transcripts/`. That is the complete record, and it is evidence, not an answer: a transcript may hold abandoned reasoning, a superseded plan, or a mistake.

Curated notes are what searches should hit. `/wrap` writes a short session note, promotes decisions into the area's `decisions.md` and reusable knowledge into `notes/`, and updates `STATUS.md`.

The trust rule follows: **transcripts and sessions inform; curated notes decide.** Default searches exclude `transcripts/` and `archive/`.

Capture is automatic because anything that depends on remembering to do it will lapse. Distillation is manual (`/wrap`) because it needs the person's sense of what mattered.

Claude Code deletes its own local transcripts after 30 days unless `cleanupPeriodDays` is raised in the user-level settings file. The hub's copy is taken at session end, so the setting matters for sessions whose end was missed and for work done outside the hub. Setup raises it on every machine.

## Capture and sync

Three hooks, wired in the hub's own `.claude/settings.json` so they fire only for sessions started in the hub. Claude Code reads that file from the folder a session is started in, so a session started in a subfolder of the hub runs no hooks: the hub is always opened at its root.

- **Session start** fetches the remote and fast-forwards when this machine is strictly behind. If local and remote histories have diverged it does not try to be clever: it tells Claude, and Claude performs the merge, where judgment is available.
- **After every turn** it commits every change and pushes, in the background.
- **Session end** archives the transcript, catches up any session whose end was missed, commits and pushes.

Committing automatically makes git the undo for everything, including Claude's mistakes.

The per-turn push exists because of what a second machine changes. The first hub committed at session end and pushed only on `/wrap`, and its remote routinely lagged by a day; that is harmless with one machine and means stale work on a second. A session left open on the other computer is the likeliest cause of divergence, and pushing after every turn bounds the lag to one turn.

What can and cannot conflict when two machines both worked:

- Transcripts and session notes have unique names and never conflict.
- `decisions.md` files are append-only and are marked `merge=union` in `.gitattributes`, so git keeps both machines' entries without asking.
- `STATUS.md` files are rewritten often and can genuinely conflict. Claude resolves those at the next session start.

The hooks' own log, status record and lock files live inside the repository's `.git` directory (`.git/hub-hooks/`), so they can never be committed and need no ignore rules.

A known gap: Claude Code writes a session's final reply to its transcript after the session-end hook has run, so an archive first lands without its last message. The hooks catch this up at the next session start or session end on the same machine, once that transcript has been untouched for 30 minutes. On a machine that is not used again, the last message stays only in Claude Code's local copy.

Guards run before each commit. A file over 95 MB is held out, because the common hosts reject files over 100 MB and one such file would block every push. A file whose name is illegal on Windows, or differs from another only by letter case, is held out, because one such file breaks checkout on a Windows or macOS machine. A git repository placed inside the hub is held out, because git would record a pointer to it and none of its content. Held-out files are reported at the next session start. A file of 5 MB or more is not committed until it has stopped changing for a minute, so a recording being written is not captured in pieces.

The hooks never answer a prompt. They push only to a branch the remote already has, never create a merge, never force, and say so at session start when commits or pushes keep failing: after ten minutes of failed commits, or twelve hours of failed pushes, since a laptop that is merely offline needs no attention.

Rejected: keeping the hub in a cloud-synced folder (Dropbox, OneDrive, iCloud Drive) instead of using a git remote. Sync services copy a repository's internal files piecemeal and corrupt it.

## Portability rules

The hub is meant to be opened on Windows, macOS and Linux in turn, not adapted once to one of them.

- **One hook implementation.** The hooks are standard-library Python, started through a small launcher that finds the interpreter under whatever name each OS gives it. The alternative with nothing to install (bash on one side, PowerShell on the other) means two copies of the same logic to keep in step.
- **Python 3.9 is the floor**, because that is what macOS supplies with its developer tools.
- **Nothing machine-specific is committed.** The committed settings file is identical everywhere. Extra readable folders and similar per-machine choices go in `.claude/settings.local.json`.
- **Filenames are Windows-legal everywhere**, since Windows is the strictest of the three. macOS and Linux will happily create a name with a colon in it, and git will commit it.
- **No line-ending conversion** (`* -text`). Transcripts are verbatim and sources are immutable, so git must not rewrite them on checkout.
- **No absolute paths** in notes or skills; links between notes are relative.
- **No symlinks.** Search tools skip them, git stores the link and not the content, and Windows handles them poorly.
- On Windows, git's `core.longpaths` is switched on, because dated, descriptive filenames reach the old 260-character limit quickly.

What does not travel between machines: gitignored media (recordings and renders exist only where they were made), the ability to resume a particular session, and Claude's auto-memory.

Rejected for Windows: running the hub inside WSL. It would have needed no porting, but the files would live inside the Linux filesystem, which is awkward for a vault its owner browses and edits with ordinary Windows applications.

## Staged search

**Stage 0, the default: conventions and plain search.** Frontmatter, kebab-case dated filenames and distilled session notes, searched with Claude's built-in Grep tool. An agent iterating queries over a curated corpus gets a long way, and nothing can go stale.

**Stage 1, only when triggered: a full-text index.** A few hundred lines of standard-library Python maintaining an SQLite FTS5 index over the files, kept in a gitignored directory and rebuildable in minutes. It buys ranked results, snippets, phrase queries and counting ("mentions of X per area per month"). It should log every query and its hit count, so that the next stage is also triggered by evidence.
*Triggers:* Claude reports "not found" for something that was present; or Claude routinely needs more than three or four search rounds to find things.

**Stage 2, only when triggered: a semantic layer** over the same index.
*Triggers:* the Stage 1 query log shows recurring misses caused by vocabulary mismatch; or "anything similar to X, anywhere?" becomes a routine question.

Neither stage ships in the kit.

## Memory boundary

Claude Code keeps its own per-project auto-memory. It is stored per machine, outside the hub, and is not synced.

- **The hub owns all durable knowledge**: decisions, sources, notes, outputs, session history.
- **Auto-memory holds only working preferences**: how the person likes Claude to work with them.

Knowledge written to auto-memory is invisible to search, absent on the other machine, and a second copy waiting to diverge (principle 5).

## What six months of use changed

- **Start with fewer areas.** The first hub began with five areas and grew to ten. Adding an area with `/new-area` was cheap every time; guessing areas in advance was not needed.
- **Capture and `/wrap` are the core.** Over six months the hub archived 81 sessions and recorded 51 wrap commits. Everything else is secondary to those two.
- **No search index was needed.** The index was never built, although the transcript archive passed 200 MB, well beyond the size at which the original plan expected to need one. The original size trigger has therefore been dropped in favour of observed misses. This is weak evidence, not proof: nobody audited whether searches had silently missed things.
- **No area-level `CLAUDE.md`.** The original design allowed each area its own context file. None was ever created; the root constitution was enough.
- **No per-area `INDEX.md`, and no weekly regeneration job.** The two area indexes that existed went stale within a month, and the scheduled job meant to refresh them was never built. Only the root index remains, maintained by `/new-area`.
- **`/file-inbox` is the least-used verb.** It was used a handful of times, and items sat in the inbox for months. It is kept because the inbox is what makes "never guess a location" workable, but it is not the centre of the workflow.
- **Push automatically.** See "Capture and sync".
- **The original hook was tied to one machine**: a hard-coded path, and bash plus `jq` plus Python. It was rewritten as described under "Portability rules".

## Deliberately left out

- A search index and a semantic layer (see "Staged search").
- Scheduled jobs of any kind: weekly reviews, nightly distillation, index regeneration.
- Mirrors of cloud drives, importers for mail, voice and transcription tooling. These were built around the first hub and are specific to its owner's machine. The one exception is the optional claude.ai history importer in the kit's `extras/`.
- Capture away from the computer (phone, email-to-inbox). Flagged in the original design and still unsolved.
- Scanning transcripts for secrets. Transcripts are committed exactly as recorded, which is why the constitution forbids putting a secret into a session and why the remote must be private.
- Sharing. A hub belongs to one person. Areas shared between two people's hubs are not designed.
- Distribution as a Claude Code plugin (see "Updates and sharing back").

## Updates and sharing back

Each hub owns its copies of the hooks and skills, so that a hub is complete in one repository and a second machine needs nothing but a clone. The price is that improvements to the kit do not arrive by themselves.

`.claude/kit.json` records the kit's address and the kit commit the hub was made from. `/hub-update` fetches the kit and uses that commit as the common base: hook code is replaced, new skills are added, and a skill the owner has edited is merged, not overwritten. The constitution is never overwritten; changes to the template are proposed. The update is an ordinary commit in the hub, so it reaches the owner's other machines through the normal sync.

Sharing back is a pull request to the public kit. The hub is private and the kit is public, so `/hub-update` allows only skill and hook files to leave, scrubs them, and shows the owner the whole diff before anything is sent.

Rejected for now: shipping the hooks and skills as a Claude Code plugin. It is a real update channel, but every machine would need the plugin installed, and plugin hooks fire in any project where the plugin is enabled, where these would commit and push that project. It becomes worth revisiting if many hubs exist and the per-hub update step proves a burden.
