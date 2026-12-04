# Setting up a hub

This file is addressed to Claude. The person you are working with has opened Claude Code in a copy of this starter kit and asked you to set them up. Work through the steps in order.

## Ground rules

- **The person may not be an engineer.** Say in plain words what each step does and why, before you do it. Do not narrate git internals.
- **Ask, do not guess.** The hub's location, its areas and its routing rules are the person's decisions. Where a step says to ask, stop and ask.
- **The kit is not the hub.** Never turn this folder into the hub. The hub is a new folder made from `template/`, with its own git history.
- **No secrets in the session.** Never ask the person to type or paste a password, token or key here, and never echo one. Sign-ins happen in the browser or in the person's own terminal.
- Read `DESIGN.md` before the interview in step 5, so you can explain the reasons behind the conventions when asked.
- Run shell commands with the Bash tool. On Windows that is Git Bash, which comes with Git for Windows. The commands in this file work there, on macOS and on Linux.

## 1. Say what they are getting

Before changing anything, tell the person, briefly:

- A hub is a folder of plain files, versioned with git, that Claude Code reads and writes. It holds their notes, decisions, sources and deliverables, organised into a few areas they choose.
- Every Claude Code session started in the hub is archived word for word, and every change is committed and pushed automatically. That is what makes it safe to let Claude edit things: everything can be undone.
- **Because sessions are archived verbatim, the hub will contain everything they say or paste in it.** Its remote copy must be private, and they should never put a password or key into a session.

Ask whether they want to go ahead.

## 2. Check what is installed

The hub needs git 2.28 or newer and Python 3.9 or newer. Check with `git --version`, then `python3 --version`, `python --version` and `py --version`. One working Python is enough; the hooks find it under any of those names. A reply that mentions the Microsoft Store is Windows' placeholder, not a Python.

**Windows**

- No git: Claude Code has no Bash tool yet, only PowerShell. Install Git for Windows from PowerShell with `winget install -e --id Git.Git --accept-source-agreements --accept-package-agreements`. If you cannot run PowerShell yourself, ask the person to paste that command into a PowerShell window. Then ask them to close and reopen Claude Code and say "continue the setup".
- No Python: `winget search Python.Python.3` lists the current versions; install one with the same two `--accept` flags, for example `winget install -e --id Python.Python.3.13 --accept-source-agreements --accept-package-agreements`. A newly installed program is only found after Claude Code is restarted.
- Run `git config --global core.longpaths true`. Without it, long dated filenames fail on Windows.
- In the Bash tool, write Windows folders with forward slashes: `C:/Users/<name>/my-hub`, not `C:\Users\<name>\my-hub`.

**macOS**

- git and `python3` both come with Apple's command line developer tools. On a Mac without them, the version checks above themselves open a system dialog offering to install them; otherwise run `xcode-select --install`. Either way the person has to click through the dialog, and the install takes several minutes.

**Linux**

- Install git and Python 3 with the distribution's package manager if either is missing.

Check the git identity with `git config --global user.name` and `git config --global user.email`. If either is empty, ask the person for the name and email to record on their commits, and set them.

## 3. Choose where the hub lives

Ask the person for a short name for their hub and where to put it. Suggest a folder directly under their home directory.

- It must not be inside this kit folder.
- It must not be inside a folder that a sync service manages (Dropbox, OneDrive, iCloud Drive, Google Drive). On Windows, `Documents` and `Desktop` are often inside OneDrive. Sync services corrupt git repositories; the hub syncs through its git remote.
- If the folder already exists and is not empty, stop and ask.

## 4. Create the hub from the template

From the kit folder, with `HUB` standing for the chosen location:

```sh
mkdir -p "$HUB"
cp -R template/. "$HUB"/
cp DESIGN.md "$HUB"/
cp LICENSE "$HUB"/.claude/KIT-LICENSE
printf '{"source": "%s", "commit": "%s"}\n' "$(git remote get-url origin 2>/dev/null || printf '%s' https://github.com/leosiriusdawn/mission-control-kit)" "$(git rev-parse HEAD 2>/dev/null || printf unknown)" > "$HUB"/.claude/kit.json
cd "$HUB"
git init -b main
```

`.claude/kit.json` records where this kit came from and which version of it the hub was made from; `/hub-update` reads it later to bring in kit improvements. Read the file back and check it is one line of valid JSON whose `source` is a web address. If this kit folder is not a git clone, `commit` is `unknown`, which `/hub-update` copes with. `.claude/KIT-LICENSE` is the kit's licence notice, which its terms ask copies to keep.

Then confirm the hidden files arrived: `.gitignore`, `.gitattributes`, `.claude/settings.json`, `.claude/hooks/run`, `.claude/kit.json` and the five folders under `.claude/skills/`. If any is missing, the copy skipped hidden files: fix that before going on.

Do not commit yet.

## 5. Interview: areas and routing rules

This is the step that cannot be templated. The aim is three to five starting areas and one mechanical routing rule for each.

An **area** is a lasting domain of the person's life or work: something that will still be producing material in a year. A task that will be finished next month is not an area; it is a note inside one. More areas can be added at any time with `/new-area`, and that is cheap, so start with few.

Ask, in conversation and not as a form:

- What are the main things you are working on or responsible for at the moment?
- What kinds of material pile up that you can never find again?
- What do you produce: documents, plans, drafts, applications, reports?
- Is there something you would like to be able to ask across all of it?

Propose areas from the answers and let the person correct them. For each agreed area, settle:

- a kebab-case directory name, short and unambiguous, such as `house-build`;
- a one-line purpose;
- a routing rule in the form "X, Y, Z → `area/`", listing the kinds of material that belong there.

Test the rules before accepting them. Make up six or seven realistic items from what the person told you and route each one. Every item must land in exactly one area or, if none fits, in `inbox/`. Where two rules both claim an item, sharpen the wording with the person until only one does. A rule you cannot state mechanically means the area is mis-scoped.

Then write the result:

1. For each area create `<area>/STATUS.md` and `<area>/decisions.md`, copying the two layouts given under "Spine files" in `.claude/skills/new-area/SKILL.md` in the hub. Do not create `sources/`, `notes/` or `outputs/`.
2. In the hub's `CLAUDE.md`, set the title, add the areas to the Map and add the routing rules. The frontmatter example and the Search section use `house-build` as a sample area: replace it, and the sample title and tags, with one of the person's own areas.
3. In the hub's `INDEX.md`, set the date and add one row per area.
4. Delete every `SETUP:` marker. Search the whole hub for `SETUP:`, hidden folders included and `.git` excluded, and confirm nothing is left.

Show the person the finished Map and routing rules and get a yes. Then commit everything with the message `hub: initial setup`.

## 6. Keep transcripts from being deleted

Claude Code deletes its own local session transcripts after 30 days by default. The hub archives each of its sessions when the session ends, but a session whose end is missed is caught up later from the local copy, so the local copy must still exist.

In the **user-level** settings file, add `"cleanupPeriodDays": 3650`. The file is `~/.claude/settings.json`; on Windows `~` means the user profile folder, so `%USERPROFILE%\.claude\settings.json`. Read the file first. Merge the key into the existing JSON and keep every other key; do not overwrite the file. If the key is already there with a value of 3650 or more, leave it. If the file is not valid JSON, stop and tell the person. If the file or its folder does not exist, create them, with the file containing only that key.

This setting is per machine. It is not part of the hub and does not travel with it.

## 7. Create the private remote

Explain first: the remote is the backup and the way a second computer stays in step, and it will hold every session verbatim, so it must be private. A public repository is not an option.

Any private git host works. For GitHub:

- If the `gh` command is installed and signed in (`gh auth status`): `gh repo create <hub-name> --private --source . --remote origin --push`.
- Otherwise ask the person to create a new repository in the browser, set to **Private**, with no README, no .gitignore and no licence, and to give you its HTTPS address. Then `git remote add origin <address>` and `git push -u origin main`.

Prefer the HTTPS address. The hooks never answer a prompt, so with an SSH address the key must be loaded in an agent and the host already trusted: the manual push below does the first connection, and a key that asks for its passphrase each time will make every automatic push fail.

The first push may open a browser window for sign-in. The person completes it there. If git asks for a username or password in the terminal instead, stop: GitHub does not accept account passwords there, so that prompt cannot succeed. Have the person sign in with GitHub's own tool in a terminal window of their own: install the GitHub CLI (`winget install -e --id GitHub.cli` on Windows, `brew install gh` on a Mac with Homebrew, or the installer from cli.github.com), run `gh auth login` and choose the browser sign-in, then run `gh auth setup-git`. After that the push works. Do not have them paste a credential into the session.

Afterwards confirm two things: that `git status -sb` shows `main` tracking `origin/main` with nothing ahead, and that the repository is private (`gh repo view --json visibility`, or ask the person to look at its page).

## 8. Verify the hooks

Everything specific to the hooks is in this section.

The hub's `.claude/settings.json` runs `.claude/hooks/run` with one of three events: `session-start`, `turn-end`, `session-end`. The hooks need no per-machine setup. They always exit 0 and write problems to `.git/hub-hooks/hooks.log` inside the hub, which is where to look if any check below fails.

**a. Pipe-test.** The hooks archive only transcripts named by a session id, as Claude Code names them, so the test file needs such a name. Make a new empty folder outside both the hub and the kit (on Windows, make it under the person's home folder so that it has an ordinary `C:/Users/...` path, not with `mktemp`), and write a one-line transcript into it as `00000000-0000-4000-8000-000000000001.jsonl`, with the current date and time in UTC as the timestamp:

```json
{"type":"user","timestamp":"<now, as 2026-01-31T12:00:00Z>","message":{"content":"hub setup test"}}
```

From the hub folder, with the path to that file written with forward slashes (on Windows, `C:/Users/...`):

```sh
printf '{"session_id":"00000000-0000-4000-8000-000000000001","transcript_path":"%s"}' "<path>/00000000-0000-4000-8000-000000000001.jsonl" | sh .claude/hooks/run session-end
```

Expect a new `.jsonl` and `.md` pair under `transcripts/<year>/<month>/` whose name ends in `-00000000`, a new commit (`git log --oneline -3`), and that commit on the remote (`git fetch`, then `git status -sb` shows nothing ahead). Leave the archived test record in place: `transcripts/` is never edited. Delete the temporary folder.

Then test the other two events:

```sh
printf 'hook test\n' > inbox/hook-test.md
printf '{"session_id":"00000000-0000-4000-8000-000000000001"}' | sh .claude/hooks/run turn-end
printf '{"session_id":"00000000-0000-4000-8000-000000000001"}' | sh .claude/hooks/run session-start
```

Run by hand like this, each hook finishes before its command returns. Expect a commit containing `inbox/hook-test.md`, pushed. `session-start` should print nothing and exit 0: anything it has to report is a paragraph starting `Hub sync:`. Remove `inbox/hook-test.md` afterwards, commit the removal with the message `hub: remove hook test file`, and run `git push`.

**b. A real session.** The pipe-test shows the code works; only a real session shows that Claude Code runs it on this machine. Keep this setup session open and ask the person to:

1. open a second Claude Code session in the hub's top folder (not a folder inside it: started from a subfolder, Claude Code does not load the hub's hooks), using the app they intend to use day to day (if it asks whether to trust the folder, accept: the hooks are the ones this kit installed);
2. ask it to write a one-line note into `inbox/`;
3. end that session the way they normally would.

Then check from here, with `git -C "$HUB"`: a `turn:` commit containing the note, a `session:` commit containing a new pair under `transcripts/`, and both on the remote.

**c. What this settles.** Claude Code's documentation leaves three things unstated, and step b is how each is settled on this machine. Tell the person which you confirmed and which you could not:

1. Whether the session-end hook runs when a window is closed in the desktop app or an editor extension, as it does when a terminal session is exited. If the transcript did not arrive, it is not lost: the next session's hooks catch it up. Say so, and suggest they end sessions with the exit command where they can.
2. Whether project hooks and project skills behave in the desktop app as they do in the terminal. If the commits did not appear at all from the app, the terminal is the supported way to use the hub.
3. What form the transcript path takes on Windows. If the transcript pair is missing while the `turn:` commit is present, read `.git/hub-hooks/hooks.log` and report what it says.

## 9. A second computer

The hooks, skills and constitution travel with the hub, so a second machine needs very little. When the person asks to add one, on that machine:

1. Install git and Python as in step 2, including `core.longpaths` on Windows.
2. Clone the **hub's** remote, not this kit, to a folder outside any sync service. It must be a `git clone`: a folder made with `git init` and pointed at the remote afterwards shares no history with the hub, and the hooks refuse to commit in it.
3. Set `cleanupPeriodDays` as in step 6.
4. Open Claude Code in the clone and repeat step 8b.

Nothing else. Two habits are worth passing on: let a session end before moving to the other computer when that is easy, and do not be alarmed if a session opens by saying the hub had diverged, because Claude merges it then.

## 10. Optional extras

- `extras/import-claude-ai-export.py` imports an exported claude.ai history into the hub. See its `--help`. Offer it if the person has a claude.ai history they care about.
- Later improvements to the kit's hooks and skills are brought into the hub with `/hub-update`, run in a hub session. Nothing to do now.
- To let hub sessions read a folder outside the hub, add its path under `permissions.additionalDirectories` in the hub's `.claude/settings.local.json`. That file is per machine and is not committed, because the path differs on each computer.

## 11. Hand over

Finish by telling the person, in plain words:

- where the hub is, what it is called, and where its private remote is;
- their areas and the routing rule for each;
- how to use it: always start Claude Code in the hub's top folder, never in a folder inside it, because nothing is saved or archived from a session started in a subfolder; drop anything unfiled into `inbox/`; say `/wrap` at the end of a session that mattered; `/new-area` when a new domain appears; `/synthesise <topic>` to ask across areas;
- what is automatic: every turn is committed and pushed, and every session is archived;
- what does not sync: large media and recordings stay on the machine that made them, and a file over 95 MB or with a name Windows cannot use is held back and reported at the next session start;
- the privacy rule once more: everything said in a hub session is kept, so no passwords or keys;
- the results of step 8c, including anything you could not confirm;
- that this kit folder can now be deleted. Saying `/hub-update` in a hub session fetches any later improvements to the kit.
