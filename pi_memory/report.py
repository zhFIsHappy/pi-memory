"""Dream reports, and the one function that writes corrections into notes."""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .notes import atomic_write, read_raw

_SECTION = re.compile(r"^## Corrections[ \t]*\r?$.*?(?=^## |\Z)", re.S | re.M)


def _line(text) -> str:
    return " ".join(str(text or "").split())


def _mark(finding: dict) -> str:
    return "" if finding.get("verified", True) else "（引文未核实）"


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
                     "jobs": [], "findings": []}

    def add_job(self, kind, session, note) -> dict:
        entry = {"kind": kind, "session": session.id, "session_file": str(session.path),
                 "note": str(note.path) if note else None, "status": "running"}
        self.data["jobs"].append(entry)
        return entry

    def add_findings(self, note_path: Path, findings, source: str) -> None:
        for f in findings:
            self.data["findings"].append({
                "id": len(self.data["findings"]) + 1, "note": str(note_path), "source": source,
                "note_text": f.note_text, "correction": f.correction,
                "evidence": f.evidence, "loc": f.loc, "verified": f.verified})

    def save(self) -> None:
        atomic_write(self.path, json.dumps(self.data, ensure_ascii=False, indent=1))
        atomic_write(self.path.with_suffix(".md"), render(self.data))


def render(data: dict) -> str:
    jobs, findings = data["jobs"], data["findings"]
    out = ["# Dream 报告 %s" % data["created"], ""]

    def section(title: str, lines: List[str]) -> None:
        if lines:
            out.extend(["## " + title, ""] + lines + [""])

    def finding(f: dict) -> str:
        return "%d. **%s**\n   - 原句：%s\n   - 更正：%s\n   - 依据：“%s” %s%s" % (
            f["id"], Path(f["note"]).stem, _line(f["note_text"]), _line(f["correction"]),
            _line(f["evidence"]), _line(f["loc"]), _mark(f))

    if not data.get("finished", True):
        section("没有跑完", ["这份报告只有中断之前的结果。再运行 mem dream 会接着处理剩下的。"])
    stopped = [j for j in jobs if j["status"] == "not_run"]
    if stopped:
        section("提前停止", ["模型连续失败，剩下 %d 个没有处理，下次会接着跑。" % len(stopped)])
    section("发现的错误", [finding(f) for f in findings if f["source"] == "check"]
            or ["没有发现。"])
    section("抽查发现、日常流程漏掉", [finding(f) for f in findings if f["source"] == "audit"])
    section("抽查也指出了同一句，但更正的说法不同（不指定编号时不会写入）",
            [finding(f) for f in findings if f["source"] == "audit_same"])
    section("未采纳的候选（Haiku 报了，Sonnet 没采纳）", [
        "- **%s**：%s（“%s” %s）" % (Path(j["note"]).stem, _line(c.get("claim")),
                                   _line(c.get("quote")), _line(c.get("loc")))
        for j in jobs for c in j.get("unadopted", [])])
    section("新起草的笔记（确认后运行 mem accept）", ["- %s" % j["draft"] for j in jobs if j.get("draft")])
    section("失败", ["- %s：%s" % (Path(j["note"] or j["session_file"]).stem, _line(j["error"]))
                   for j in jobs if j["status"] == "failed"])
    section("抽查失败", ["- %s：%s" % (Path(j["note"]).stem, _line(j["audit"]))
                     for j in jobs if j.get("audit", "ok") != "ok"])
    dropped = sum(len(j.get("bad_quotes", [])) for j in jobs)
    if dropped:
        section("丢弃", ["%d 条候选的引文在原文里找不到，已丢弃，详见 JSON。" % dropped])
    return "\n".join(out).rstrip() + "\n"


def apply(report_path: Path, only: Optional[List[int]] = None) -> int:
    """Append chosen corrections to their notes. Existing text is never changed."""
    data = json.loads(Path(report_path).read_text(encoding="utf-8"))
    today, written = datetime.now().strftime("%Y-%m-%d"), 0
    for f in data["findings"]:
        path = Path(f["note"])
        wanted = f["source"] != "audit_same" if only is None else f["id"] in only
        if not wanted or not path.exists():
            continue
        raw = read_raw(path)
        newline = "\r\n" if "\r\n" in raw else "\n"
        bullet = "- **原句**：%s → **更正**：%s（依据：“%s” %s%s，" % (
            tuple(_line(f[k]) for k in ("note_text", "correction", "evidence", "loc")) + (_mark(f),))
        if bullet in raw:
            continue
        bullet += today + "）" + newline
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
    return written
