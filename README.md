# pi-memory

Links [Pi](https://pi.dev) handoff notes to the sessions they came from, finds notes by project, checks them for mistakes and outdated statements, and builds a small linked wiki from them in your Obsidian vault. Needs only Python 3.9 or later, no dependencies.

## Install

```bash
git clone https://github.com/zhFIsHappy/pi-memory.git
cd pi-memory
./install.sh --dry-run --notes "/your/vault/your notes folder" --runner pi --reader PROVIDER/MODEL --judge PROVIDER/MODEL
```

Check what it prints, then run the same command without `--dry-run`. With `--runner claude` you can leave out the two models.

Nothing about your computer is assumed. The installer asks Pi's own settings (`PI_CODING_AGENT_DIR`, `PI_CODING_AGENT_SESSION_DIR`, `sessionDir`) and your `PATH` where things are. If it cannot find something, it changes nothing and tells you which option to add. `./install.sh --help` lists them all.

It writes a config file, links `mem` into a folder in your `PATH`, links three skills and the `/handoff` command into Pi's folders, and adds a short guide to Pi's user instructions. It never replaces existing files with the same name; if you already have a skill called `handoff`, `pickup` or `dream`, it names it so you can merge them. The links point into this folder, so don't move or delete it. Update with `git pull`, then run `./install.sh` again to link new skills; it keeps your config.

## Commands

| Command | What it does | Changes notes? |
|---|---|---|
| `mem notes [--all] [--all-projects]` | List the current project's open notes and wiki pages; a note that a newer one `continues` is hidden | No |
| `mem search WORD` | Search the current project's session text | No |
| `mem link [--apply]` | Match older notes to sessions | Only with `--apply`, and only unique matches |
| `mem dream [--dry-run] [--session ID]` | Check notes, find outdated ones, and draft notes for sessions that have none | Never existing ones; creates new drafts |
| `mem apply REPORT --only 1,3` | Write the chosen corrections and status changes | Appends corrections and sets `status`; existing text stays as it is |
| `mem stats` | Show how many findings you adopted, skipped or have not decided on | No |
| `mem accept NOTE` | Turn a draft into a regular note | Only `status` |
| `mem status NOTE STATUS [--by NEWER]` | Close or reopen a note yourself | Only `status` and `superseded_by` |
| `mem wiki [--dry-run]` | Update the wiki pages from the notes | No; writes only in the wiki folder |
| `mem config [KEY]` | Show the settings in use | No |

In Pi, `/handoff what comes next` saves the session as a note and continues from that note in a new session. The note is found by session id, so sessions running in parallel don't get mixed up. To continue later, say `handoff` to only save the note, and `pickup` in a new session: it takes this project's newest open note, or the one whose title matches the word you add. `/skill:dream` runs the checks. Session files are never written to.

`mem dream` sends session and note text, and `mem wiki` sends note text, to the model you configure. Make sure that is allowed for your data.

## Wiki

`mem wiki` keeps linked subject pages in `Wiki/` at the root of the Obsidian vault that holds your notes.

- A subject gets a page once two notes mention it. Until then, `Index.md` links straight to the one note.
- Every fact links to its note, and its supporting quote must really occur there. Obsidian's backlinks and graph then work both ways.
- A newer note can replace an older fact, which moves to "No longer true". Facts of superseded or deleted notes disappear.
- Reading a changed note again keeps its earlier facts while their quotes are still in it.
- Notes linked to a Pi session are used only after `mem dream` has checked them. Statements it reported as wrong are left out.
- Text you write above or below the marked block is kept. Pages you made yourself, or edited inside the block, are never overwritten.

## Projects

A project is a git repository; all its worktrees count as the same one. Outside a repository it is the folder. `mem dream` names open notes it cannot check because their session is not in `sessions_dir`.

## Outdated notes

`mem dream` compares each new note with up to 8 older open notes of the same project or with a shared tag. It proposes closing notes that are done or superseded, and correcting statements that are no longer true. Nothing is written until you pick numbers with `mem apply`. `mem notes` hides closed notes and marks open ones older than `old_after_days`. `mem apply REPORT --only 1,3` also records the other numbers as skipped, and `--none` skips all; `mem stats` adds this up. What you adopted or skipped is not reported again unless there is new evidence. You can also set a status yourself: `mem status NOTE done`, or `mem status NOTE superseded --by NEWER`.

## Dates

A note's date comes from the start of its file name (`2026-12-20 1015 topic.md`; `2026-12-20-topic.md` and `20261220-1015` work too), otherwise from its `date` property. Notes with only a day are never linked to a session automatically. Notes without any date are listed last and not compared.

`mem dream` waits 12 hours after a session was last used before it drafts a note for it, unless you name the session.

## Config

`mem config` shows where the config file is and every value in use.

- `notes_dir`, `sessions_dir`: your notes and Pi's sessions. Both must already exist.
- `wiki_dir`: optional; the default is `Wiki` in the vault that holds the notes.
- `state_dir`: progress and reports.
- `runner`: `claude` (uses your Claude Code login) or `pi` (uses your Pi login).
- `claude_command`, `pi_command`: the start command, as a list. If Pi needs another Node version: `["env", "PATH=/path/to/node/bin:/usr/bin:/bin", "/path/to/pi"]`.
- `reader`, `judge`: the model that reads the sessions and the model that decides. With `runner` set to `pi`, include the provider.
- `chunk_chars`: how many characters the reader gets at a time, at least 1000.
- `audit_every`: the judge reads the whole session for one in this many notes. `0` turns it off.
- `old_after_days`: when `mem notes` starts to warn about an open note's age.

The config file is `$MEM_CONFIG` if set, otherwise `pi-memory/config.json` in `$XDG_CONFIG_HOME` or `~/.config`.

## Setting up another computer

1. In Pi, have the agent run `echo "$PI_SESSION_FILE"` with its bash tool and confirm it is not empty.
2. If you already have handoff or similar skills, or a wiki, compare them first. The installer and `mem wiki` leave existing files alone.
3. Install as above, then check the folders with `mem config`.
4. Preview with `mem link`. If it looks right, run it with `--apply`.
5. Try one session with `mem dream --session ID`. Check the results by hand on about 5 real notes before running everything.
6. Run `mem wiki --dry-run`, then `mem wiki`.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

The tests of `/handoff` run your real Pi against a fake model on your computer, and are skipped if Pi does not start. Tested with Pi 1.3.0.

## Third party

`skills/handoff` is adapted from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT). See `THIRD_PARTY_LICENSES`.
