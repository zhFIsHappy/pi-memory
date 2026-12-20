import json
from unittest import mock

from pi_memory import dream, expire, notes, report
from pi_memory.runner import ModelError
from tests.test_batch import BatchCase


class ExpireCase(BatchCase):
    def setUp(self):
        super().setUp()
        self.old = self.note("2026-12-01 0900 old.md", body="port is 80\nlogo is red")
        self.new = self.note("2026-12-02 0900 new.md", body="moved to port 90, old plan dropped")
        self.prompts = []

    def model(self, *items):
        def ask(cfg, spec, system, prompt):
            self.assertEqual((system, spec), (expire.PROMPT, cfg.judge))
            self.prompts.append(prompt)
            return list(items)
        return ask

    def item(self, change="superseded", **kw):
        return {"note": 1, "change": change, "note_text": "port is 80", "correction": "it is 90 now",
                "quote": "moved to port 90", **kw}

    def compared(self):
        return [(j.note.path.name[16:-3], [n.path.name[16:-3] for n in j.older])
                for j in dream.plan(self.cfg) if j.kind == "expire"]


class ExpireTests(ExpireCase):
    def test_status_is_proposed_and_written_only_when_picked(self):
        before = self.snapshot(self.notes)
        path = self.dream(self.model(self.item()))
        self.assertEqual(self.snapshot(self.notes), before)
        self.assertIn("superseded", path.with_suffix(".md").read_text())
        self.assertEqual(report.apply(path), 0)
        self.assertEqual(self.snapshot(self.notes), before)
        self.assertEqual(report.apply(path, [1]), 1)
        self.assertEqual(report.apply(path, [1]), 0)
        n = notes.load_note(self.old)
        self.assertEqual((n.meta["status"], n.meta["superseded_by"]),
                         ("superseded", "[[2026-12-02 0900 new]]"))
        self.assertIn('superseded_by: "[[2026-12-02 0900 new]]"', self.old.read_text())
        self.assertEqual(n.body, "port is 80\nlogo is red\n")
        self.assertEqual(self.new.read_bytes(), before[self.new])

    def test_done_does_not_claim_a_replacement(self):
        report.apply(self.dream(self.model(self.item("done"))), [1])
        n = notes.load_note(self.old)
        self.assertEqual((n.meta["status"], "superseded_by" in n.meta), ("done", False))

    def test_outdated_statement_becomes_a_correction_linking_the_newer_note(self):
        report.apply(self.dream(self.model(self.item("statement"))))
        text = self.old.read_text()
        self.assertIn("- **Original**: port is 80 → **Correction**: it is 90 now "
                      "(evidence: “moved to port 90” [[2026-12-02 0900 new]], ", text)
        self.assertIn("status: active", text)

    def test_quote_missing_from_the_newer_note_is_marked(self):
        path = self.dream(self.model(self.item(quote="never said")))
        self.assertIn("quote not verified", path.with_suffix(".md").read_text())

    def test_prompt_has_newer_note_and_numbered_older_ones(self):
        self.dream(self.model())
        newer, older = self.prompts[0].split("<older")[0], self.prompts[0].split("<older")[1]
        self.assertIn("moved to port 90", newer)
        self.assertNotIn("logo is red", newer)
        self.assertIn('number="1"', older)
        self.assertIn("logo is red", older)

    def test_second_run_makes_no_calls_until_the_newer_note_changes(self):
        self.dream(self.model())
        self.assertEqual(dream.plan(self.cfg), [])
        with open(self.new, "a") as f:
            f.write("more\n")
        self.assertEqual(self.compared(), [("new", ["old"])])

    def test_malformed_items_fail_after_one_retry(self):
        bad = [self.item("delete"), self.item(note=2), self.item(note=0), self.item(note="x"),
               self.item(correction=""), self.item("statement", note_text="")]
        for item in bad:
            with self.subTest(item=item):
                self.prompts.clear()
                path = self.dream(self.model(item))
                self.assertEqual(self.data(path)["jobs"][0]["status"], "failed")
                self.assertEqual((self.data(path)["findings"], len(self.prompts)), ([], 2))

    def test_failure_is_retried_next_time(self):
        def fail(*a):
            raise ModelError("limit")
        self.dream(fail)
        self.assertEqual(self.compared(), [("new", ["old"])])


class RelatedTests(ExpireCase):
    def test_closed_draft_and_unrelated_notes_are_left_out(self):
        for status in ("done", "superseded", "draft"):
            notes.set_meta(self.note("2026-12-01 0800 %s.md" % status), {"status": status})
        self.note("2026-12-01 0700 elsewhere.md", self.home / "other")
        self.note("undated.md")
        self.assertEqual(self.compared(), [("new", ["old"])])

    def test_shared_tag_relates_notes_but_home_folder_and_generic_tag_do_not(self):
        for p in (self.old, self.new):
            p.unlink()
        for n, tags in ((1, "[claude-handoff, clipper]"), (2, "[claude-handoff, llm]"),
                        (3, "\n  - claude-handoff\n  - Clipper")):
            self.note("2026-12-0%d 0900 n%d.md" % (n, n), self.home, "tags: %s\n" % tags)
        self.assertEqual(self.compared(), [("n3", ["n1"])])

    def test_only_the_nearest_older_notes_are_sent(self):
        for i in range(10, 22):
            self.note("2026-11-%d 0900 x%d.md" % (i, i))
        sent = dict(self.compared())["new"]
        self.assertEqual(len(sent), expire.MAX_OLDER)
        self.assertEqual(sent[0], "old")

    def test_order_within_a_day_is_unknown_without_a_time(self):
        self.note("2026-12-02-some-dateonly.md")
        self.assertEqual(self.compared(), [("new", ["old"]), ("dateonly", ["old"])])

    def test_superseded_note_is_not_checked_again(self):
        self.pair("a")
        notes.set_meta(self.notes / "2026-12-01 2000 a.md", {"status": "superseded"})
        self.assertNotIn("check", [j.kind for j in dream.plan(self.cfg)])
        self.assertNotIn("draft", [j.kind for j in dream.plan(self.cfg)])


class StatusCommandTests(ExpireCase):
    def test_notes_hides_closed_ones_and_says_so(self):
        notes.set_meta(self.old, {"status": "done"})
        out = self.mem("notes", "--cwd", str(self.proj))[1]
        self.assertNotIn("0900 old", out)
        self.assertIn("--all", out)
        out = self.mem("notes", "--all", "--cwd", str(self.proj))[1]
        self.assertIn("0900 old", out)

    def test_old_active_note_is_flagged_by_age(self):
        self.note("2020-01-01 0900 ancient.md")
        with mock.patch("pi_memory.cli._age", lambda note: 5000 if "ancient" in note.path.name else 3):
            lines = self.mem("notes", "--cwd", str(self.proj))[1].splitlines()
        self.assertIn("5000 days old", next(l for l in lines if "ancient" in l))
        self.assertNotIn("days old", next(l for l in lines if "0900 new" in l))

    def test_status_command(self):
        self.assertEqual(self.mem("status", str(self.old), "superseded", "--by", str(self.new))[0], 0)
        self.assertEqual(notes.load_note(self.old).meta["superseded_by"], "[[2026-12-02 0900 new]]")
        self.assertEqual(self.mem("status", str(self.old), "active")[0], 0)
        n = notes.load_note(self.old)
        self.assertEqual((n.meta["status"], n.meta["superseded_by"]), ("active", ""))
        self.assertEqual(self.mem("status", "/nope.md", "done")[0], 1)
        self.assertEqual(self.mem("status", str(self.old), "done", "--by", "/nope.md")[0], 1)


class FrontmatterTests(ExpireCase):
    def test_forms_written_by_the_obsidian_property_editor(self):
        self.old.write_text('---\nstatus: "active"\nsession_id: \'abc\'\ntags:\n  - one\n  - "two"\ndate: x\n---\nb\n')
        n = notes.load_note(self.old)
        self.assertEqual((n.meta["status"], n.meta["session_id"], n.tags), ("active", "abc", ["one", "two"]))
        self.old.write_text("---\ntags: [one, 'two']\n---\nb\n")
        self.assertEqual(notes.load_note(self.old).tags, ["one", "two"])
        self.old.write_text("---\ntags: one, two\n---\n  - not a tag\n")
        self.assertEqual(notes.load_note(self.old).tags, ["one", "two"])
