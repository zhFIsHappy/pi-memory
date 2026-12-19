import json
import os
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from pi_memory import link, notes, sessions
from tests.helpers import START, iso, msg, write_session


class LinkTests(unittest.TestCase):
    """START is 20:00 UTC = 12:00 in Los Angeles; one message ends the session at 12:01."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"TZ": "America/Los_Angeles"})
        patch.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(patch.stop)

    def session(self, sid, cwd="/p", shift=0):
        return sessions.load_session(write_session(
            self.dir / "s", cwd, [msg("user", "A")], sid, START + timedelta(minutes=shift)))

    def note(self, hhmm, project="/p"):
        path = self.dir / ("2026-12-01 %s t.md" % hhmm)
        path.write_text("---\nproject: %s\n---\nx\n" % project)
        return notes.load_note(path)

    def ids(self, note, ss):
        return [s.id for s in link.candidates(note, ss)]

    def test_link_unique(self):
        ss = [self.session("s1"), self.session("other", cwd="/q"), self.session("late", shift=300)]
        self.assertEqual(self.ids(self.note("1200"), ss), ["s1"])

    def test_link_none(self):
        self.assertEqual(self.ids(self.note("1200", "/zzz"), [self.session("s1")]), [])

    def test_link_ambiguous(self):
        result = link.plan_links([self.note("1200")], [self.session("s1"), self.session("s2", shift=1)])
        self.assertEqual([s.id for s in result[0].matches], ["s1", "s2"])

    def test_link_edges(self):
        ss = [self.session("s1")]
        self.assertEqual(self.ids(self.note("1151"), ss), ["s1"])
        self.assertEqual(self.ids(self.note("1150"), ss), [])
        self.assertEqual(self.ids(self.note("1211"), ss), ["s1"])
        self.assertEqual(self.ids(self.note("1212"), ss), [])

    def test_undated_note_never_links(self):
        p = self.dir / "undated.md"
        p.write_text("---\nproject: /p\n---\n")
        self.assertEqual(self.ids(notes.load_note(p), [self.session("s1")]), [])

    def test_session_left_open_before_its_first_message_does_not_match(self):
        path = write_session(self.dir / "s", "/p", [msg("user", "A")], "idle")
        lines = path.read_text().split("\n")
        head = json.loads(lines[0])
        head["timestamp"] = iso(START - timedelta(hours=6))
        path.write_text("\n".join([json.dumps(head)] + lines[1:]))
        self.assertEqual(self.ids(self.note("0900"), [sessions.load_session(path)]), [])

    def test_path_that_is_not_absolute_never_links(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.dir)
        real = os.path.realpath(self.dir)
        for cwd, project in (("", real), ("sub", real + "/sub"), (real, "."), ("gone", "gone")):
            with self.subTest(cwd=cwd, project=project):
                self.assertEqual(self.ids(self.note("1200", project), [self.session("s1", cwd)]), [])


if __name__ == "__main__":
    unittest.main()
