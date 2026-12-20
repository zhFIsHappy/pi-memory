"""Installer. Asks this machine where things are; what it cannot find out, it asks the user for."""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from .config import config_path, vault_wiki

ROOT = Path(__file__).resolve().parent.parent
MARK = "<!-- pi-memory -->"
GUIDE = MARK + """
When continuing earlier work, run `mem notes` first to see this project's notes; use `mem search` when you need the original details.
<!-- /pi-memory -->
"""
# The order in which Pi looks for user instructions in its agent folder.
INSTRUCTIONS = ("AGENTS.override.md", "AGENTS.md", "AGENTS.MD", "CLAUDE.md", "CLAUDE.MD")


def _path(text: str) -> Path:
    return Path(os.path.abspath(os.path.expanduser(text)))


def _vaults() -> List[str]:
    """Vaults Obsidian knows about, only to show as a hint."""
    found = []
    for base in ("~/Library/Application Support", os.environ.get("XDG_CONFIG_HOME") or "~/.config"):
        try:
            data = json.loads((_path(base) / "obsidian/obsidian.json").read_text(encoding="utf-8"))
            found += [v["path"] for v in data["vaults"].values()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return found


class Setup:
    def __init__(self, args):
        self.args, self.missing = args, []  # type: ignore
        self.agent = self._folder(args.agent_dir or os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent",
                                  "--agent-dir", "Pi's agent folder")
        self.config = config_path()
        self.new_config = not self.config.exists()
        self.data = self._config() if self.new_config else {}
        self.bin = self._bin()
        self.skills = _path(args.skills) if args.skills else self.agent and self.agent / "skills"

    def _folder(self, text: str, option: str, what: str) -> Optional[Path]:
        path = _path(text)
        if path.is_dir():
            return path
        self.missing.append("%s DIR   %s; not found at %s" % (option, what, path))
        return None

    def _sessions(self) -> Optional[Path]:
        text = self.args.sessions or os.environ.get("PI_CODING_AGENT_SESSION_DIR")
        if not text and self.agent:
            try:
                text = json.loads((self.agent / "settings.json").read_text(encoding="utf-8")).get("sessionDir")
            except (OSError, ValueError, AttributeError):
                text = None
            if text and not os.path.isabs(os.path.expanduser(text)):
                self.missing.append("--sessions DIR   Pi's sessionDir setting is relative (%s)" % text)
                return None
            text = text or str(self.agent / "sessions")
        return self._folder(text, "--sessions", "where Pi saves sessions") if text else None

    def _command(self, name: str) -> Optional[List[str]]:
        given = getattr(self.args, name + "_command")
        if given:
            return shlex.split(given)
        if shutil.which(name):
            return [name]
        own = self.agent / "bin" / name if self.agent else None
        if own and os.access(str(own), os.X_OK):
            return [str(own)]
        if name == self.args.runner:
            self.missing.append("--%s-command CMD   how to start %s; it is not in PATH" % (name, name))
        return None

    def _config(self) -> dict:
        args = self.args
        data = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        if args.notes:
            notes = self._folder(args.notes, "--notes", "your handoff notes")
        else:
            notes, vaults = None, _vaults()
            self.missing.append("--notes DIR   the folder with your handoff notes" + (
                "; Obsidian vaults on this machine: " + ", ".join(vaults) if vaults else ""))
        data["notes_dir"], data["sessions_dir"] = str(notes), str(self._sessions())
        wiki = _path(args.wiki) if args.wiki else notes and vault_wiki(notes)
        if wiki:
            data["wiki_dir"] = str(wiki)
        data["state_dir"] = str(_path(args.state) if args.state else _path(
            os.environ.get("XDG_STATE_HOME") or "~/.local/state") / "pi-memory")
        if not args.runner:
            self.missing.append("--runner claude|pi   which login the checks should use")
        data["runner"] = args.runner
        for role in ("reader", "judge"):
            if getattr(args, role):
                data[role]["model"] = getattr(args, role)
            elif args.runner == "pi":
                self.missing.append("--%s MODEL   model name as Pi knows it, e.g. provider/name" % role)
        for name in ("claude", "pi"):
            data[name + "_command"] = self._command(name) or [name]
        return data

    def _bin(self) -> Optional[Path]:
        if self.args.bin:
            return self._folder(self.args.bin, "--bin", "a folder in PATH for the mem command")
        mem = shutil.which("mem")
        if mem and os.path.realpath(mem) == str(ROOT / "bin/mem"):
            return Path(mem).parent
        home = str(_path("~")) + os.sep
        usual = [_path("~/.local/bin"), _path("~/bin")]
        here = [p for p in dict.fromkeys(_path(d) for d in os.get_exec_path() if d)
                if str(p).startswith(home) and p.is_dir() and os.access(str(p), os.W_OK)]
        pick = [p for p in usual if p in here] or here
        if pick and (len(pick) == 1 or pick[0] in usual):
            return pick[0]
        self.missing.append("--bin DIR   a folder in PATH for the mem command" + (
            "; candidates: " + ", ".join(map(str, pick)) if pick else ""))
        return None


def _link(source: Path, target: Path, dry: bool) -> bool:
    if os.path.realpath(str(target)) == str(source):
        return True
    if os.path.lexists(str(target)):
        print("Already exists, not replaced: %s" % target, file=sys.stderr)
        return False
    print("%s %s -> %s" % ("Would link" if dry else "Linked", target, source))
    if not dry:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)
    return True


def _guide(agent: Path, dry: bool) -> None:
    path = next((agent / n for n in INSTRUCTIONS if (agent / n).exists()), agent / "AGENTS.md")
    old = path.read_bytes() if path.exists() else b""
    if MARK.encode() in old:
        return
    print("%s a short guide to %s" % ("Would add" if dry else "Added", path))
    if not dry:
        with open(path, "ab") as f:
            f.write((b"\n\n" if old else b"") + GUIDE.encode("utf-8"))


def _starts(command: List[str]) -> bool:
    try:
        return subprocess.run(command + ["--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="install.sh", description=__doc__)
    p.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    p.add_argument("--notes", help="folder with your handoff notes")
    p.add_argument("--runner", choices=["claude", "pi"], help="which login the checks use")
    p.add_argument("--reader", help="model that reads sessions (required with --runner pi)")
    p.add_argument("--judge", help="model that decides (required with --runner pi)")
    p.add_argument("--wiki", help="wiki folder (default: Wiki in the vault that holds the notes)")
    p.add_argument("--sessions", help="Pi's session folder (default: what Pi's settings say)")
    p.add_argument("--agent-dir", help="Pi's agent folder (default: PI_CODING_AGENT_DIR, then Pi's own default)")
    p.add_argument("--skills", help="skills folder (default: skills in the agent folder)")
    p.add_argument("--bin", help="folder in PATH for the mem command")
    p.add_argument("--state", help="folder for progress and reports")
    p.add_argument("--claude-command", help="how to start Claude Code, if it is not in PATH")
    p.add_argument("--pi-command", help="how to start Pi, if it is not in PATH")
    args = p.parse_args(argv)
    setup, dry = Setup(args), args.dry_run
    if setup.missing:
        print("Nothing was changed. Please say where these are:\n  " + "\n  ".join(setup.missing), file=sys.stderr)
        return 1

    if setup.new_config:
        text = json.dumps(setup.data, ensure_ascii=False, indent=2) + "\n"
        print("%s %s:\n%s" % ("Would write" if dry else "Wrote", setup.config, text), end="")
        if not dry:
            setup.config.parent.mkdir(parents=True, exist_ok=True)
            setup.config.write_text(text, encoding="utf-8")
        if "wiki_dir" not in setup.data:
            print("Note: the notes are not in an Obsidian vault. For mem wiki, add --wiki DIR or set wiki_dir.")
        command = setup.data[args.runner + "_command"]
        if not _starts(command):
            print("Warning: this does not start, fix it in the config: %s" % " ".join(command), file=sys.stderr)
    else:
        print("Kept the existing config: %s" % setup.config)
    ok = _link(ROOT / "bin/mem", setup.bin / "mem", dry)
    for name in ("handoff", "pickup", "dream"):
        source, target, shared = ROOT / "skills" / name, setup.skills / name, _path("~/.agents/skills") / name
        if not args.skills and os.path.realpath(str(shared)) == str(source):
            continue  # an earlier version linked it there, and Pi reads that folder too
        other = next((p for p in (setup.agent / "skills" / name, shared) if p != target and p.exists()
                      and os.path.realpath(str(p)) != str(source)), None)
        if other:  # Pi reads both folders and would use only one of the two
            print("Already exists, not replaced: %s\n  Merge it with %s" % (other, source), file=sys.stderr)
            ok = False
            continue
        ok = _link(source, target, dry) and ok
    ok = _link(ROOT / "extensions/handoff.ts", setup.agent / "extensions/pi-memory-handoff.ts", dry) and ok
    _guide(setup.agent, dry)
    if str(setup.bin) not in [str(_path(d)) for d in os.get_exec_path() if d]:
        print("Note: %s is not in PATH, so the mem command will not be found." % setup.bin)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
