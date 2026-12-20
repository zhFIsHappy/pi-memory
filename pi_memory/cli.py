import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from . import dream, link, notes, projects, report, runner, sessions, wiki
from .expire import CLOSED
from .config import Config, ConfigError, ModelSpec, check_folders, config_path, load_config

CONTEXT = 80


def _date(note: notes.Note) -> str:
    return note.when.strftime("%Y-%m-%d %H:%M" if note.exact else "%Y-%m-%d") if note.when else "(no date)"


def _age(note: notes.Note) -> int:
    """Days since the note was written."""
    return (datetime.now().astimezone() - note.when).days if note.when else 0


def _confirm(args) -> Optional[int]:
    """None to go ahead, otherwise the exit code."""
    if args.dry_run:
        return 0
    if args.yes:
        return None
    if not sys.stdin.isatty():
        print("Not started. Run again with --yes to confirm.", file=sys.stderr)
        return 2
    return None if input("Start? [y/N] ").strip().lower() in ("y", "yes") else 0


def cmd_link(cfg: Config, args) -> int:
    pending = [n for n in notes.list_notes(cfg.notes_dir) if not n.meta.get("session_id")]
    results = link.plan_links(pending, list(sessions.iter_sessions(cfg.sessions_dir)))
    unique = [r for r in results if len(r.matches) == 1 and r.note.exact]
    print("Matched: %d" % len(unique))
    for r in unique:
        print("  %s\n    → %s" % (r.note.path.name, r.matches[0].path))
        if args.apply:
            notes.set_meta(r.note.path, {"session_id": r.matches[0].id,
                                         "session_file": str(r.matches[0].path)})
    for title, group in (("Not certain, you need to choose", [r for r in results if r.matches and r not in unique]),
                         ("No session found", [r for r in results if not r.matches])):
        print("%s: %d" % (title, len(group)))
        for r in group:
            print("  %s" % r.note.path.name)
            for s in r.matches:
                print("    ? %s" % s.path)
    if unique:
        print("Written." if args.apply else "Preview only, nothing changed. To write these links, run mem link --apply")
    return 0


def _continued(found: List[notes.Note]) -> set:
    """Names of the notes that another note, unless it is a draft, says it continues."""
    return {n.meta["continues"].strip("[]") for n in found
            if n.meta.get("continues") and n.meta.get("status") != "draft"}


def cmd_notes(cfg: Config, args) -> int:
    found = notes.list_notes(cfg.notes_dir)
    if args.session:  # for scripts: paths only, newest first
        for n in found:
            if n.meta.get("session_id") == args.session:
                print(n.path)
        return 0
    continued = _continued(found)
    if not args.all_projects:
        found = [n for n in found if projects.same_project(n.meta.get("project", ""), args.cwd)]
    if not found:
        print("No notes for this project yet.")
    closed = [n for n in found if n.meta.get("status") in CLOSED]
    old_links = [n for n in found if n not in closed and n.path.stem in continued]
    for n in found if args.all else [n for n in found if n not in closed + old_links]:
        age = _age(n)
        old = ", %d days old, check that it is still true" % age \
            if age > cfg.old_after_days and n not in closed else ""
        print("%s  [%s%s]  %s\n  %s" % (_date(n), n.meta.get("status", "?"), old, n.path.stem, n.path))
    if closed and not args.all:
        print("Hidden because they are done or superseded: %d. Show them with mem notes --all" % len(closed))
    if old_links and not args.all:
        print("Hidden because a newer note continues them: %d. Show them with mem notes --all" % len(old_links))
    pages = wiki.pages_about(cfg, [str(n.path) for n in found])
    if pages:
        print("Wiki pages drawing on these notes; read the ones about your task before you start:")
        for path, summary in pages:
            print("  %s%s" % (path, "\n    " + summary if summary else ""))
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


def _orphans(cfg: Config, files: dream.Files) -> None:
    known = {s.id for s in files.sessions}
    lost = [n for n in files.notes if n.meta.get("session_id") and n.meta["session_id"] not in known
            and n.meta.get("status") not in CLOSED + ("draft",)]
    if lost:
        print("%d notes cannot be checked, because their session is not in %s:" % (len(lost), cfg.sessions_dir))
        for n in lost:
            print("  %s" % n.path.stem)


def cmd_dream(cfg: Config, args) -> int:
    files = dream.load(cfg)
    if args.session and not any(s.id.startswith(args.session) for s in files.sessions):
        print("No such session: %s" % args.session, file=sys.stderr)
        return 1
    _hints(cfg, files)
    _orphans(cfg, files)
    jobs, too_long = dream.split_too_long(dream.plan(cfg, args.session, files))
    if not args.session:
        jobs, in_use = dream.split_in_use(jobs)
        if in_use:  # no ": NUMBER" in these hints: scripts take that for work to do
            print("%d sessions were used in the last 12 hours and are not drafted yet." % len(in_use))
    if not all(n.readable for n in files.damaged):
        print("No notes are drafted while a note cannot be read, because it may belong to the same session.")
    for j in too_long:
        print("Session too long to draft a note from; run handoff inside it instead: %s" % j.session.path)
    if not jobs:
        print("Nothing to do.")
        return 0
    count = {k: sum(j.kind == k for j in jobs) for k in ("check", "draft", "expire")}
    print("Notes to check: %d, notes to draft: %d, notes to compare with older ones: %d. "
          "About %d characters of session and note text will be sent through %s." % (
              count["check"], count["draft"], count["expire"], sum(j.size for j in jobs), cfg.runner))
    stop = _confirm(args)
    if stop is not None:
        return stop
    path = dream.run(cfg, jobs, ask=runner.ask, started=lambda p: print(
        "Report (updated after each item): %s" % p.with_suffix(".md"), flush=True))
    print(path.with_suffix(".md").read_text(encoding="utf-8"))
    print("To write corrections: mem apply %s --only NUMBERS" % path)
    done = json.loads(path.read_text(encoding="utf-8"))["jobs"]
    return 0 if all(j["status"] == "ok" for j in done) else 1


def cmd_apply(cfg: Config, args) -> int:
    path = Path(args.report).expanduser().with_suffix(".json")
    try:
        only = [] if args.none else [int(x) for x in args.only.split(",")] if args.only is not None else None
        count = report.apply(path, only)
    except (OSError, ValueError, KeyError) as e:
        print("Cannot apply %s: %s" % (path, e), file=sys.stderr)
        return 1
    print("Changes written: %d" % count)
    return 0


def cmd_stats(cfg: Config, args) -> int:
    rows = report.stats(cfg.state_dir / "reports")
    if not rows:
        print("No findings yet.")
        return 0
    for title, *n in rows + [("Total", *(sum(column) for column in list(zip(*rows))[1:]))]:
        print("%-36s %d reported, %d adopted, %d skipped, %d undecided" % (title + ":", *n, n[0] - n[1] - n[2]))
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


def cmd_status(cfg: Config, args) -> int:
    path, by = Path(args.note).expanduser(), Path(args.by).expanduser() if args.by else None
    for p in (path, by):
        if p is not None and not p.is_file():
            print("No such note: %s" % p, file=sys.stderr)
            return 1
    try:
        notes.set_status(path, args.status, by)
    except ValueError as e:
        print("Cannot change %s: %s" % (path, e), file=sys.stderr)
        return 1
    print("%s: %s" % (args.status, path))
    return 0


def cmd_config(cfg: Config, args) -> int:
    def show(value) -> str:
        if isinstance(value, ModelSpec):
            return "%s (%s)" % (value.model, value.thinking)
        return " ".join(value) if isinstance(value, list) else str(value)
    values = {k: show(v) for k, v in vars(cfg).items() if v is not None}
    if args.key:
        if args.key not in values:
            print("Not set in %s: %s" % (config_path(), args.key), file=sys.stderr)
            return 1
        print(values[args.key])
        return 0
    print("config: %s" % config_path())
    for key, value in values.items():
        missing = key in ("notes_dir", "sessions_dir") and not Path(value).is_dir()
        print("%s: %s%s" % (key, value, "  (does not exist)" if missing else ""))
    return 0


def cmd_wiki(cfg: Config, args) -> int:
    if cfg.wiki_dir is None:
        raise ConfigError("The notes are not in an Obsidian vault. Set wiki_dir in %s" % config_path())
    files = dream.load(cfg)
    book = wiki.Wiki(cfg)
    wiki.prune(book, files)
    todo, waiting = wiki.plan(cfg, book, files)
    if waiting:
        print("Linked notes not checked yet, left out until you run mem dream: %d" % len(waiting))
    failed = []
    if todo:
        print("Notes to read for the wiki: %d. About %d characters will be sent through %s." % (
            len(todo), sum(len(n.body) for n in todo), cfg.runner))
    if todo or args.dry_run:
        stop = _confirm(args)
        if stop is not None:
            return stop
        failed = wiki.run(cfg, book, todo, files, runner.ask, lambda line: print(line, flush=True))
    left = wiki.sync(cfg, book, files)
    for path in left:
        print("Left alone, because you wrote or edited it: %s" % path)
    for line in failed:
        print("Failed: %s" % line)
    print("Wiki: %d subject pages in %s" % (len(book.shared()), cfg.wiki_dir))
    return 1 if failed else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mem", description="Tools for Pi notes and sessions")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("link", help="match older notes to sessions (preview by default)")
    p.add_argument("--apply", action="store_true", help="write the links that have exactly one match")
    p.set_defaults(func=cmd_link)
    p = sub.add_parser("notes", help="list notes for the current project")
    p.add_argument("--cwd", default=os.getcwd())
    p.add_argument("--all", action="store_true", help="include done, superseded and continued notes")
    p.add_argument("--all-projects", action="store_true", help="not only the current project")
    p.add_argument("--session", metavar="ID", help="print only the paths of the notes of this session")
    p.set_defaults(func=cmd_notes)
    p = sub.add_parser("search", help="search the current project's session text")
    p.add_argument("query")
    p.add_argument("--cwd", default=os.getcwd())
    p.set_defaults(func=cmd_search)
    p = sub.add_parser("dream", help="check notes, find outdated ones, and write a report (existing notes are not changed)")
    p.add_argument("--session", help="only this session (id or its first characters)")
    p.add_argument("--dry-run", action="store_true", help="only show how much there is to do")
    p.add_argument("--yes", action="store_true", help="start without asking")
    p.set_defaults(func=cmd_dream)
    p = sub.add_parser("apply", help="write corrections and status changes from a report to the notes")
    p.add_argument("report")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--none", action="store_true", help="change nothing, and record that you skipped everything")
    group.add_argument("--only", help="numbers separated by commas, e.g. 1,3; default is all, except reworded audit items and status changes")
    p.set_defaults(func=cmd_apply)
    p = sub.add_parser("stats", help="show how many reported findings you adopted or skipped")
    p.set_defaults(func=cmd_stats)
    p = sub.add_parser("accept", help="turn a draft into a regular note")
    p.add_argument("note")
    p.set_defaults(func=cmd_accept)
    p = sub.add_parser("status", help="set a note's status yourself")
    p.add_argument("note")
    p.add_argument("status", choices=["active", "blocked", "done", "superseded"])
    p.add_argument("--by", help="the newer note that replaces it")
    p.set_defaults(func=cmd_status)
    p = sub.add_parser("config", help="show the settings in use, or one of them")
    p.add_argument("key", nargs="?", help="for example notes_dir")
    p.set_defaults(func=cmd_config)
    p = sub.add_parser("wiki", help="build linked subject pages in the vault from the notes")
    p.add_argument("--dry-run", action="store_true", help="only show how much there is to do")
    p.add_argument("--yes", action="store_true", help="start without asking")
    p.set_defaults(func=cmd_wiki)
    return parser


def main(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        cfg = load_config()
        if args.func is not cmd_config:
            check_folders(cfg)
        return args.func(cfg, args)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 1
