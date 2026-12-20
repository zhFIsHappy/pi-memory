import contextlib
import io
import json
import os
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from pi_memory import cli, config, dream, expire, notes, report
from pi_memory.runner import ModelError
from tests.helpers import START, append_messages, msg, write_session
from tests.test_cli import CliCase

TALK = [msg("user", "use port 80"), msg("assistant", "ok"), msg("user", "now port 90"),
        msg("assistant", "done"), msg("user", "thanks")]


class FakeModel:
    def __init__(self, fail_on=(), audit=()):
        self.calls, self.prompts, self.fail_on, self.audit = [], [], fail_on, list(audit)

    def __call__(self, cfg, spec, system, prompt):
        kind = {dream.READER_PROMPT: "read", dream.JUDGE_PROMPT: "judge",
                dream.AUDIT_PROMPT: "audit", dream.DRAFT_PROMPT: "draft",
                expire.PROMPT: "expire"}[system]
        self.calls.append(kind)
        self.prompts.append(prompt)
        if any(word in prompt for word in self.fail_on):
            raise ModelError("limit")
        if kind == "read":
            m = re.search(r"\[(L\d+) user [^\]]*\]\nnow port 90", prompt)
            return [{"claim": "c", "quote": "now port 90", "loc": m.group(1)}] if m else []
        if kind == "judge":
            return [{"note_text": "port is 80", "correction": "port is 90",
                     "evidence": "now port 90", "loc": "L4"}]
        if kind == "expire":
            return []
        if kind == "audit":
            return self.audit
        return [{"title": "Port/work: v1", "markdown": "## Goal\n\nMove port"}]


class BatchCase(CliCase):
    def setUp(self):
        super().setUp()
        self.cfg = config.load_config()

    def pair(self, sid, body="port is 80", entries=TALK):
        s = write_session(self.sessions, self.proj, entries, sid)
        n = self.note("2026-12-01 2000 %s.md" % sid, extra="session_id: %s\n" % sid,
                      body="%s in %s" % (body, sid))
        return s, n

    def dream(self, model, session=None):
        return dream.run(self.cfg, dream.plan(self.cfg, session), ask=model)

    def data(self, path):
        return json.loads(path.read_text(encoding="utf-8"))


class RunTests(BatchCase):
    def test_second_run_makes_no_calls(self):
        self.pair("a")
        self.dream(FakeModel())
        self.assertEqual(dream.plan(self.cfg), [])

    def test_new_messages_only(self):
        s, _ = self.pair("a")
        self.dream(FakeModel())
        append_messages(s, [msg("user", "fresh one"), msg("assistant", "fresh two")], 6, "e5")
        m = FakeModel()
        self.dream(m)
        self.assertIn("fresh one", m.prompts[0])
        self.assertIn("fresh two", m.prompts[0])
        self.assertNotIn("use port 80", m.prompts[0])

    def test_changed_note_rechecks_whole_session(self):
        _, n = self.pair("a")
        self.dream(FakeModel())
        with open(n, "a") as f:
            f.write("more\n")
        m = FakeModel()
        self.dream(m)
        self.assertIn("use port 80", m.prompts[0])

    def test_two_notes_on_one_session_are_both_checked(self):
        self.pair("a")
        self.note("2026-12-01 2001 second.md", extra="session_id: a\n", body="second note")
        m = FakeModel()
        self.dream(m)
        self.assertEqual(m.calls.count("read"), 2)
        self.assertEqual(dream.plan(self.cfg), [])

    def test_failure_midway_keeps_progress(self):
        for sid in ("a", "b", "c"):
            self.pair(sid)
        path = self.dream(FakeModel(fail_on=["in b"]))
        self.assertEqual([j["status"] for j in self.data(path)["jobs"]], ["ok", "failed", "ok"])
        self.assertEqual([j.session.id for j in dream.plan(self.cfg)], ["b"])

    def test_three_failures_in_a_row_stops_batch(self):
        for sid in ("a", "b", "c", "d", "e"):
            self.pair(sid)
        m = FakeModel(fail_on=["in "])
        path = self.dream(m)
        self.assertEqual(len(m.calls), 3)
        self.assertEqual([j["status"] for j in self.data(path)["jobs"]],
                         ["failed"] * 3 + ["not_run"] * 2)
        self.assertIn("failed several times in a row", path.with_suffix(".md").read_text())

    def test_interrupt_keeps_finished_findings_and_state(self):
        for sid in ("a", "b"):
            self.pair(sid)

        class Stop(FakeModel):
            def __call__(self, cfg, spec, system, prompt):
                if "in b" in prompt:
                    raise KeyboardInterrupt
                return super().__call__(cfg, spec, system, prompt)

        with self.assertRaises(KeyboardInterrupt):
            self.dream(Stop())
        saved = list((self.home / "state" / "reports").glob("*.json"))
        self.assertEqual(len(self.data(saved[0])["findings"]), 1)
        self.assertEqual([j.session.id for j in dream.plan(self.cfg)], ["b"])

    def test_audit_every_tenth(self):
        for i in range(6):
            self.pair("a%d" % i)
        m = FakeModel()
        self.dream(m)
        for i in range(6):
            self.pair("b%d" % i)
        self.dream(m)
        self.assertEqual(m.calls.count("audit"), 1)

    def test_audit_reports_only_what_the_check_missed(self):
        self.cfg.audit_every = 1
        self.pair("a")
        same = {"note_text": "port is 80", "correction": "90", "evidence": "x", "loc": "L4"}
        new = {"note_text": "logo is red", "correction": "blue", "evidence": "x", "loc": "L6"}
        path = self.dream(FakeModel(audit=[same, new]))
        missed = [f["note_text"] for f in self.data(path)["findings"] if f["source"] == "audit"]
        self.assertEqual(missed, ["logo is red"])
        self.assertIn("Found by the audit, missed by the normal check", path.with_suffix(".md").read_text())

    def test_failed_audit_keeps_check_and_is_retried_next(self):
        self.cfg.audit_every = 2
        self.pair("a")
        self.pair("b")
        m = FakeModel()
        real = m.__call__

        def flaky(cfg, spec, system, prompt):
            if system == dream.AUDIT_PROMPT and "in b" in prompt:
                raise ModelError("limit")
            return real(cfg, spec, system, prompt)

        path = self.dream(flaky)
        self.assertEqual([j["status"] for j in self.data(path)["jobs"]], ["ok", "ok"])
        self.pair("c")
        self.dream(m)
        self.assertEqual(m.calls.count("audit"), 1)

    def test_run_never_touches_existing_notes_or_sessions(self):
        self.pair("a")
        before = (self.snapshot(self.notes), self.snapshot(self.sessions))
        self.dream(FakeModel())
        self.assertEqual((self.snapshot(self.notes), self.snapshot(self.sessions)), before)


class FailureOrderTests(BatchCase):
    def test_permanent_failures_do_not_block_the_rest(self):
        for sid in "abcdefg":
            self.pair(sid)
        m = FakeModel(fail_on=["in %s" % x for x in "abcdef"])
        for _ in range(3):
            self.dream(m)
        self.assertNotIn("g", [j.session.id for j in dream.plan(self.cfg)])

    def test_success_clears_the_failure_record(self):
        for sid in "ab":
            self.pair(sid)
        self.dream(FakeModel(fail_on=["in a"]))
        self.dream(FakeModel())
        state = json.loads((self.home / "state" / "state.json").read_text())
        self.assertEqual(state["failed"], {})

    def test_failed_draft_also_goes_last(self):
        write_session(self.sessions, self.proj, TALK + [msg("user", "poison")], "a")
        self.pair("b")
        self.dream(FakeModel(fail_on=["poison"]))
        self.pair("c")
        path = self.dream(FakeModel())
        self.assertEqual([j["session"] for j in self.data(path)["jobs"]], ["c", "a"])


class AuditMergeTests(BatchCase):
    def test_audit_rewording_is_listed_apart_and_only_applied_when_picked(self):
        self.cfg.audit_every = 1
        _, n = self.pair("a")
        other = {"note_text": "port is 80", "correction": "port is 443", "evidence": "x", "loc": "L4"}
        path = self.dream(FakeModel(audit=[other]))
        self.assertEqual([(f["source"], f["correction"]) for f in self.data(path)["findings"]],
                         [("check", "port is 90"), ("audit_same", "port is 443")])
        md = path.with_suffix(".md").read_text()
        self.assertNotIn("missed by the normal check", md)
        self.assertIn("port is 443", md)
        self.assertEqual(report.apply(path), 1)
        self.assertNotIn("port is 443", n.read_text())
        self.assertEqual(report.apply(path, [2]), 1)
        self.assertIn("port is 443", n.read_text())

    def decided(self, path):
        d = self.data(path)
        return d.get("adopted"), d.get("skipped")

    def findings(self, *corrections):
        """A finished report with one finding per correction, the last one reworded by the audit."""
        _, n = self.pair("a")
        rep = report.Report(self.cfg.state_dir / "reports")
        found = [dream.Finding("port is 80", c, "now port 90", "L4") for c in corrections]
        rep.add_findings(n, found[:-1], "check")
        rep.add_findings(n, found[-1:], "audit_same")
        rep.data["finished"] = True
        rep.save()
        return rep.path

    def test_picking_numbers_records_the_others_as_skipped(self):
        path = self.findings("one", "two", "three")
        report.apply(path, [1])
        self.assertEqual(self.decided(path), ([1], [2, 3]))

    def test_unknown_number_changes_and_records_nothing(self):
        path = self.findings("one", "two")
        before = self.snapshot(self.home)
        code, out = self.mem("apply", str(path), "--only", "1,99")
        self.assertEqual((code, self.snapshot(self.home)), (1, before))
        self.assertIn("99", out)

    def test_note_that_is_gone_is_named(self):
        path = self.findings("one", "two")
        note = next(self.notes.glob("*.md"))
        note.unlink()
        self.assertIn(str(note), self.mem("apply", str(path), "--only", "1")[1])

    def test_number_picked_later_is_no_longer_skipped(self):
        path = self.findings("one", "two", "three")
        report.apply(path, [1])
        report.apply(path, [3])
        self.assertEqual(self.decided(path), ([1, 3], [2]))

    def test_applying_everything_leaves_items_it_does_not_cover_undecided(self):
        path = self.findings("one", "two", "three")
        report.apply(path)
        self.assertEqual(self.decided(path), ([1, 2], []))

    def test_applying_none_changes_no_note(self):
        path = self.findings("one", "two")
        before = self.snapshot(self.notes)
        code, out = self.mem("apply", str(path), "--none")
        self.assertEqual((code, self.decided(path)), (0, ([], [1, 2])))
        self.assertEqual(self.snapshot(self.notes), before)

    def test_finding_for_a_deleted_note_is_not_counted_as_adopted(self):
        path = self.findings("one", "two")
        next(self.notes.glob("*.md")).unlink()
        with contextlib.redirect_stderr(io.StringIO()):
            report.apply(path, [1])
        self.assertEqual(self.decided(path), ([], [2]))

    def test_stats_add_up_all_reports(self):
        code, out = self.mem("stats")
        self.assertEqual(code, 0)
        self.assertIn("No findings yet", out)
        first = self.findings("one", "two", "three")
        self.findings("four", "five")
        report.apply(first, [1])
        (self.cfg.state_dir / "reports/broken.json").write_text("{")
        code, out = self.mem("stats")
        self.assertEqual(code, 0)
        rows = [" ".join(line.split()) for line in out.splitlines()]
        self.assertIn("Errors found: 3 reported, 1 adopted, 1 skipped, 1 undecided", rows)
        self.assertIn("Corrected differently by the audit: 2 reported, 0 adopted, 1 skipped, 1 undecided", rows)
        self.assertIn("Total: 5 reported, 1 adopted, 2 skipped, 2 undecided", rows)

    def judge(self, **changes):
        """A model whose judge reports the port, with some fields changed."""
        model = FakeModel()

        def ask(cfg, spec, system, prompt):
            items = model(cfg, spec, system, prompt)
            return [dict(i, **changes) for i in items] if system == dream.JUDGE_PROMPT else items
        return ask

    def decide_then_recheck(self, only, model):
        """Decide on the one finding, change the note so it is checked again, and return that report."""
        _, n = self.pair("a")
        first = self.dream(FakeModel())
        report.apply(first, only)
        n.write_text(n.read_text().replace("in a", "in a, edited"))
        return first, self.dream(model)

    def test_skipped_finding_is_not_listed_again(self):
        first, second = self.decide_then_recheck([], self.judge(correction="it is 90 now"))
        self.assertEqual(self.data(second)["findings"], [])
        md = second.with_suffix(".md").read_text()
        self.assertIn("you decided on before: 1", md)
        self.assertIn(first.stem, md)

    def test_adopted_finding_is_not_listed_again(self):
        _, second = self.decide_then_recheck([1], FakeModel())
        self.assertEqual(self.data(second)["findings"], [])

    def test_skipped_finding_with_new_evidence_is_listed(self):
        _, second = self.decide_then_recheck([], self.judge(evidence="thanks", loc="L6"))
        self.assertEqual(len(self.data(second)["findings"]), 1)

    def test_other_statement_with_the_same_evidence_is_listed(self):
        _, second = self.decide_then_recheck([], self.judge(note_text="done in a"))
        self.assertEqual(len(self.data(second)["findings"]), 1)

    def test_finding_nobody_decided_on_is_listed_again(self):
        _, n = self.pair("a")
        self.dream(FakeModel())
        n.write_text(n.read_text().replace("in a", "in a, edited"))
        self.assertEqual(len(self.data(self.dream(FakeModel()))["findings"]), 1)

    def test_newer_note_with_a_new_quote_counts_as_new_evidence(self):
        _, n = self.pair("a")
        def add(quote):
            rep = report.Report(self.cfg.state_dir / "reports")
            rep.add_findings(n, [dream.Finding("port is 80", "90", quote, "[[newer]]")], "newer")
            rep.add_findings(n, [dream.Finding("", "finished", quote, "[[newer]]", status="done")], "status")
            rep.data["finished"] = True
            rep.save()
            return rep
        report.apply(add("first quote").path, [])
        self.assertEqual(len(add("first quote").data["findings"]), 0)
        self.assertEqual(len(add("second quote").data["findings"]), 2)

    def test_unverified_evidence_is_marked_in_report_and_note(self):
        self.cfg.audit_every = 1
        _, n = self.pair("a")
        fake = {"note_text": "logo", "correction": "blue", "evidence": "NEVER SAID", "loc": "L99"}
        path = self.dream(FakeModel(audit=[fake]))
        md = path.with_suffix(".md").read_text()
        self.assertEqual(md.count("quote not verified"), 1)
        self.assertIn("“NEVER SAID” L99 (quote not verified)", md)
        report.apply(path)
        report.apply(path)
        self.assertEqual(n.read_text().count("quote not verified"), 1)


class ApplyTests(BatchCase):
    def setUp(self):
        super().setUp()
        _, self.n = self.pair("a")
        self.before = self.n.read_text()
        self.report = self.dream(FakeModel())

    def test_apply_keeps_original_body_as_prefix(self):
        self.assertEqual(report.apply(self.report), 1)
        text = self.n.read_text()
        self.assertTrue(text.startswith(self.before))
        tail = text[len(self.before):]
        self.assertIn("## Corrections", tail)
        self.assertIn("- **Original**: port is 80 → **Correction**: port is 90 (evidence: “now port 90” L4, ", tail)

    def test_apply_twice_no_duplicates(self):
        report.apply(self.report)
        once = self.n.read_text()
        self.assertEqual(report.apply(self.report), 0)
        self.assertEqual(self.n.read_text(), once)

    def test_apply_does_not_trigger_recheck(self):
        report.apply(self.report)
        self.assertEqual(dream.plan(self.cfg), [])

    def test_apply_only_selected(self):
        with self.assertRaises(ValueError):
            report.apply(self.report, [2])
        self.assertEqual(self.n.read_text(), self.before)

    def test_apply_stays_inside_existing_section(self):
        self.n.write_text(self.before + "\n## Corrections\n\n- old\n\n## After\nend\n")
        report.apply(self.report)
        text = self.n.read_text()
        self.assertLess(text.index("port is 90"), text.index("## After"))
        self.assertEqual(text.count("## Corrections"), 1)

    def test_apply_survives_deleted_note(self):
        self.n.unlink()
        self.assertEqual(report.apply(self.report), 0)

    def test_multiline_model_text_stays_one_bullet(self):
        d = self.data(self.report)
        d["findings"][0]["correction"] = "one\n## Two"
        self.report.write_text(json.dumps(d))
        report.apply(self.report)
        self.assertIn("one ## Two", self.n.read_text())


class DraftTests(BatchCase):
    def test_draft_created_with_status_draft(self):
        s = write_session(self.sessions, self.proj, TALK, "solo")
        self.dream(FakeModel())
        path = self.notes / "2026-12-01 2005 Port work v1.md"
        n = notes.load_note(path)
        self.assertEqual((n.meta["status"], n.meta["session_id"], n.meta["session_file"]),
                         ("draft", "solo", str(s)))
        self.assertIn("Move port", n.body)
        self.assertEqual(dream.plan(self.cfg), [])

    def test_draft_never_overwrites(self):
        write_session(self.sessions, self.proj, TALK, "solo")
        taken = self.note("2026-12-01 2005 Port work v1.md", self.home / "other")
        before = taken.read_bytes()
        self.dream(FakeModel())
        self.assertEqual(taken.read_bytes(), before)
        self.assertTrue((self.notes / "2026-12-01 2005 Port work v1 (2).md").exists())

    def test_deleted_draft_is_not_recreated(self):
        write_session(self.sessions, self.proj, TALK, "solo")
        self.dream(FakeModel())
        next(self.notes.glob("*.md")).unlink()
        self.assertEqual(dream.plan(self.cfg), [])

    def test_accept_makes_draft_checkable(self):
        write_session(self.sessions, self.proj, TALK, "solo")
        self.dream(FakeModel())
        path = next(self.notes.glob("*.md"))
        self.assertEqual(self.mem("accept", str(path))[0], 0)
        self.assertEqual(notes.load_note(path).meta["status"], "active")
        self.assertEqual([j.kind for j in dream.plan(self.cfg)], ["check"])

    def test_short_session_skipped(self):
        write_session(self.sessions, self.proj, TALK[:3], "short")
        self.assertEqual(dream.plan(self.cfg), [])

    def test_session_with_possible_unlinked_note_not_drafted(self):
        write_session(self.sessions, self.proj, TALK, "solo")
        self.note("2026-12-01 2001 old.md")
        self.assertEqual(dream.plan(self.cfg), [])
        self.assertIn("mem link", self.mem("dream", "--dry-run")[1])

    def test_session_with_a_note_of_that_day_is_not_drafted(self):
        write_session(self.sessions, self.proj, TALK, "solo")
        self.note("2026-12-01-old.md")
        self.assertEqual(dream.plan(self.cfg), [])
        before = self.snapshot(self.notes)
        self.assertIn("solo", self.mem("link", "--apply")[1])
        self.assertEqual(self.snapshot(self.notes), before)

    def test_recently_used_session_is_not_drafted_yet_unless_named(self):
        write_session(self.sessions, self.proj, TALK, "fresh",
                      datetime.now(timezone.utc) - timedelta(hours=1))
        code, out = self.mem("dream", "--dry-run")
        self.assertIn("Nothing to do", out)
        self.assertIn("not drafted yet", out)
        self.assertNotRegex(out, r": [1-9]")
        self.assertIn("notes to draft: 1", self.mem("dream", "--dry-run", "--session", "fresh")[1])

    def test_current_pi_session_skipped_unless_named(self):
        write_session(self.sessions, self.proj, TALK, "live")
        with mock.patch.dict("os.environ", {"PI_SESSION_ID": "live"}):
            self.assertEqual(dream.plan(self.cfg), [])
            self.assertEqual(len(dream.plan(self.cfg, "live")), 1)


class DamagedNoteTests(BatchCase):
    def test_damaged_note_still_prevents_a_duplicate_draft(self):
        write_session(self.sessions, self.proj, TALK, "a")
        write_session(self.sessions, self.home / "other", TALK, "b")
        linked = self.note("2026-12-01 2000 a.md", extra="session_id: a\n")
        unlinked = self.note("2026-12-01 2000 b.md", self.home / "other")
        for n in (linked, unlinked):
            n.write_bytes(n.read_bytes() + b"caf\xe9\n")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(dream.plan(self.cfg), [])


    @unittest.skipIf(os.geteuid() == 0, "root can read everything")
    def test_nothing_is_drafted_while_a_note_cannot_be_read(self):
        write_session(self.sessions, self.proj, TALK, "a")
        note = self.note("2026-12-01 2000 a.md", extra="session_id: a\n")
        note.chmod(0)
        code, out = self.mem("dream", "--dry-run")
        self.assertIn("Nothing to do", out)
        self.assertIn("No notes are drafted", out)


class DreamCommandTests(BatchCase):
    def setUp(self):
        super().setUp()
        self.pair("a")
        self.model = FakeModel()
        patch = mock.patch("pi_memory.runner.ask", self.model)
        patch.start()
        self.addCleanup(patch.stop)

    def test_dry_run_makes_no_calls(self):
        code, out = self.mem("dream", "--dry-run")
        self.assertEqual((code, self.model.calls), (0, []))
        self.assertRegex(out, r"Notes to check: 1,")
        self.assertFalse((self.home / "state").exists())

    def test_no_tty_requires_yes(self):
        with mock.patch("sys.stdin") as stdin:
            stdin.isatty.return_value = False
            self.assertEqual(self.mem("dream")[0], 2)
        self.assertEqual(self.model.calls, [])

    def test_yes_runs_and_apply_by_number(self):
        code, out = self.mem("dream", "--yes")
        self.assertEqual(code, 0)
        self.assertIn("port is 90", out)
        path = next((self.home / "state" / "reports").glob("*.json"))
        code, out = self.mem("apply", str(path), "--only", "1")
        self.assertEqual(code, 0)
        self.assertIn("1", out)
        self.assertEqual(self.mem("dream", "--yes")[0], 0)
        self.assertEqual(self.model.calls, ["read", "judge"])

    def test_unknown_session_is_an_error(self):
        self.assertEqual(self.mem("dream", "--session", "zzz", "--yes")[0], 1)

    def test_notes_whose_session_is_not_found_are_named(self):
        self.note("2026-12-01 2000 orphan.md", extra="session_id: elsewhere\n")
        self.note("2026-12-01 2000 closed.md", extra="session_id: elsewhere\nsuperseded_by: x\n")
        notes.set_status(self.notes / "2026-12-01 2000 closed.md", "superseded")
        code, out = self.mem("dream", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("orphan", out)
        self.assertNotIn("closed", out)
        hint = out[:out.index("Notes to check")]
        self.assertNotRegex(hint, r": [1-9]")  # scripts look for this to see if there is work

    def test_bad_report_path_is_an_error(self):
        self.assertEqual(self.mem("apply", "/nope.json")[0], 1)

    def test_only_with_an_empty_value_applies_nothing(self):
        self.mem("dream", "--yes")
        before = self.snapshot(self.notes)
        path = next((self.home / "state" / "reports").glob("*.json"))
        self.assertEqual(self.mem("apply", str(path), "--only", "")[0], 1)
        self.assertEqual(self.snapshot(self.notes), before)

    def kill_during_b(self):
        self.pair("b")

        def stop(cfg, spec, system, prompt):
            if "in b" in prompt:
                raise KeyboardInterrupt
            return self.model(cfg, spec, system, prompt)

        out = io.StringIO()
        with mock.patch("pi_memory.runner.ask", stop), contextlib.redirect_stdout(out):
            with self.assertRaises(KeyboardInterrupt):
                cli.main(["dream", "--yes"])
        return out.getvalue(), next((self.home / "state" / "reports").glob("*.md"))

    def test_killed_run_has_already_printed_its_report_path(self):
        out, path = self.kill_during_b()
        self.assertIn(str(path), out)
        self.assertIn("Not finished", path.read_text())

    def test_interrupted_report_is_pointed_out_until_a_run_finishes(self):
        _, path = self.kill_during_b()
        self.assertIn(str(path), self.mem("dream", "--dry-run")[1])
        out = self.mem("dream", "--yes")[1]
        self.assertIn(str(path), out)
        self.assertNotIn("Not finished", out.split("# Dream report")[1])
        self.assertNotIn(str(path), self.mem("dream", "--dry-run")[1])

    def test_interrupted_report_is_pointed_out_when_nothing_is_left(self):
        _, path = self.kill_during_b()
        next(self.notes.glob("*b.md")).unlink()
        (self.sessions / "b.jsonl").unlink()
        out = self.mem("dream", "--yes")[1]
        self.assertIn("Nothing to do", out)
        self.assertIn(str(path), out)

    def test_session_too_long_to_draft_is_named_and_not_sent(self):
        self.mem("dream", "--yes")
        calls = len(self.model.calls)
        write_session(self.sessions, self.proj,
                      TALK + [msg("user", "x" * (dream.MAX_WHOLE_CHARS + 1))], "big")
        code, out = self.mem("dream", "--yes")
        self.assertEqual((code, len(self.model.calls)), (0, calls))
        self.assertIn("too long", out)
        self.assertIn("big.jsonl", out)

    def test_broken_file_is_warned_about_once(self):
        (self.notes / "bad.md").write_bytes(b"\xff\n")
        self.assertEqual(self.mem("dream", "--dry-run")[1].count("bad.md"), 1)
