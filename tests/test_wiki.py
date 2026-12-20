import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from pi_memory import config, dream, notes, wiki
from pi_memory.runner import ModelError
from tests.helpers import write_session
from tests.test_batch import TALK, FakeModel
from tests.test_cli import CliCase


def fact(subject, text, quote=None, **kw):
    return {"subject": subject, "summary": "about " + subject, "fact": text, "quote": quote or text, **kw}


class WikiCase(CliCase):
    def setUp(self):
        super().setUp()
        self.wiki = self.home / "Wiki"
        data = json.loads(self.config.read_text())
        self.config.write_text(json.dumps(dict(data, wiki_dir=str(self.wiki))))
        self.replies, self.prompts = {}, []
        patch = mock.patch("pi_memory.runner.ask", self.ask)
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, cfg, spec, system, prompt):
        self.assertEqual((system, spec), (wiki.PROMPT, cfg.judge))
        name = re.search(r'<note name="[\d-]+ \d+ (\w+)"', prompt).group(1)
        self.prompts.append((name, prompt))
        reply = self.replies.get(name, [])
        if isinstance(reply, Exception):
            raise reply
        return reply(prompt) if callable(reply) else reply

    def add(self, day, name, *facts, extra="", project=None):
        """A note whose body holds the quotes, and the model's reply for it."""
        self.replies[name] = list(facts)
        return self.note("2026-12-%02d 0900 %s.md" % (day, name), project, extra,
                         "\n".join(f["quote"] for f in facts) or "x")

    def build(self, code=0):
        got, out = self.mem("wiki", "--yes")
        self.assertEqual(got, code, out)
        return out

    def page(self, name):
        return (self.wiki / (name + ".md")).read_text()

    def names(self):
        return sorted(p.stem for p in self.wiki.glob("*.md"))


class BuildTests(WikiCase):
    def test_subject_in_two_notes_gets_a_page_and_one_note_only_an_index_line(self):
        self.add(1, "a", fact("Ollama", "needs 12 GB"), fact("Clipper", "uses SwiftUI"))
        self.add(2, "b", fact("ollama", "serves on 11434"))
        before = self.snapshot(self.notes)
        self.build()
        self.assertEqual(self.names(), ["Index", "Ollama"])
        page, index = self.page("Ollama"), self.page("Index")
        self.assertIn("- needs 12 GB ([[2026-12-01 0900 a]])", page)
        self.assertIn("- serves on 11434 ([[2026-12-02 0900 b]])", page)
        self.assertLess(page.index("serves on"), page.index("needs 12"))
        self.assertIn("- [[Ollama]]: about ollama (2 notes)", index)
        self.assertIn("- Clipper: about Clipper → [[2026-12-01 0900 a]]", index)
        self.assertEqual(self.snapshot(self.notes), before)

    def test_second_run_makes_no_calls_and_changes_nothing(self):
        self.add(1, "a", fact("S", "one"))
        self.add(2, "b", fact("S", "two"))
        self.build()
        before, calls = self.snapshot(self.wiki), len(self.prompts)
        self.build()
        self.assertEqual((self.snapshot(self.wiki), len(self.prompts)), (before, calls))

    def test_dry_run_makes_no_calls_and_no_files(self):
        self.add(1, "a", fact("S", "one"))
        before = self.snapshot(self.home)
        code, out = self.mem("wiki", "--dry-run")
        self.assertEqual((code, self.prompts, self.snapshot(self.home)), (0, [], before))
        self.assertIn("1", out)
        self.assertFalse(self.wiki.exists())

    def test_no_tty_requires_yes(self):
        self.add(1, "a", fact("S", "one"))
        with mock.patch("sys.stdin") as stdin:
            stdin.isatty.return_value = False
            self.assertEqual(self.mem("wiki")[0], 2)
        self.assertEqual(self.prompts, [])

    def test_fact_whose_quote_is_not_in_the_note_is_dropped(self):
        self.add(1, "a", fact("S", "one"))
        self.add(2, "b", fact("S", "two"))
        self.replies["b"].append(fact("S", "made up"))
        out = self.build()
        self.assertNotIn("made up", self.page("S"))
        self.assertIn("1", next(l for l in out.splitlines() if "Dropped" in l))

    def test_notes_are_read_oldest_first_and_see_existing_subjects_and_facts(self):
        self.add(2, "b", fact("S", "two"))
        self.add(1, "a", fact("S", "one"))
        self.build()
        self.assertEqual([n for n, _ in self.prompts], ["a", "b"])
        self.assertIn("about S", self.prompts[1][1])
        self.assertIn("one", self.prompts[1][1].split("<note")[0])

    def test_pages_sharing_a_note_are_related(self):
        self.add(1, "a", fact("S", "one"), fact("T", "uno"))
        self.add(2, "b", fact("S", "two"), fact("T", "dos"))
        self.build()
        self.assertIn("- [[T]]", self.page("S"))

    def test_model_text_cannot_break_the_page(self):
        self.add(1, "a", fact("A/B: [[x]] #1", "one\n## Two <!-- pi-memory:end --> [[ghost]]", "q1"))
        self.add(2, "b", fact("A/B: [[x]] #1", "three", "q2"))
        self.build()
        page = self.page("A B x 1")
        self.assertEqual(page.count("<!-- pi-memory:end -->"), 1)
        self.assertNotIn("\n## Two", page)
        self.assertNotIn("[[ghost]]", page)
        self.build()

    def test_subject_called_index_does_not_take_the_index_page(self):
        self.add(1, "a", fact("Index", "one"))
        self.add(2, "b", fact("index", "two"))
        self.build()
        self.assertEqual(len(self.names()), 2)
        self.assertIn("## Subjects", self.page("Index"))


class StaleTests(WikiCase):
    def setUp(self):
        super().setUp()
        self.a = self.add(1, "a", fact("S", "port 80"))
        self.b = self.add(2, "b", fact("S", "logo blue"))

        def newer(prompt):
            ids = {f["fact"]: f["id"] for f in json.loads(
                prompt.split("<facts>")[1].split("</facts>")[0])}
            return [fact("S", "port 90", replaces=[ids["port 80"], 999])]
        self.c = self.add(3, "c", fact("S", "port 90"))
        self.replies["c"] = newer

    def test_replaced_fact_moves_out_of_the_current_ones(self):
        self.build()
        current, old = self.page("S").split("## No longer true")
        self.assertNotIn("port 80", current)
        self.assertIn("~~port 80~~ → [[2026-12-03 0900 c]]", old)

    def test_superseded_note_leaves_the_wiki_without_a_model_call(self):
        self.build()
        calls = len(self.prompts)
        notes.set_meta(self.c, {"status": "superseded"})
        self.build()
        self.assertEqual(len(self.prompts), calls)
        page = self.page("S")
        self.assertNotIn("port 90", page)
        self.assertNotIn("No longer true", page)
        self.assertIn("- port 80", page)

    def test_deleted_note_prunes_a_page_that_is_no_longer_needed(self):
        self.build()
        self.b.unlink()
        self.c.unlink()
        self.build()
        self.assertEqual(self.names(), ["Index"])

    def test_older_note_cannot_replace_a_newer_fact(self):
        self.build()
        with open(self.a, "a") as f:
            f.write("port 80 again\n")
        self.replies["a"] = lambda p: [fact("S", "port 80", replaces=list(range(50)))]
        self.build()
        self.assertIn("- port 90", self.page("S").split("## Sources")[0])
        self.assertIn("- logo blue", self.page("S"))

    def test_changed_note_replaces_its_own_facts(self):
        self.build()
        self.b.write_text(self.b.read_text().replace("logo blue", "logo green"))
        self.replies["b"] = [fact("S", "logo green")]
        self.build()
        self.assertNotIn("logo blue", self.page("S"))
        self.assertIn("logo green", self.page("S"))

    def append(self, note, text="more"):
        with open(note, "a") as f:
            f.write(text + "\n")

    def test_replaced_fact_stays_replaced_when_the_newer_note_is_read_again(self):
        self.build()
        self.append(self.c)
        self.replies["c"] = []
        self.build()
        current, old = self.page("S").split("## No longer true")
        self.assertNotIn("port 80", current)
        self.assertIn("- port 90", current)
        self.assertIn("~~port 80~~", old)

    def test_replaced_fact_stays_replaced_when_its_own_note_is_read_again(self):
        self.build()
        self.append(self.a)
        self.replies["a"] = [fact("S", "port 80")]
        self.build()
        current, old = self.page("S").split("## No longer true")
        self.assertNotIn("port 80", current)
        self.assertEqual(old.count("port 80"), 1)

    def test_replaced_fact_returns_when_the_statement_replacing_it_is_gone(self):
        self.build()
        self.c.write_text(self.c.read_text().replace("port 90", "nothing"))
        self.replies["c"] = []
        self.build()
        self.assertIn("- port 80", self.page("S"))
        self.assertNotIn("No longer true", self.page("S"))

    def test_replaced_fact_returns_when_the_statement_replacing_it_was_wrong(self):
        self.build()
        state = dream.State(config.load_config().state_dir / "state.json")
        state.flag(self.c, ["port 90"])
        state.save()
        self.append(self.c, "\n## Corrections\n\n- it was 80 after all")
        self.replies["c"] = []
        self.build()
        self.assertIn("- port 80", self.page("S"))

    def test_replacement_recorded_by_an_earlier_version_is_kept(self):
        self.build()
        path = config.load_config().state_dir / "wiki.json"
        data = json.loads(path.read_text())
        for f in data["facts"]:
            f.pop("replaced_quote", None)
        path.write_text(json.dumps(data))
        self.append(self.c)
        self.replies["c"] = []
        self.build()
        self.assertIn("~~port 80~~", self.page("S"))

    def test_fact_the_model_leaves_out_stays_while_its_quote_is_in_the_note(self):
        self.build()
        self.append(self.b)
        self.replies["b"] = []
        self.build()
        self.assertIn("- logo blue", self.page("S"))

    def test_fact_picked_again_is_updated_not_duplicated(self):
        self.build()
        self.append(self.b)
        self.replies["b"] = [fact("S", "the logo is blue", "logo blue")]
        self.build()
        self.assertIn("- the logo is blue", self.page("S"))
        self.assertNotIn("- logo blue", self.page("S"))

    def test_note_can_replace_its_own_earlier_fact(self):
        self.build()
        self.append(self.b, "logo green")

        def reply(prompt):
            facts = json.loads(prompt.split("<facts>")[1].split("</facts>")[0])
            own = [f["id"] for f in facts if f.get("own")]
            self.assertEqual(len(own), 1)
            return [fact("S", "logo green", replaces=own)]
        self.replies["b"] = reply
        self.build()
        self.assertIn("- logo green", self.page("S"))
        self.assertNotIn("logo blue", self.page("S"))

    def test_failure_keeps_old_facts_and_is_retried(self):
        self.build()
        with open(self.b, "a") as f:
            f.write("more\n")
        self.replies["b"] = ModelError("limit")
        out = self.build(code=1)
        self.assertIn("limit", out)
        self.assertIn("logo blue", self.page("S"))
        self.replies["b"] = [fact("S", "logo blue")]
        calls = len(self.prompts)
        self.build()
        self.assertEqual(len(self.prompts), calls + 1)

    def test_killed_run_is_completed_by_the_next_one(self):
        self.replies["c"] = []
        with mock.patch.object(wiki, "sync", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.mem("wiki", "--yes")
        self.assertFalse(self.wiki.exists())
        calls = len(self.prompts)
        self.build()
        self.assertEqual(len(self.prompts), calls)
        self.assertIn("logo blue", self.page("S"))


class OwnershipTests(WikiCase):
    def setUp(self):
        super().setUp()
        self.add(1, "a", fact("S", "one"))
        self.add(2, "b", fact("S", "two"))

    def grow(self):
        self.add(3, "c", fact("S", "three"))
        return self.build()

    def test_existing_page_of_the_user_is_left_alone(self):
        self.wiki.mkdir()
        for name in ("S", "Index"):
            (self.wiki / (name + ".md")).write_text("mine")
        out = self.build()
        self.assertEqual((self.page("S"), self.page("Index")), ("mine", "mine"))
        self.assertIn("S.md", out)

    def test_text_around_the_block_is_kept(self):
        self.build()
        path = self.wiki / "S.md"
        path.write_text("my intro\n" + path.read_text() + "my notes\n")
        self.grow()
        page = self.page("S")
        self.assertTrue(page.startswith("my intro\n") and page.endswith("my notes\n"))
        self.assertIn("three", page)

    def test_edit_inside_the_block_is_not_overwritten(self):
        self.build()
        path = self.wiki / "S.md"
        path.write_text(path.read_text().replace("- one", "- ONE, edited"))
        before = path.read_bytes()
        self.assertIn("S.md", self.grow())
        self.assertEqual(path.read_bytes(), before)

    def test_unneeded_page_with_user_text_is_not_deleted(self):
        self.build()
        path = self.wiki / "S.md"
        path.write_text(path.read_text() + "my notes\n")
        next(self.notes.glob("*b.md")).unlink()
        self.build()
        self.assertIn("my notes", self.page("S"))
        self.assertNotIn("- one", self.page("S"))


class TrustTests(WikiCase):
    def test_linked_note_waits_until_it_is_checked(self):
        write_session(self.sessions, self.proj, TALK, "s")
        self.add(1, "a", fact("S", "port is 80"), extra="session_id: s\n")
        out = self.build()
        self.assertEqual(self.prompts, [])
        self.assertIn("mem dream", out)
        cfg = config.load_config()
        dream.run(cfg, dream.plan(cfg), ask=FakeModel())
        self.add(2, "b", fact("S", "two"))
        self.build()
        page = self.page("S") if (self.wiki / "S.md").exists() else self.page("Index")
        self.assertNotIn("port is 80", page)  # the check reported this statement as wrong
        self.assertEqual(len(self.prompts), 2)

    def test_draft_is_not_used(self):
        notes.set_meta(self.add(1, "a", fact("S", "one")), {"status": "draft"})
        self.build()
        self.assertEqual(self.prompts, [])

    def test_source_that_was_never_checked_says_so(self):
        self.add(1, "a", fact("S", "one"))
        self.add(2, "b", fact("S", "two"), extra="session_id: gone\n")
        self.build()
        self.assertEqual(self.page("S").count("not checked"), 2)

    def test_applied_correction_triggers_a_new_read_and_may_be_quoted(self):
        a = self.add(1, "a", fact("S", "port is 80"))
        self.add(2, "b", fact("S", "two"))
        self.build()
        cfg = config.load_config()
        state = dream.State(cfg.state_dir / "state.json")
        state.flag(a, ["port is 80"])
        state.save()
        line = "- **Original**: port is 80 → **Correction**: port is 90"
        with open(a, "a") as f:
            f.write("\n## Corrections\n\n%s\n" % line)
        self.replies["a"] = [fact("S", "port is 80"), fact("S", "uses port 90", line)]
        self.build()
        self.assertIn("uses port 90", self.page("S"))
        self.assertNotIn("- port is 80", self.page("S"))


class NotesCommandTests(WikiCase):
    def test_notes_lists_wiki_pages_of_this_project_only(self):
        self.add(1, "a", fact("S", "one"))
        self.add(2, "b", fact("S", "two"))
        for day, name in ((3, "c"), (4, "d")):
            self.add(day, name, fact("Elsewhere", name + name), project=self.home / "other")
        self.build()
        out = self.mem("notes", "--cwd", str(self.proj))[1]
        self.assertIn("%s\n    about S\n" % (self.wiki / "S.md"), out)
        self.assertIn("read the ones about your task", out)
        self.assertNotIn("Elsewhere", out)


class FailureTests(WikiCase):
    def test_notes_that_keep_failing_do_not_block_the_others(self):
        for day in range(1, 6):
            self.add(day, "n%d" % day, fact("S", "fact %d" % day))
        for name in ("n1", "n2", "n3"):
            self.replies[name] = ModelError("no")
        self.build(code=1)
        self.prompts.clear()
        self.build(code=1)
        self.assertEqual([name for name, _ in self.prompts][:2], ["n4", "n5"])

    @unittest.skipIf(os.geteuid() == 0, "root can read everything")
    def test_note_that_cannot_be_read_keeps_its_facts(self):
        note = self.add(1, "a", fact("S", "one"))
        self.add(2, "b", fact("S", "two"))
        self.build()
        note.chmod(0)
        self.build()
        self.assertIn("- one (", self.page("S"))


class WikiConfigTests(WikiCase):
    def test_outside_a_vault_mem_wiki_asks_for_the_folder(self):
        self.load()
        self.add(1, "a", fact("S", "one"))
        code, out = self.mem("wiki", "--yes")
        self.assertEqual((code, self.prompts), (1, []))
        self.assertIn("wiki_dir", out)
        self.assertEqual(self.mem("notes", "--cwd", str(self.proj))[0], 0)

    def load(self, **changes):
        data = json.loads(self.config.read_text())
        data.pop("wiki_dir", None)
        data.update(changes)
        self.config.write_text(json.dumps(data))
        return config.load_config()

    def test_default_folder_is_in_the_vault_root(self):
        vault = self.home / "vault"
        (vault / ".obsidian").mkdir(parents=True)
        deep = vault / "x" / "Handoffs"
        deep.mkdir(parents=True)
        self.assertEqual(self.load(notes_dir=str(deep)).wiki_dir, vault / "Wiki")
        self.assertEqual(self.load(notes_dir=str(vault)).wiki_dir, vault / "Wiki")
        self.assertIsNone(self.load(notes_dir=str(self.notes)).wiki_dir)
        self.assertEqual(self.load(wiki_dir="~/W").wiki_dir, Path(self.home) / "W")

    def test_wiki_folder_must_not_be_the_notes_folder(self):
        with self.assertRaisesRegex(config.ConfigError, "wiki_dir"):
            self.load(wiki_dir=str(self.notes))
