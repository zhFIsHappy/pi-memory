import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

START = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def msg(role, text, parent="prev", **kw):
    """One message entry. parent="prev" chains to the entry before it."""
    return {"role": role, "text": text, "parent": parent, **kw}


def entry_lines(entries, start=START, first=1, prev=None):
    lines = []
    for n, e in enumerate(entries, first):
        eid = e.get("id", "e%d" % n)
        parent = prev if e["parent"] == "prev" else e["parent"]
        content = e["text"]
        if isinstance(content, str) and not e.get("raw"):
            content = [{"type": "text", "text": content}]
        message = {"role": e["role"], "content": content}
        if "isError" in e:
            message["isError"] = e["isError"]
        lines.append(json.dumps({
            "type": "message", "id": eid, "parentId": parent,
            "timestamp": iso(start + timedelta(minutes=n)), "message": message,
        }, ensure_ascii=False))
        prev = eid
    return lines


def write_session(directory, cwd, entries, sid="s1", start=START):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ("%s.jsonl" % sid)
    head = json.dumps({"type": "session", "version": 3, "id": sid,
                       "timestamp": iso(start), "cwd": str(cwd)})
    path.write_text("\n".join([head] + entry_lines(entries, start)) + "\n", encoding="utf-8")
    return path


def append_messages(path, entries, first, prev, start=START):
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(entry_lines(entries, start, first, prev)) + "\n")
