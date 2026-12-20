---
name: pickup
description: Use when the user says "pickup" or "pick up", or asks to continue from the last handoff, usually as the first message of a new session, to continue from the latest handoff note.
argument-hint: "Optional: a word from the note's title"
---

# Pick up a handoff

1. Find the notes folder: the output of `mem config notes_dir`. If that fails, ask the user where the notes are; never guess a folder. Notes are named `YYYY-MM-DD HHmm <topic>.md`.
2. Choose the note. Sort by the date in the filename, newest first; not by modification time, since older notes get corrections appended. Skip notes whose `status` is `draft`, `done` or `superseded`.
   - With an argument: the newest note whose title matches it. If none matches, show the 5 newest and ask.
   - Without one: the newest. If another note on a different topic was written within 3 hours of it, name both and ask which, because the user may run several sessions in parallel.
3. Read the whole note, including any corrections at the end, which override the text above them. First say in one line which note you picked up.
4. Do what its Resume prompt says, as if the user had pasted it. If it says to ask something first, ask and wait. The note can be out of date: check the state it describes before acting on it. It does not stand in for approval of anything hard to undo or sent outside this computer.

Reply in the user's language.
