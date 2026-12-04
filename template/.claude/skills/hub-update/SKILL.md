---
name: hub-update
description: Bring a newer version of the starter kit's hooks and skills into this hub, or prepare an improvement made in this hub to be shared back to the kit. Use when the user says /hub-update, "update the hub's hooks", "update the skills from the kit", "is there a newer kit", or "share this skill with the kit". NOT for syncing the hub with its own remote (the hooks do that automatically), NOT for adding an area (/new-area), and NOT for updating Claude Code itself.
---

# /hub-update — take kit updates, share improvements back

The hub owns its copies of the kit's hooks and skills. `.claude/kit.json` records where they came from: `source` is the kit's git address and `commit` is the kit commit this hub last took. The kit is public; the hub is private. Material flows from the kit into the hub freely, and from the hub to the kit only through the "Share an improvement" steps below.

## Take an update

1. **Fetch the kit.** Read `.claude/kit.json`. Clone `source` into a new temporary folder outside the hub: `git clone --quiet <source> <temp>`. Never clone it inside the hub.
2. **See what changed.** `git -C <temp> log --oneline <commit>..HEAD -- template/` and `git -C <temp> diff --stat <commit> HEAD -- template/`. If nothing changed, say so, delete the clone and stop. If `commit` is `unknown` or is not in the kit's history, there is no common base: compare each kit file with the hub's copy directly, and treat every difference in a skill as a possible local edit.
3. **Tell the user** in a few plain lines what the update contains, and get a yes before changing anything.
4. **Apply, by kind of file:**
   - `.claude/hooks/` — first compare the hub's hook files with the kit's at the recorded commit. If any differ, the hooks were edited in this hub and the update will overwrite the edit: say so, and offer to share the edit back first. Then replace the folder with the kit's `template/.claude/hooks/`, removing files the kit no longer has. The hooks keep their log and working files in `.git/hub-hooks/`, so nothing in this folder needs preserving.
   - `.claude/settings.json` — take the kit's changes to the `hooks` block. Keep every other key, and keep any flag this hub added to a hook command.
   - Skills the kit changed — get the version this hub started from with `git -C <temp> show <commit>:template/.claude/skills/<name>/SKILL.md`. If the hub's copy is identical to it, replace it with the kit's new version. If the hub's copy has local edits, merge with `git merge-file <hub copy> <version at the recorded commit> <kit's new version>`, which keeps the local edits and adds the kit's change. If it reports conflicts, resolve each one by keeping the local edit and fitting the kit's change around it. Show the user the result either way.
   - Skills the kit added — add them. Skills that exist only in the hub — leave them alone. A skill the kit removed — ask.
   - `CLAUDE.md` — never overwrite. Show what changed in the kit's `template/CLAUDE.md` and propose the matching edits to the hub's constitution; apply the ones the user accepts.
   - `.gitignore` and `.gitattributes` — add lines the kit added. Never remove the hub's own lines.
   - `DESIGN.md` — replace with the kit's, unless the user has edited the hub's copy; then ask.
5. **Verify.** Note the last line of `.git/hub-hooks/hooks.log`, run `printf '{}' | sh .claude/hooks/run session-start` from the hub root, then read the log's end again. Printed text starting `Hub sync:` is a report about the hub, not a failure. A new log line reporting an unexpected error means the update is broken: restore `.claude/hooks/` with `git checkout -- .claude/hooks` and tell the user.
6. **Record.** Write the kit's new HEAD commit into `commit` in `.claude/kit.json`. Commit everything with the message `hub-update: <first 7 characters of that commit>`. The hooks push it at the end of the turn; confirm afterwards with `git status -sb`, and run `git push` if the hub is still ahead. The user's other machines receive the update through the normal sync.
7. **Clean up and report.** Delete the temporary clone, naming its folder literally in the command. Say what was replaced, what was merged with local edits, and what the user declined.

## Share an improvement

Only generic material may leave the hub: a skill, or hook code. Never notes, sources, transcripts, the hub's `CLAUDE.md`, or anything that names the user's areas, people or projects.

1. **Name the change**: which skill or hook file, and what it improves for someone else's hub. An improvement that only makes sense with this user's areas is not a kit change; say so and stop.
2. **Work in a clone of the kit**, in a temporary folder outside the hub, on a new branch. Copy only the files being shared, into their places under `template/.claude/`.
3. **Scrub.** The shared files must read correctly in a stranger's hub. Remove names of people, area names other than neutral examples, absolute paths, and references to tools only this user has. Then search the changed files for the user's name and email address, each area name from the hub's `CLAUDE.md`, names of people, clients and organisations that appear in the hub, and home-folder paths, and fix every hit. Examples inside a skill are the likeliest place for a real name to hide.
4. **Test hook changes.** From the kit clone, run `python3 -m unittest discover -s tests`, using `python` or `py -3` instead if that is the Python this machine has. Do not share hook code with a failing test.
5. **Show the user the complete diff** and explain that it will be public.
6. **Only on an explicit yes**, and only if the GitHub CLI is installed and signed in: `gh repo fork --remote` in the kit clone, push the branch to the fork, and `gh pr create` against the kit. Without the GitHub CLI, save the diff as a file and tell the user to attach it to a new issue on the kit's page. Never push to the kit, and never open the pull request, without that yes.
7. Delete the temporary clone.

## Rules

- The update never touches areas, notes, `sessions/` or `transcripts/`.
- If the hub's hooks have been edited locally, an update overwrites the edit. Say so before applying, and offer to share the edit back first.
