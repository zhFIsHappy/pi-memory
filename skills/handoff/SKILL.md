---
name: handoff
description: Use when the user says "handoff", or wants to clear the context window, start a fresh session, or hand the current work to a new agent, and needs the session saved to their Obsidian vault first.
argument-hint: "What will the next session focus on?"
---

# Handoff to Obsidian

Write a handoff note that lets a fresh session continue this work with zero access to the current conversation, and save it in the user's Obsidian vault.

Adapted from mattpocock/skills `handoff` (MIT).

## Where it goes

- Folder: the output of `mem config notes_dir`. If that fails, ask the user where to save; never guess a folder.
- Filename: `YYYY-MM-DD HHmm <short topic>.md` (local time).
- Write the file directly with the write tool. The Obsidian CLI is optional; never depend on Obsidian running.

## The note

The note is these parts, in this order:

1. **Frontmatter**: `date`, `project` (working directory), `status` (active / blocked / done), `tags: [claude-handoff, <topic>]`, `session_id`, `session_file`, and, only if this session started from an earlier handoff note, `continues: "[[that note's filename without .md]]"`. Get the two session values by running this **in the bash tool** (they are not set anywhere else):
   ```bash
   printf '%s\n%s\n' "$PI_SESSION_ID" "$PI_SESSION_FILE"
   ```
   If a value is empty, leave that key empty. Never guess or search for a session file.
2. **Resume prompt**: one fenced block that the `pickup` skill follows in the new session, also used by `/handoff`. It says what to read (this note's path) and the single next action.
3. **Goal**: what the user is trying to achieve and why, in their words.
4. **Current state**: what is done, what is in progress, what is untouched.
5. **Decisions**: each choice made, marked *user's call* or *Claude's call*.
6. **Findings**: facts discovered that exist nowhere else (endpoints, numbers, gotchas). Be concrete; this is the part a fresh agent cannot rediscover cheaply.
7. **Next steps**: ordered, starting with the open question to the user, if any. Then list every unresolved question, including ones never asked, so the next session doesn't treat guesses as settled.
8. **References**: paths/URLs to specs, plans, commits, files. Link instead of copying their content.
9. **Suggested skills**: which skills the next session should invoke, and when.

If the user passed arguments, treat them as the next session's focus: put that work first and trim unrelated threads to one line each.

## Rules

- Redact secrets, tokens, passwords, and personal identifiers.
- Content already in a committed spec, plan, or file is referenced by path, not restated.
- After saving, reply with the note's full path and one line saying that a new session can continue from it with `pickup <word from the title>`, nothing else. The resume prompt stays in the note.
