# pi-memory

Links [Pi](https://pi.dev) handoff notes to the sessions they came from, finds notes by project, and cheaply checks notes for mistakes. Needs only Python 3.9 or later, no dependencies.

## Install

```bash
git clone https://github.com/zhFIsHappy/pi-memory.git
cd pi-memory
./install.sh --dry-run   # see what it would change
./install.sh
```

This creates a config file, links `mem` into `~/.local/bin`, links two skills into `~/.agents/skills`, and appends a short guide to `~/.pi/agent/AGENTS.md`. It never replaces existing files with the same name. The links point into this folder, so don't move or delete it. Update with `git pull`.

## Commands

| Command | What it does | Changes notes? |
|---|---|---|
| `mem notes` | List the current project's notes | No |
| `mem search WORD` | Search the current project's session text | No |
| `mem link [--apply]` | Match older notes to sessions | Only with `--apply`, and only unique matches |
| `mem dream [--dry-run] [--session ID]` | Check notes, and draft notes for sessions that have none | Never existing ones; creates new drafts |
| `mem apply REPORT --only 1,3` | Append the chosen corrections to the end of the notes | Yes, existing text stays as it is |
| `mem accept NOTE` | Turn a draft into a regular note | Only `status` |

In Pi, use `/skill:handoff` and `/skill:dream`. Session files are never written to.

`mem dream` sends session text to the model you configure. Make sure that is allowed for your data.

## Config: `~/.config/pi-memory/config.json`

- `notes_dir`, `sessions_dir`, `state_dir`: where notes, Pi sessions, and progress and reports live. The first two must already exist.
- `runner`: `claude` (uses your Claude Code login) or `pi` (uses your Pi login).
- `claude_command`, `pi_command`: the start command, as a list. If Pi needs another Node version: `["env", "PATH=/path/to/node/bin:/usr/bin:/bin", "~/.pi/agent/bin/pi"]`.
- `reader`, `judge`: the model that reads the sessions and the model that decides. With `runner` set to `pi`, include the provider, e.g. `anthropic/claude-haiku-5-5`.
- `chunk_chars`: how many characters the reader gets at a time, at least 1000.
- `audit_every`: the judge reads the whole session for one in this many notes. `0` turns it off.

## Setting up another computer

1. In Pi, have the agent run `echo "$PI_SESSION_FILE"` with its bash tool and confirm it is not empty.
2. If you already have handoff or similar skills, compare them first, then decide whether to replace them. The installer leaves them alone.
3. Run `./install.sh`, then edit the config: folders, `runner`, and model names with their provider.
4. Preview with `mem link`. If it looks right, run it with `--apply`.
5. Try one session with `mem dream --session ID`. Check the results by hand on about 5 real notes before running everything.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

## Third party

`skills/handoff` is adapted from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT). See `THIRD_PARTY_LICENSES`.
