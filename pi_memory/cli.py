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
    return note.when.strftime("%Y-%m-%d %H:%M") if note.when else "(no date)"


def cmd_link(cfg: Config, args) -> int:
    pending = [n for n in notes.list_notes(cfg.notes_dir) if not n.meta.get("session_id")]
    results = link.plan_links(pending, list(sessions.iter_sessions(cfg.sessions_dir)))
    unique = [r for r in results if len(r.matches) == 1]
    print("Matched: %d" % len(unique))
    for r in unique:
        print("  %s\n    → %s" % (r.note.path.name, r.matches[0].path))
        if args.apply:
            notes.set_meta(r.note.path, {"session_id": r.matches[0].id,
                                         "session_file": str(r.matches[0].path)})
    for title, group in (("Several candidates, you need to choose", [r for r in results if len(r.matches) > 1]),
                         ("No session found", [r for r in results if not r.matches])):
        print("%s: %d" % (title, len(group)))
        for r in group:
            print("  %s" % r.note.path.name)
            for s in r.matches:
                print("    ? %s" % s.path)
    if unique:
        print("Written." if args.apply else "Preview only, nothing changed. To write these links, run mem link --apply")
    return 0


def cmd_notes(cfg: Config, args) -> int:
    found = [n for n in notes.list_notes(cfg.notes_dir)
             if projects.same_project(n.meta.get("project", ""), args.cwd)]
    if not found:
        print("No notes for this project yet.")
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
        print("Not found: %s" % args.query)
    return 0


def _hints(cfg: Config, files: dream.Files) -> None:
    for path in report.interrupted(cfg.state_dir / "reports"):
        print("An earlier run did not finish. Its results are in: %s" % path.with_suffix(".md"))
    pending = [n for n in files.notes if not n.meta.get("session_id")]
    found = link.plan_links(pending, files.sessions)
    count = sum(bool(r.matches) for r in found)
    if count:
        print("Older notes that may match a session: %d. Run mem link first so they can be checked." % count)


def cmd_dream(cfg: Config, args) -> int:
    files = dream.load(cfg)
    if args.session and not any(s.id.startswith(args.session) for s in files.sessions):
        print("No such session: %s" % args.session, file=sys.stderr)
        return 1
    _hints(cfg, files)
    jobs, too_long = dream.split_too_long(dream.plan(cfg, args.session, files))
    for j in too_long:
        print("Session too long to draft a note from; run handoff inside it instead: %s" % j.session.path)
    if not jobs:
        print("Nothing to do.")
        return 0
    checks = sum(j.kind == "check" for j in jobs)
    print("Notes to check: %d, notes to draft: %d. About %d characters of session text will be sent through %s." % (
        checks, len(jobs) - checks, sum(len(m.text) for j in jobs for m in j.messages), cfg.runner))
    if args.dry_run:
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("Not started. Run again with --yes to confirm.", file=sys.stderr)
            return 2
        if input("Start? [y/N] ").strip().lower() not in ("y", "yes"):
            return 0
    path = dream.run(cfg, jobs, ask=runner.ask, started=lambda p: print(
        "Report (updated after each item): %s" % p.with_suffix(".md"), flush=True))
    print(path.with_suffix(".md").read_text(encoding="utf-8"))
    print("To write corrections: mem apply %s --only NUMBERS" % path)
    done = json.loads(path.read_text(encoding="utf-8"))["jobs"]
    return 0 if all(j["status"] == "ok" for j in done) else 1


def cmd_apply(cfg: Config, args) -> int:
    path = Path(args.report).expanduser().with_suffix(".json")
    try:
        only = [int(x) for x in args.only.split(",")] if args.only is not None else None
        count = report.apply(path, only)
    except (OSError, ValueError, KeyError) as e:
        print("Cannot apply %s: %s" % (path, e), file=sys.stderr)
        return 1
    print("Corrections written: %d" % count)
    return 0


def cmd_accept(cfg: Config, args) -> int:
    path = Path(args.note).expanduser()
    try:
        draft = notes.load_note(path).meta.get("status") == "draft"
    except (OSError, ValueError):
        draft = False
    if not draft:
        print("Not a draft note: %s" % path, file=sys.stderr)
        return 1
    notes.set_meta(path, {"status": "active"})
    print("Draft accepted: %s" % path)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mem", description="Tools for Pi notes and sessions")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("link", help="match older notes to sessions (preview by default)")
    p.add_argument("--apply", action="store_true", help="write the links that have exactly one match")
    p.set_defaults(func=cmd_link)
    p = sub.add_parser("notes", help="list notes for the current project")
    p.add_argument("--cwd", default=os.getcwd())
    p.set_defaults(func=cmd_notes)
    p = sub.add_parser("search", help="search the current project's session text")
    p.add_argument("query")
    p.add_argument("--cwd", default=os.getcwd())
    p.set_defaults(func=cmd_search)
    p = sub.add_parser("dream", help="check notes and write a report (existing notes are not changed)")
    p.add_argument("--session", help="only this session (id or its first characters)")
    p.add_argument("--dry-run", action="store_true", help="only show how much there is to do")
    p.add_argument("--yes", action="store_true", help="start without asking")
    p.set_defaults(func=cmd_dream)
    p = sub.add_parser("apply", help="append corrections from a report to the notes")
    p.add_argument("report")
    p.add_argument("--only", help="numbers separated by commas, e.g. 1,3; default is all, except reworded audit items")
    p.set_defaults(func=cmd_apply)
    p = sub.add_parser("accept", help="turn a draft into a regular note")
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
