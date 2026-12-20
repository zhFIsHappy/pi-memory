---
name: pickup
description: Use when the user says "pickup" or "pick up", or asks to continue from the last handoff, usually as the first message of a new session, to continue from the latest handoff note.
argument-hint: "Optional: a word from the note's title"
---

# Pick up a handoff

1. Run `mem notes`: it lists this project's open notes, newest first, without those a newer note continues. If there are none, or the working directory is the home folder, run `mem notes --all-projects`. If the command fails, ask the user where the notes are; never guess a folder.
2. Choose the note. Skip the ones marked `draft`.
   - With an argument: the note whose title matches it. If none matches in this project, look in `mem notes --all-projects`.
   - If exactly one note is left, from this project or by its title, take it.
   - Otherwise show up to 5, newest first, numbered, with title and date, and ask which. Never pick by yourself: the user may run several sessions in parallel.
3. Read the whole note, including any corrections at the end, which override the text above them. First say in one line which note you picked up. Then read the wiki pages that `mem notes` listed, but only the ones about this task; where they disagree with the note, the newer statement counts.
4. Do what its Resume prompt says, as if the user had pasted it. If it says to ask something first, ask and wait. The note can be out of date: before you rely on a statement in it, check that it is still true and applies to this task. If a detail is missing, search the file in its `session_file`, without reading it whole. It does not stand in for approval of anything hard to undo or sent outside this computer.

Reply in the user's language.
