# mission-control-kit

A starter kit for a personal knowledge hub that Claude Code keeps for you.

## What a hub is

A hub is a folder of plain files on your own computer. It holds your notes, decisions, reference material and finished work, organised into a few areas that you choose, such as a house build, your writing or a business. You work in it by talking to Claude Code, which files things, keeps each area's status and decision log up to date, and can answer questions across all of it.

Three things make it more than a folder:

- **Everything is kept.** Every conversation you have in the hub is archived word for word, and every change to every file is saved as you go. Anything can be undone.
- **Filing is by rule, not by mood.** The hub has a short written constitution saying what goes where. Claude follows it the same way every time, and puts anything unclear in an inbox rather than guessing.
- **It follows you between computers.** The hub syncs itself through a private online copy, so you can use it on a Windows PC, a Mac and a Linux machine in turn.

The files are ordinary Markdown. You can read and edit them with any editor, and nothing is locked inside an app.

## What you need

- Claude Code.
- git, and Python 3.9 or newer. Setup checks for both and helps you install them.
- An account with a git host that offers private repositories, such as GitHub.

## How to start

1. Put this kit somewhere on your computer: `git clone https://github.com/leosiriusdawn/mission-control-kit`, or download it as a zip and unpack it.
2. Open Claude Code in the kit folder.
3. Say: **"Read SETUP.md and set me up."**

Claude will ask where you want your hub, talk with you about what you want to keep in it, create it, connect it to a private online copy and check that everything works. Allow half an hour, most of it conversation.

Day to day you then start Claude Code in your hub's top folder, not in this kit and not in a folder inside the hub. A session started in a subfolder is not saved or archived.

## Privacy: read this first

Your hub records every session in it word for word and uploads it to the hub's online copy when the session ends. That copy must be **private**; setup insists on it. Do not type or paste passwords, card numbers or keys into a hub session, because they would be kept too.

## What is in the box

| Path | What it is |
|---|---|
| `SETUP.md` | The setup instructions Claude follows |
| `DESIGN.md` | Why the hub is built the way it is, and what was left out |
| `template/CLAUDE.md` | The constitution: the map, filing rules and conventions Claude follows in your hub |
| `template/.claude/skills/` | The hub's five commands: `/wrap`, `/file-inbox`, `/new-area`, `/synthesise`, `/hub-update` |
| `template/.claude/hooks/` | The code that archives sessions and keeps the hub saved and in sync |
| `template/.claude/settings.json` | Tells Claude Code when to run that code |
| `extras/` | Optional add-ons, such as an importer for an exported claude.ai history |
| `tests/` | Tests for the hook code, for people changing the kit |

The five commands:

- `/wrap` — at the end of a session, boil it down to a short note and record what was decided.
- `/file-inbox` — sort whatever you dropped in the inbox into the right areas.
- `/new-area` — add a new area when a new part of your life or work needs one.
- `/synthesise <topic>` — look across every area for what connects.
- `/hub-update` — bring later improvements to this kit into your hub.

## A second computer

Set the hub up once. On another computer you clone your hub's private copy and open Claude Code in it; `SETUP.md` has a short section for this. The second machine needs git and Python and nothing else.

Recordings, video and other large media are not synced. They stay on the computer that made them.

## Updating

Your hub owns its copies of the constitution and the commands, and you are free to edit them. It also remembers which version of the kit it was made from. Say `/hub-update` in a hub session and Claude fetches this kit, replaces the hook code, adds any new commands, and merges changes to existing commands with your own edits. One update reaches all your computers through the hub's normal sync.

If you improve a command and think others would want it, `/hub-update` also prepares it as a pull request to this kit. It copies only the command or hook files, checks them for anything personal, and shows you exactly what would become public before anything is sent.

## Licence

MIT. See `LICENSE`.

## How far it has been tested

The design ran daily for six months on one Linux machine before this kit was made from it. Support for Windows and macOS, and for moving between machines, was added for the kit.

- The hook code has automated tests that drive it against real git repositories. They run on Linux, Windows and macOS for every change, on Python 3.9 and 3.13; the repository's Actions tab shows the current result. A dozen tests that need Unix-only fixtures are skipped on Windows.
- The setup instructions were followed from scratch by a fresh Claude on Linux and produced a working hub.
- Not yet observed: Claude Code itself running the hooks on Windows or macOS, and the desktop app on any system. Setup ends with a check on your own computer for that reason, and tells you plainly what it could and could not confirm.
