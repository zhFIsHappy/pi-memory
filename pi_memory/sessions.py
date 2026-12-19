"""Read Pi session files. Nothing here ever writes to them."""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator, List, Optional

from .warn import skipped

ERROR_CHARS = 500


@dataclass
class Message:
    line: int
    role: str
    ts: datetime
    text: str


@dataclass
class Session:
    path: Path
    id: str
    cwd: str
    start: datetime  # first message, not when Pi was opened
    end: datetime
    messages: List[Message]


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    parts = [p.get("text", "") for p in content or []
             if isinstance(p, dict) and p.get("type") == "text"]
    return "\n".join(parts).strip()


def _header(path: Path) -> Optional[dict]:
    with open(path, encoding="utf-8", errors="replace") as f:
        try:
            head = json.loads(f.readline())
        except ValueError:
            return None
    if isinstance(head, dict) and head.get("type") == "session" and head.get("id"):
        return head
    return None


def load_session(path: Path) -> Session:
    path = Path(path)
    head = _header(path)
    if head is None:
        raise ValueError("Not a Pi session file: %s" % path)
    entries, leaf = {}, None
    with open(path, encoding="utf-8", errors="replace") as f:
        for number, raw in enumerate(f, 1):
            if number == 1:
                continue
            try:
                entry = json.loads(raw)
            except ValueError:  # Pi may still be writing this line
                continue
            if isinstance(entry, dict) and entry.get("id"):
                leaf = entry["id"]
                entries[leaf] = (number, entry)

    branch, seen = [], set()
    while leaf in entries and leaf not in seen:
        seen.add(leaf)
        branch.append(entries[leaf])
        leaf = entries[leaf][1].get("parentId")
    branch.reverse()

    opened = _time(head["timestamp"])
    messages = []
    for number, entry in branch:
        message = entry.get("message")
        if entry.get("type") != "message" or not isinstance(message, dict):
            continue
        role, text = message.get("role"), _text(message.get("content"))
        if role == "toolResult" and message.get("isError"):
            role, text = "toolError", text[:ERROR_CHARS]
        if text and role in ("user", "assistant", "toolError"):
            ts = _time(entry["timestamp"]) if entry.get("timestamp") else opened
            messages.append(Message(number, role, ts, text))
    start, end = (messages[0].ts, messages[-1].ts) if messages else (opened, opened)
    return Session(path, head["id"], head.get("cwd") or "", start, end, messages)


def _files(directory: Path) -> List[Path]:
    return sorted(Path(directory).rglob("*.jsonl"))


def iter_sessions(directory: Path) -> Iterator[Session]:
    for path in _files(directory):
        try:
            session = load_session(path) if _header(path) is not None else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            skipped(path, e)
            continue
        if session is not None:
            yield session


def find_session(directory: Path, session_id: str) -> Optional[Path]:
    for path in _files(directory):
        head = _header(path)
        if head is not None and head["id"] == session_id:
            return path
    return None


def _label(m: Message) -> str:
    return "[L%d %s %s]\n" % (m.line, m.role, m.ts.strftime("%Y-%m-%dT%H:%M"))


def _render_one(m: Message) -> str:
    return _label(m) + m.text + "\n\n"


def _pieces(m: Message, size: int) -> Iterator[str]:
    """The rendered message, cut at line ends where possible; every piece keeps the label."""
    label, text = _label(m), m.text
    room = max(size - len(label) - 2, 1)
    while len(text) > room:
        cut = text.rfind("\n", room // 2, room) + 1 or room
        yield label + text[:cut] + "\n\n"
        text = text[cut:]
    yield label + text + "\n\n"


def render(messages: List[Message]) -> str:
    return "".join(_render_one(m) for m in messages)


def chunk(messages: List[Message], size: int) -> List[str]:
    parts = [""]
    for piece in (p for m in messages for p in _pieces(m, size)):
        if parts[-1] and len(parts[-1]) + len(piece) > size:
            parts.append("")
        parts[-1] += piece
    return [p for p in parts if p]
