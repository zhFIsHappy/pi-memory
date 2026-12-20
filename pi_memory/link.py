from dataclasses import dataclass
from datetime import timedelta
from typing import List

from .notes import Note
from .projects import recorded
from .sessions import Session

SLACK = timedelta(minutes=10)


@dataclass
class LinkResult:
    note: Note
    matches: List[Session]


def candidates(note: Note, sessions: List[Session]) -> List[Session]:
    project = recorded(note.meta.get("project"))
    if project is None or note.when is None:
        return []
    first = last = note.when
    if not note.exact:
        last = first + timedelta(days=1)
    return [s for s in sessions
            if recorded(s.cwd) == project and s.start - SLACK <= last and first <= s.end + SLACK]


def plan_links(notes: List[Note], sessions: List[Session]) -> List[LinkResult]:
    return [LinkResult(n, candidates(n, sessions)) for n in notes]
