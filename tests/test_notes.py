import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pi_memory import notes, projects

NOTE = "---\ndate: 2026-12-01\nproject: /p\ntags: [a, b]\n# odd line\n---\n\n# Title\n\nBody\n"


class NoteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "2026-12-01 1230 topic.md"
        self.path.write_bytes(NOTE.encode())

    def test_load(self):
        n = notes.load_note(self.path)
        self.assertEqual((n.meta["project"], n.meta["tags"]), ("/p", "[a, b]"))
        self.assertEqual(n.body, "\n# Title\n\nBody\n")
        self.assertEqual(n.when.strftime("%Y-%m-%d %H:%M"), "2026-12-01 12:30")
        self.assertIsNotNone(n.when.tzinfo)

    def test_no_date_prefix_or_invalid_date_has_no_time(self):
        for name in ("idea.md", "2026-99-01 1230 x.md"):
            p = self.dir / name
            p.write_text("no frontmatter")
            n = notes.load_note(p)
            self.assertEqual((n.when, n.meta, n.body), (None, {}, "no frontmatter"))

    def test_set_meta_preserves_rest(self):
        notes.set_meta(self.path, {"session_id": "abc"})
        notes.set_meta(self.path, {"session_id": "abc"})
        raw = self.path.read_bytes()
        self.assertEqual(raw.count(b"session_id"), 1)
        self.assertEqual(raw.replace(b"session_id: abc\n", b""), NOTE.encode())

    def test_set_meta_fills_empty_key_and_keeps_crlf(self):
        crlf = NOTE.replace("# odd line", "session_id:").replace("\n", "\r\n")
        self.path.write_bytes(crlf.encode())
        notes.set_meta(self.path, {"session_id": "abc"})
        self.assertEqual(self.path.read_bytes(),
                         crlf.replace("session_id:", "session_id: abc").encode())

    def test_set_meta_creates_frontmatter(self):
        self.path.write_text("just text\n")
        notes.set_meta(self.path, {"session_id": "abc"})
        self.assertEqual(self.path.read_text(), "---\nsession_id: abc\n---\njust text\n")

    def test_checkable_text_excludes_corrections(self):
        before = notes.checkable_text(notes.load_note(self.path))
        with open(self.path, "a") as f:
            f.write("\n## Corrections\n\n- x\n")
        self.assertEqual(notes.checkable_text(notes.load_note(self.path)), before)
        with open(self.path, "a") as f:
            f.write("\n## Later\nnew\n")
        self.assertIn("new", notes.checkable_text(notes.load_note(self.path)))

    def test_list_newest_first(self):
        (self.dir / "2026-12-03 0900 b.md").write_text("b")
        (self.dir / "undated.md").write_text("u")
        self.assertEqual([n.path.name for n in notes.list_notes(self.dir)],
                         ["2026-12-03 0900 b.md", self.path.name, "undated.md"])


class DateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def when(self, name, date=None):
        path = self.dir / name
        path.write_text("---\ndate: %s\n---\nx" % date if date else "x")
        n = notes.load_note(path)
        return n.when and n.when.strftime("%Y-%m-%d %H:%M" if n.exact else "%Y-%m-%d")

    def test_other_file_name_formats(self):
        for name, expected in (("2026-12-20-new-topic.md", "2026-12-20"),
                               ("2026-12-20 10.15 topic.md", "2026-12-20 10:15"),
                               ("2026-12-20T10:15 topic.md", "2026-12-20 10:15"),
                               ("20261220-1015-topic.md", "2026-12-20 10:15"),
                               ("2026-12-20 9999 topic.md", "2026-12-20"),
                               ("2026-12-20.md", "2026-12-20"),
                               ("202612201 topic.md", None)):
            with self.subTest(name=name):
                self.assertEqual(self.when(name), expected)

    def test_date_property_is_used_when_the_name_has_no_date(self):
        self.assertEqual(self.when("topic.md", "2026-12-20"), "2026-12-20")
        self.assertEqual(self.when("topic.md", "2026-12-20 10:15"), "2026-12-20 10:15")
        self.assertIsNone(self.when("topic.md", "yesterday"))

    def test_date_property_adds_the_time_only_for_the_same_day(self):
        self.assertEqual(self.when("2026-12-20-topic.md", "2026-12-20 10:15"), "2026-12-20 10:15")
        self.assertEqual(self.when("2026-12-20-topic.md", "2026-12-01 10:15"), "2026-12-20")

    @unittest.skipIf(os.geteuid() == 0, "root can read everything")
    def test_unreadable_note_is_reported_as_damaged_not_as_gone(self):
        path = self.dir / "2026-12-20 1015 a.md"
        path.write_text("x")
        path.chmod(0)
        with mock.patch("pi_memory.notes.skipped"):
            found, damaged = notes.scan_notes(self.dir)
        self.assertEqual((found, [(n.path, n.readable) for n in damaged]), ([], [(path, False)]))


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        for d in (".git", "a/sub", "b", "repo/.git", "repo/src", "repo/docs"):
            (self.home / d).mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def same(self, a, b):
        return projects.same_project(str(self.home / a), str(self.home / b))

    def test_home_git_repo_does_not_merge_projects(self):
        self.assertFalse(self.same("a", "b"))
        self.assertFalse(self.same("", "a"))
        self.assertTrue(self.same("", ""))
        self.assertTrue(self.same("a", "a/sub"))
        self.assertFalse(self.same("a/sub", "a"))

    def test_same_repo_from_any_folder(self):
        self.assertTrue(self.same("repo/src", "repo/docs"))
        self.assertEqual(projects.project_root(str(self.home / "repo/src")), self.home / "repo")

    def worktree(self, name, common):
        """Lay out what `git worktree add` writes."""
        git = self.home / common / "worktrees" / name
        git.mkdir(parents=True)
        (git / "commondir").write_text("../..\n")
        (self.home / name / "src").mkdir(parents=True)
        (self.home / name / ".git").write_text("gitdir: %s\n" % git)

    def test_worktrees_belong_to_the_main_repository(self):
        self.worktree("wt1", "repo/.git")
        self.worktree("wt2", "repo/.git")
        self.assertTrue(self.same("repo", "wt1/src"))
        self.assertTrue(self.same("wt1", "repo/docs"))
        self.assertTrue(self.same("wt1", "wt2"))
        self.assertFalse(self.same("wt1", "a"))

    def test_worktrees_of_a_bare_repository_belong_together(self):
        self.worktree("wt1", "bare.git")
        self.worktree("wt2", "bare.git")
        self.assertTrue(self.same("wt1", "wt2"))

    def test_worktree_of_the_home_repository_is_its_own_project(self):
        self.worktree("wt1", ".git")
        self.assertTrue(self.same("wt1", "wt1/src"))
        self.assertFalse(self.same("wt1", "a"))
        self.assertFalse(self.same("", "wt1"))

    def test_submodule_is_its_own_project(self):
        (self.home / "repo/.git/modules/sub").mkdir(parents=True)
        (self.home / "repo/sub").mkdir()
        (self.home / "repo/sub/.git").write_text("gitdir: ../.git/modules/sub\n")
        self.assertFalse(self.same("repo/docs", "repo/sub"))

    def test_project_with_prose_or_missing_dir(self):
        self.assertFalse(projects.same_project("/x/y (cwd at end; not code)", "/x/y"))
        self.assertFalse(projects.same_project("", str(self.home)))
        self.assertTrue(projects.same_project("/gone/dir", "/gone/dir"))

    def test_recorded_path_that_is_not_absolute_is_no_project(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.home / "repo")
        for recorded in ("some project (gone)", ".", "src", None):
            with self.subTest(recorded=recorded):
                self.assertFalse(projects.same_project(recorded, str(self.home / "repo")))
        self.assertTrue(projects.same_project(str(self.home / "repo"), "src"))
        self.assertTrue(projects.same_project("~/repo", "src"))


if __name__ == "__main__":
    unittest.main()
