import argparse
import json
import os
import sys
from pathlib import Path
from typing import List

from . import dream, link, notes, projects, report, runner, sessions
from .config import Config, ConfigError, check_folders, load_config

CONTEXT = 80


def _date(note: notes.Note) -> str:
    return note.when.strftime("%Y-%m-%d %H:%M") if note.when else "（无日期）"


def cmd_link(cfg: Config, args) -> int:
    pending = [n for n in notes.list_notes(cfg.notes_dir) if not n.meta.get("session_id")]
    results = link.plan_links(pending, list(sessions.iter_sessions(cfg.sessions_dir)))
    unique = [r for r in results if len(r.matches) == 1]
    print("能配上：%d 篇" % len(unique))
    for r in unique:
        print("  %s\n    → %s" % (r.note.path.name, r.matches[0].path))
        if args.apply:
            notes.set_meta(r.note.path, {"session_id": r.matches[0].id,
                                         "session_file": str(r.matches[0].path)})
    for title, group in (("有多个候选，需要你选", [r for r in results if len(r.matches) > 1]),
                         ("找不到会话", [r for r in results if not r.matches])):
        print("%s：%d 篇" % (title, len(group)))
        for r in group:
            print("  %s" % r.note.path.name)
            for s in r.matches:
                print("    ? %s" % s.path)
    if unique:
        print("已写入。" if args.apply else "这是预览，没有改动。确认后运行 mem link --apply")
    return 0


def cmd_notes(cfg: Config, args) -> int:
    found = [n for n in notes.list_notes(cfg.notes_dir)
             if projects.same_project(n.meta.get("project", ""), args.cwd)]
    if not found:
        print("这个项目还没有笔记。")
    for n in found:
        print("%s  [%s]  %s\n  %s" % (_date(n), n.meta.get("status", "?"), n.path.stem, n.path))
    return 0


def cmd_search(cfg: Config, args) -> int:
    query, hits = args.query.lower(), 0
    for s in sessions.iter_sessions(cfg.sessions_dir):
        if not projects.same_project(s.cwd, args.cwd):
            continue
        for m in s.messages:
            at = m.text.lower().find(query)
            if at < 0:
                continue
            hits += 1
            snippet = m.text[max(0, at - CONTEXT):at + len(args.query) + CONTEXT]
            print("%s:%d  %s\n  …%s…" % (s.path, m.line, m.role, " ".join(snippet.split())))
    if not hits:
        print("没有找到：%s" % args.query)
    return 0


def _hints(cfg: Config, files: dream.Files) -> None:
    for path in report.interrupted(cfg.state_dir / "reports"):
        print("上次没有跑完，已有的结果在：%s" % path.with_suffix(".md"))
    pending = [n for n in files.notes if not n.meta.get("session_id")]
    found = link.plan_links(pending, files.sessions)
    count = sum(bool(r.matches) for r in found)
    if count:
        print("有 %d 篇旧笔记可以配上会话，先运行 mem link 再核对它们。" % count)


def cmd_dream(cfg: Config, args) -> int:
    files = dream.load(cfg)
    if args.session and not any(s.id.startswith(args.session) for s in files.sessions):
        print("找不到会话：%s" % args.session, file=sys.stderr)
        return 1
    _hints(cfg, files)
    jobs, too_long = dream.split_too_long(dream.plan(cfg, args.session, files))
    for j in too_long:
        print("会话太长，不能自动起草，请在那个会话里运行 handoff：%s" % j.session.path)
    if not jobs:
        print("没有需要处理的内容。")
        return 0
    checks = sum(j.kind == "check" for j in jobs)
    print("核对 %d 篇笔记，起草 %d 篇新笔记，共约 %d 字符会话内容，发给 %s。" % (
        checks, len(jobs) - checks, sum(len(m.text) for j in jobs for m in j.messages), cfg.runner))
    if args.dry_run:
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("没有开始。确认后加 --yes 再运行。", file=sys.stderr)
            return 2
        if input("开始吗？[y/N] ").strip().lower() not in ("y", "yes"):
            return 0
    path = dream.run(cfg, jobs, ask=runner.ask, started=lambda p: print(
        "报告（每处理完一个就更新）：%s" % p.with_suffix(".md"), flush=True))
    print(path.with_suffix(".md").read_text(encoding="utf-8"))
    print("写入更正：mem apply %s --only 编号" % path)
    done = json.loads(path.read_text(encoding="utf-8"))["jobs"]
    return 0 if all(j["status"] == "ok" for j in done) else 1


def cmd_apply(cfg: Config, args) -> int:
    path = Path(args.report).expanduser().with_suffix(".json")
    try:
        only = [int(x) for x in args.only.split(",")] if args.only is not None else None
        count = report.apply(path, only)
    except (OSError, ValueError, KeyError) as e:
        print("无法应用 %s：%s" % (path, e), file=sys.stderr)
        return 1
    print("写入了 %d 条更正。" % count)
    return 0


def cmd_accept(cfg: Config, args) -> int:
    path = Path(args.note).expanduser()
    try:
        draft = notes.load_note(path).meta.get("status") == "draft"
    except (OSError, ValueError):
        draft = False
    if not draft:
        print("这不是草稿笔记：%s" % path, file=sys.stderr)
        return 1
    notes.set_meta(path, {"status": "active"})
    print("已设为正式笔记：%s" % path)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mem", description="Pi 笔记和会话工具")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("link", help="给旧笔记配对会话（默认只预览）")
    p.add_argument("--apply", action="store_true", help="写入唯一匹配的结果")
    p.set_defaults(func=cmd_link)
    p = sub.add_parser("notes", help="列出当前项目的笔记")
    p.add_argument("--cwd", default=os.getcwd())
    p.set_defaults(func=cmd_notes)
    p = sub.add_parser("search", help="搜索当前项目的会话原文")
    p.add_argument("query")
    p.add_argument("--cwd", default=os.getcwd())
    p.set_defaults(func=cmd_search)
    p = sub.add_parser("dream", help="核对笔记，生成报告（不改已有笔记）")
    p.add_argument("--session", help="只处理这个会话（id 或开头几位）")
    p.add_argument("--dry-run", action="store_true", help="只显示要处理多少")
    p.add_argument("--yes", action="store_true", help="不再询问，直接开始")
    p.set_defaults(func=cmd_dream)
    p = sub.add_parser("apply", help="把报告里的更正追加到笔记")
    p.add_argument("report")
    p.add_argument("--only", help="编号，用逗号分开，例如 1,3；不写就是全部")
    p.set_defaults(func=cmd_apply)
    p = sub.add_parser("accept", help="把草稿设为正式笔记")
    p.add_argument("note")
    p.set_defaults(func=cmd_accept)
    return parser


def main(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        cfg = load_config()
        check_folders(cfg)
        return args.func(cfg, args)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 1
