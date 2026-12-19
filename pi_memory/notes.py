import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .warn import skipped

_FRONT = re.compile(r"\A---\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
_KEY = re.compile(r"^([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*\r?$", re.M)
_CORRECTIONS = re.compile(r"^## Corrections[ \t]*\r?$.*?(?=^## |\Z)", re.S | re.M)


@dataclass
class Note:
    path: Path
    meta: Dict[str, str]
    body: str
    when: Optional[datetime]


def read_raw(path: Path) -> str:
    """Read without translating line endings, so writes can keep them."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def atomic_write(path: Path, text: str) -> None:
    path = Path(path)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".mem-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        os.unlink(tmp)
        raise


def _split(raw: str) -> Tuple[str, str]:
    m = _FRONT.match(raw)
    return (m.group(1), raw[m.end():]) if m else ("", raw)


def _when(name: str) -> Optional[datetime]:
    try:
        return datetime.strptime(name[:15], "%Y-%m-%d %H%M").astimezone()
    except ValueError:
        return None


def _note(path: Path, raw: str) -> Note:
    front, body = _split(raw)
    return Note(path, dict(_KEY.findall(front)), body, _when(path.name))


def load_note(path: Path) -> Note:
    return _note(Path(path), read_raw(path))


def scan_notes(directory: Path) -> Tuple[List[Note], List[Note]]:
    """Notes newest first, and damaged ones, which only tell which session they belong to."""
    notes, damaged = [], []
    for path in sorted(Path(directory).glob("*.md")):
        try:
            notes.append(load_note(path))
        except (OSError, ValueError) as e:
            skipped(path, e)
            if isinstance(e, UnicodeDecodeError):
                damaged.append(_note(path, path.read_bytes().decode("utf-8", "replace")))
    notes.sort(key=lambda n: n.when.timestamp() if n.when else float("-inf"), reverse=True)
    return notes, damaged


def list_notes(directory: Path) -> List[Note]:
    return scan_notes(directory)[0]


def set_meta(path: Path, updates: Dict[str, str]) -> None:
    raw = read_raw(path)
    m = _FRONT.match(raw)
    if not m:
        lines = "".join("%s: %s\n" % kv for kv in updates.items())
        atomic_write(path, "---\n%s---\n%s" % (lines, raw))
        return
    front, rest = m.group(1), raw[m.end(1):]
    newline = "\r\n" if raw.startswith("---\r\n") else "\n"
    for key, value in updates.items():
        line = "%s: %s" % (key, value)
        front, count = re.subn(r"^%s:[^\r\n]*" % re.escape(key), lambda _: line,
                               front, count=1, flags=re.M)
        if not count:
            front += line + newline
    atomic_write(path, "---" + newline + front + rest)


def checkable_text(note: Note) -> str:
    """The body without our own appended corrections."""
    return _CORRECTIONS.sub("", note.body).strip()
