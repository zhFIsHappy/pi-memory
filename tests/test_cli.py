import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from pi_memory import cli, notes
from tests.helpers import START, msg, write_session

ROOT = Path(__file__).resolve().parent.parent


class CliCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        for d in ("notes", "sessions", "proj/sub", "other"):
            (self.home / d).mkdir(parents=True)
        self.notes, self.sessions = self.home / "notes", self.home / "sessions"
        self.proj = self.home / "proj"
        data = json.loads((ROOT / "config.example.json").read_text())
        data.update(notes_dir=str(self.notes), sessions_dir=str(self.sessions),
                    state_dir=str(self.home / "state"))
        self.config = self.home / "config.json"
        self.config.write_text(json.dumps(data))
        patch = mock.patch.dict(os.environ, {"TZ": "UTC", "HOME": str(self.home),
                                             "MEM_CONFIG": str(self.config)})
        patch.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(patch.stop)

    def mem(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def note(self, name, project=None, extra="", body="x"):
        path = self.notes / name
        path.write_text("---\nproject: %s\nstatus: active\n%s---\n%s\n" % (project or self.proj, extra, body))
        return path

    def snapshot(self, directory):
        return {p: p.read_bytes() for p in Path(directory).rglob("*") if p.is_file()}


class LinkCommandTests(CliCase):
    def setUp(self):
        super().setUp()
        self.session = write_session(self.sessions, self.proj, [msg("user", "A")], "uniq")
        self.unique = self.note("2026-12-01 2000 unique.md")
        other = self.home / "other"
        for sid in ("x1", "x2"):
            write_session(self.sessions, other, [msg("user", "A")], sid)
        self.ambiguous = self.note("2026-12-01 2000 amb.md", other)
        self.lonely = self.note("2026-11-01 2000 lonely.md")

    def test_link_preview_writes_nothing(self):
        before = self.snapshot(self.home)
        code, out = self.mem("link")
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(self.home), before)
        for name in ("unique", "amb", "lonely", "x1", "x2", "--apply"):
            self.assertIn(name, out)

    def test_link_apply_only_unique(self):
        before = self.snapshot(self.notes)
        self.mem("link", "--apply")
        meta = notes.load_note(self.unique).meta
        self.assertEqual((meta["session_id"], meta["session_file"]), ("uniq", str(self.session)))
        after = self.snapshot(self.notes)
        self.assertEqual(after[self.ambiguous], before[self.ambiguous])
        self.assertEqual(after[self.lonely], before[self.lonely])

    def test_link_skips_already_linked(self):
        self.unique.write_text("---\nproject: %s\nsession_id: mine\n---\nx\n" % self.proj)
        self.mem("link", "--apply")
        self.assertEqual(notes.load_note(self.unique).meta["session_id"], "mine")


class NotesAndSearchTests(CliCase):
    def test_notes_from_subdir(self):
        self.note("2026-12-01 2000 old.md")
        self.note("2026-12-02 2000 new.md")
        self.note("2026-12-03 2000 elsewhere.md", self.home / "other")
        code, out = self.mem("notes", "--cwd", str(self.proj / "sub"))
        self.assertEqual(code, 0)
        self.assertNotIn("elsewhere", out)
        self.assertLess(out.index("new"), out.index("old"))
        self.assertIn("active", out)

    def test_search_ignores_tool_output(self):
        path = write_session(self.sessions, self.proj, [
            msg("user", "please use Playwright 1.2"),
            msg("toolResult", "secretword", isError=False)])
        _, out = self.mem("search", "playwright", "--cwd", str(self.proj))
        self.assertIn("%s:2" % path, out)
        _, out = self.mem("search", "secretword", "--cwd", str(self.proj))
        self.assertNotIn(str(path), out)

    def test_search_limited_to_project(self):
        write_session(self.sessions, self.home / "other", [msg("user", "needle")])
        _, out = self.mem("search", "needle", "--cwd", str(self.proj))
        self.assertNotIn(".jsonl", out)

    def test_notes_of_one_session_are_printed_as_paths_only(self):
        a = self.note("2026-12-01 2000 a.md", extra="session_id: s1\n")
        b = self.note("2026-12-02 2000 b.md", self.home / "other", "session_id: s1\n")
        self.note("2026-12-03 2000 c.md", extra="session_id: s10\n")
        self.note("2026-12-04 2000 d.md")
        self.assertEqual(self.mem("notes", "--session", "s1"), (0, "%s\n%s\n" % (b, a)))
        self.assertEqual(self.mem("notes", "--session", "none"), (0, ""))

    def test_notes_of_all_projects(self):
        self.note("2026-12-01 2000 here.md")
        self.note("2026-12-01 2000 there.md", self.home / "other")
        self.assertNotIn("there", self.mem("notes", "--cwd", str(self.proj))[1])
        out = self.mem("notes", "--cwd", str(self.proj), "--all-projects")[1]
        self.assertIn("here", out)
        self.assertIn("there", out)

    def test_note_continued_by_a_newer_one_is_hidden(self):
        self.note("2026-12-01 2000 first.md")
        self.note("2026-12-02 2000 second.md", extra='continues: "[[2026-12-01 2000 first]]"\n')
        self.note("2026-12-03 2000 third.md", extra="continues: 2026-12-02 2000 second\n")
        self.note("2026-12-03 2000 alone.md")
        args = ("notes", "--cwd", str(self.proj))
        out = self.mem(*args)[1]
        for name, shown in (("first", False), ("second", False), ("third", True), ("alone", True)):
            self.assertEqual(name in out, shown, name)
        self.assertIn("--all", out)
        self.assertIn("first", self.mem(*args, "--all")[1])

    def test_draft_does_not_hide_the_note_it_continues(self):
        self.note("2026-12-01 2000 first.md")
        draft = self.note("2026-12-02 2000 second.md", extra='continues: "[[2026-12-01 2000 first]]"\n')
        notes.set_meta(draft, {"status": "draft"})
        self.assertIn("first", self.mem("notes", "--cwd", str(self.proj))[1])

    def test_config_error_is_a_message_not_a_traceback(self):
        self.config.unlink()
        code, out = self.mem("notes")
        self.assertEqual(code, 1)
        self.assertIn("config.json", out)

    def test_launcher_works_through_symlink(self):
        link = self.home / "mem"
        link.symlink_to(ROOT / "bin" / "mem")
        r = subprocess.run([sys.executable, str(link), "notes"], capture_output=True, text=True,
                           cwd=str(self.proj))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_one_damaged_note_does_not_stop_the_others(self):
        self.note("2026-12-01 2000 ok.md")
        bad = self.notes / "2026-12-02 2000 bad.md"
        bad.write_bytes(b"---\nproject: /x\n---\ncaf\xe9\n")
        before = bad.read_bytes()
        for command in (("notes", "--cwd", str(self.proj)), ("link", "--apply")):
            code, out = self.mem(*command)
            self.assertEqual(code, 0)
            self.assertIn("2000 ok", out)
            self.assertIn(str(bad), out)
        self.assertEqual(bad.read_bytes(), before)
        self.assertEqual(self.mem("accept", str(bad))[0], 1)

    def test_missing_folder_is_a_config_error(self):
        for key in ("notes_dir", "sessions_dir"):
            data = json.loads(self.config.read_text())
            good, data[key] = data[key], str(self.home / "typo")
            self.config.write_text(json.dumps(data))
            for command in (("notes",), ("search", "x"), ("link",), ("dream", "--yes")):
                with self.subTest(key=key, command=command):
                    code, out = self.mem(*command)
                    self.assertEqual(code, 1)
                    self.assertIn(key, out)
                    self.assertIn("typo", out)
            data[key] = good
            self.config.write_text(json.dumps(data))

    def test_config_command_prints_real_locations(self):
        self.assertEqual(self.mem("config", "notes_dir"), (0, "%s\n" % self.notes))
        out = self.mem("config")[1]
        for text in (str(self.config), str(self.sessions), "state_dir"):
            self.assertIn(text, out)
        self.assertEqual(self.mem("config", "nope")[0], 1)

    def test_config_location_follows_xdg(self):
        xdg = self.home / "xdg/pi-memory/config.json"
        xdg.parent.mkdir(parents=True)
        self.config.rename(xdg)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / "xdg")}):
            del os.environ["MEM_CONFIG"]
            self.assertEqual(self.mem("config", "notes_dir")[0], 0)


if __name__ == "__main__":
    unittest.main()
