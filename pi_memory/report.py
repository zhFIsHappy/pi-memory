"""Dream reports, and the one function that writes corrections into notes."""
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from .evidence import overlap
from .notes import atomic_write, read_raw, set_status
from .warn import skipped as skipped_file

_SECTION = re.compile(r"^## Corrections[ \t]*\r?$.*?(?=^## |\Z)", re.S | re.M)


def _line(text) -> str:
    return " ".join(str(text or "").split())


def _mark(finding: dict) -> str:
    return "" if finding.get("verified", True) else " (quote not verified)"


def interrupted(directory: Path) -> List[Path]:
    """Reports with results from runs that were killed, until a later run finishes."""
    found = []
    for path in sorted(directory.glob("*.json"), key=lambda p: p.stem):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("finished", True):
            found = []
        elif data["jobs"]:
            found.append(path)
    return found


def _decided(directory: Path) -> List[dict]:
    """Findings the user adopted or skipped in earlier reports."""
    found = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ids = set(data.get("adopted", []) + data.get("skipped", []))
        found += [dict(f, report=path.stem) for f in data.get("findings", []) if f["id"] in ids]
    return found


def _repeats(new: dict, old: dict) -> bool:
    """The same claim about the same note on the same evidence. With new evidence it counts as new."""
    if new["note"] != old["note"] or new["status"] != old.get("status", ""):
        return False
    if not new["status"] and not overlap(new["note_text"], old["note_text"]):
        return False
    # A session line never changes, so the same line is the same evidence however it is quoted.
    same_line = new["loc"] == old["loc"] and re.fullmatch(r"L\d+", new["loc"])
    return bool(same_line) or overlap(new["evidence"], old["evidence"])


class Report:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        now, n = datetime.now().astimezone(), 1
        while True:
            name = now.strftime("%Y%m%d-%H%M%S") + ("-%d" % n if n > 1 else "")
            self.path = directory / (name + ".json")
            if not self.path.exists():
                break
            n += 1
        self.data = {"created": now.isoformat(timespec="seconds"), "finished": False,
                     "jobs": [], "findings": [], "repeated": []}
        self.decided = _decided(directory)

    def add_job(self, kind, session, note) -> dict:
        entry = {"kind": kind, "session": session.id if session else None,
                 "session_file": str(session.path) if session else None,
                 "note": str(note.path) if note else None, "status": "running"}
        self.data["jobs"].append(entry)
        return entry

    def add_findings(self, note_path: Path, findings, source: str) -> None:
        for f in findings:
            new = {"note": str(note_path), "source": source, "note_text": f.note_text,
                   "correction": f.correction, "evidence": f.evidence, "loc": f.loc,
                   "verified": f.verified, "status": f.status, "by": f.by}
            before = next((old for old in self.decided if _repeats(new, old)), None)
            if before:
                self.data["repeated"].append(dict(new, report=before["report"], decided=before["id"]))
            else:
                self.data["findings"].append(dict(new, id=len(self.data["findings"]) + 1))

    def save(self) -> None:
        atomic_write(self.path, json.dumps(self.data, ensure_ascii=False, indent=1))
        atomic_write(self.path.with_suffix(".md"), render(self.data))


def render(data: dict) -> str:
    jobs, findings = data["jobs"], data["findings"]
    out = ["# Dream report %s" % data["created"], ""]

    def section(title: str, lines: List[str]) -> None:
        if lines:
            out.extend(["## " + title, ""] + lines + [""])

    def finding(f: dict) -> str:
        if f.get("status"):
            return "%d. **%s** → %s\n   - Why: %s\n   - Evidence: “%s” %s%s" % (
                f["id"], Path(f["note"]).stem, f["status"], _line(f["correction"]),
                _line(f["evidence"]), _line(f["loc"]), _mark(f))
        return "%d. **%s**\n   - Original: %s\n   - Correction: %s\n   - Evidence: “%s” %s%s" % (
            f["id"], Path(f["note"]).stem, _line(f["note_text"]), _line(f["correction"]),
            _line(f["evidence"]), _line(f["loc"]), _mark(f))

    if not data.get("finished", True):
        section("Not finished", ["This report only has results from before the run was interrupted. Run mem dream again to do the rest."])
    stopped = [j for j in jobs if j["status"] == "not_run"]
    if stopped:
        section("Stopped early", ["The model failed several times in a row. Items not processed: %d. The next run will pick them up." % len(stopped)])
    section("Errors found", [finding(f) for f in findings if f["source"] == "check"]
            or ["None."])
    section("Found by the audit, missed by the normal check", [finding(f) for f in findings if f["source"] == "audit"])
    section("Same statement, corrected differently by the audit (only written if you pick the number)",
            [finding(f) for f in findings if f["source"] == "audit_same"])
    section("Outdated by a newer note", [finding(f) for f in findings if f["source"] == "newer"])
    section("Notes to close (only written if you pick the number)",
            [finding(f) for f in findings if f["source"] == "status"])
    section("Candidates not adopted (reported by the reader, not used by the judge)", [
        "- **%s**: %s (“%s” %s)" % (Path(j["note"]).stem, _line(c.get("claim")),
                                   _line(c.get("quote")), _line(c.get("loc")))
        for j in jobs for c in j.get("unadopted", [])])
    repeated = data.get("repeated", [])
    if repeated:
        section("Not listed again", ["Findings you decided on before: %d, in %s. They come back only with new evidence." % (
            len(repeated), ", ".join(sorted({r["report"] for r in repeated})))])
    section("New drafts (run mem accept once you have checked them)", ["- %s" % j["draft"] for j in jobs if j.get("draft")])
    section("Failed", ["- %s: %s" % (Path(j["note"] or j["session_file"]).stem, _line(j["error"]))
                   for j in jobs if j["status"] == "failed"])
    section("Audit failed", ["- %s: %s" % (Path(j["note"]).stem, _line(j["audit"]))
                     for j in jobs if j.get("audit", "ok") != "ok"])
    dropped = sum(len(j.get("bad_quotes", [])) for j in jobs)
    if dropped:
        section("Dropped", ["Candidates dropped because their quote is not in the session: %d. See the JSON file." % dropped])
    return "\n".join(out).rstrip() + "\n"


def apply(report_path: Path, only: Optional[List[int]] = None) -> int:
    """Append chosen corrections to their notes, or set their status. Body text is never changed."""
    data = json.loads(Path(report_path).read_text(encoding="utf-8"))
    today, written, adopted = datetime.now().strftime("%Y-%m-%d"), 0, set()
    unknown = set(only or []) - {f["id"] for f in data["findings"]}
    if unknown:
        raise ValueError("no such number: %s" % ", ".join(map(str, sorted(unknown))))
    for f in data["findings"]:
        path = Path(f["note"])
        wanted = f["source"] not in ("audit_same", "status") if only is None else f["id"] in only
        if not wanted:
            continue
        if not path.exists():
            print("Number %d not written, the note is not there any more: %s" % (f["id"], path), file=sys.stderr)
            continue
        adopted.add(f["id"])
        if f.get("status"):
            written += set_status(path, f["status"], Path(f["by"]) if f["status"] == "superseded" else None)
            continue
        raw = read_raw(path)
        newline = "\r\n" if "\r\n" in raw else "\n"
        bullet = "- **Original**: %s → **Correction**: %s (evidence: “%s” %s%s, " % (
            tuple(_line(f[k]) for k in ("note_text", "correction", "evidence", "loc")) + (_mark(f),))
        if bullet in raw:
            continue
        bullet += today + ")" + newline
        section = _SECTION.search(raw)
        if section:
            at = section.start() + len(section.group().rstrip())
            rest = raw[at:]
            text = raw[:at] + newline + bullet + (rest[len(newline):] if rest.startswith(newline) else rest)
        else:
            gap = newline if raw.endswith("\n") else newline * 2
            text = raw + gap + "## Corrections" + newline * 2 + bullet
        atomic_write(path, text)
        written += 1
    _decide(Path(report_path), data, adopted, only)
    return written


def _decide(path: Path, data: dict, adopted: set, only: Optional[List[int]]) -> None:
    """Remember what the user took. Picking numbers is also a decision against the others."""
    adopted = adopted | set(data.get("adopted", []))
    skipped = set(data.get("skipped", []))
    if only is not None:
        skipped |= {f["id"] for f in data["findings"]} - set(only)
    data["adopted"], data["skipped"] = sorted(adopted), sorted(skipped - adopted)
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=1))


KINDS = (("check", "Errors found"), ("audit", "Found only by the audit"),
         ("audit_same", "Corrected differently by the audit"),
         ("newer", "Outdated by a newer note"), ("status", "Notes to close"))


def stats(directory: Path) -> List[Tuple[str, int, int, int]]:
    """(kind, reported, adopted, skipped) over all reports, for the kinds that occur."""
    count = {source: [0, 0, 0] for source, _ in KINDS}
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            skipped_file(path, e)
            continue
        for f in data["findings"]:
            row = count[f["source"]]
            row[0] += 1
            row[1] += f["id"] in data.get("adopted", [])
            row[2] += f["id"] in data.get("skipped", [])
    return [(title, *count[source]) for source, title in KINDS if count[source][0]]
