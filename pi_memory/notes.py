import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .warn import skipped

_FRONT = re.compile(r"\A---\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
_KEY = re.compile(r"^([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*\r?$", re.M)
_TAGS = re.compile(r"^tags:[ \t]*(.*?)[ \t]*\r?\n((?:[ \t]*-[ \t]+.*\r?\n?)*)", re.M)
_CORRECTIONS = re.compile(r"^## Corrections[ \t]*\r?$.*?(?=^## |\Z)", re.S | re.M)

_DATE = re.compile(r"(\d{4})-?(\d\d)-?(\d\d)(?!\d)(?:[ T_-]+(\d\d)[:.]?(\d\d)(?!\d))?")


@dataclass
class Note:
    path: Path
    meta: Dict[str, str]
    body: str
    when: Optional[datetime]
    tags: List[str] = field(default_factory=list)
    exact: bool = True  # False if only the day is known
    readable: bool = True

    def before(self, other: "Note") -> bool:
        """Certainly written earlier. Without both times, notes of one day have no order."""
        if self.when is None or other.when is None:
            return False
        if self.exact and other.exact:
            return self.when < other.when
        return self.when.date() < other.when.date()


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


def _when(text: str) -> Tuple[Optional[datetime], bool]:
    """The date a file name or date property starts with, and whether it has a time."""
    m = _DATE.match(text)
    if not m:
        return None, False
    day, hour, minute = "-".join(m.group(1, 2, 3)), m.group(4), m.group(5)
    for value, form, exact in (("%s %s%s" % (day, hour, minute), "%Y-%m-%d %H%M", True),
                               (day, "%Y-%m-%d", False)):
        try:
            return datetime.strptime(value, form).astimezone(), exact
        except (ValueError, OverflowError):
            pass
    return None, False


def _written(name: str, date: str) -> Tuple[Optional[datetime], bool]:
    """The file name counts; the date property fills in what it does not say."""
    when, exact = _when(name)
    if exact:
        return when, exact
    other, other_exact = _when(date)
    if when is None or (other_exact and other.date() == when.date()):
        return other, other_exact
    return when, exact


def _unquote(value: str) -> str:
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def _tags(front: str) -> List[str]:
    """Inline or as a list; Obsidian's property editor writes the list form."""
    m = _TAGS.search(front)
    if not m:
        return []
    parts = m.group(1).strip("[]").split(",") + re.findall(r"^[ \t]*-[ \t]+(.*)$", m.group(2), re.M)
    return [t for t in (_unquote(p.strip()) for p in parts) if t]


def _note(path: Path, raw: str) -> Note:
    front, body = _split(raw)
    meta = {k: _unquote(v) for k, v in _KEY.findall(front)}
    when, exact = _written(path.name, meta.get("date", ""))
    return Note(path, meta, body, when, _tags(front), exact)


def load_note(path: Path) -> Note:
    return _note(Path(path), read_raw(path))


def scan_notes(directory: Path) -> Tuple[List[Note], List[Note]]:
    """Notes newest first, and damaged ones, which at most tell which session they belong to."""
    notes, damaged = [], []
    for path in sorted(Path(directory).glob("*.md")):
        try:
            notes.append(load_note(path))
        except (OSError, ValueError) as e:
            skipped(path, e)
            if isinstance(e, UnicodeDecodeError):
                damaged.append(_note(path, path.read_bytes().decode("utf-8", "replace")))
            elif not isinstance(e, (FileNotFoundError, IsADirectoryError)):  # it is still there
                when, exact = _when(path.name)
                damaged.append(Note(path, {}, "", when, exact=exact, readable=False))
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


def set_status(path: Path, status: str, by: Optional[Path] = None) -> bool:
    """Change only the status properties. False if they already say this."""
    meta = load_note(path).meta
    link = "[[%s]]" % Path(by).stem if by else ""
    if meta.get("status") == status and meta.get("superseded_by", "") == link:
        return False
    updates = {"status": status}
    if link or meta.get("superseded_by"):
        updates["superseded_by"] = '"%s"' % link if link else ""
    set_meta(path, updates)
    return True


def checkable_text(note: Note) -> str:
    """The body without our own appended corrections."""
    return _CORRECTIONS.sub("", note.body).strip()
