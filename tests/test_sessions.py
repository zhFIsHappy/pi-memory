import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pi_memory import config, sessions
from tests.helpers import msg, write_session


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def load(self, entries):
        return sessions.load_session(write_session(self.dir, "/p", entries))

    def test_active_branch_only(self):
        s = self.load([msg("user", "A", id="a"), msg("assistant", "B", id="b"),
                       msg("user", "C", parent="a", id="c")])
        self.assertEqual([m.text for m in s.messages], ["A", "C"])

    def test_branch_walks_through_other_entry_types(self):
        p = write_session(self.dir, "/p", [msg("user", "A", id="a")])
        with open(p, "a") as f:
            f.write(json.dumps({"type": "model_change", "id": "m", "parentId": "a"}) + "\n")
        self.assertEqual([m.text for m in sessions.load_session(p).messages], ["A"])

    def test_line_numbers_are_file_lines(self):
        s = self.load([msg("user", "A"), msg("assistant", "B")])
        self.assertEqual([m.line for m in s.messages], [2, 3])

    def test_text_only(self):
        s = self.load([
            msg("system", "SYS"),
            msg("user", "plain", raw=True),
            msg("assistant", [{"type": "thinking", "thinking": "hmm"},
                              {"type": "text", "text": "hi"},
                              {"type": "toolCall", "name": "bash"}]),
        ])
        self.assertEqual([(m.role, m.text) for m in s.messages],
                         [("user", "plain"), ("assistant", "hi")])

    def test_error_tool_results_truncated(self):
        s = self.load([msg("toolResult", "x" * 900, isError=True),
                       msg("toolResult", "fine", isError=False)])
        self.assertEqual([(m.role, m.text) for m in s.messages], [("toolError", "x" * 500)])

    def test_half_written_last_line_ignored(self):
        p = write_session(self.dir, "/p", [msg("user", "A")])
        with open(p, "a") as f:
            f.write('{"type":"mess')
        self.assertEqual([m.text for m in sessions.load_session(p).messages], ["A"])

    def test_metadata_and_aware_times(self):
        s = self.load([msg("user", "A"), msg("assistant", "B")])
        self.assertEqual((s.id, s.cwd), ("s1", "/p"))
        self.assertEqual((s.end - s.start).total_seconds(), 60)
        self.assertIsNotNone(s.start.tzinfo)

    def test_iter_is_recursive_and_skips_foreign_files(self):
        write_session(self.dir / "x" / "y", "/p", [msg("user", "A")], sid="deep")
        (self.dir / "other.jsonl").write_text('{"type":"user"}\n')
        (self.dir / "empty.jsonl").write_text("")
        self.assertEqual([s.id for s in sessions.iter_sessions(self.dir)], ["deep"])
        self.assertEqual(sessions.find_session(self.dir, "deep").name, "deep.jsonl")
        self.assertIsNone(sessions.find_session(self.dir, "nope"))

    def test_render_format(self):
        s = self.load([msg("user", "A")])
        self.assertEqual(sessions.render(s.messages), "[L2 user 2026-12-01T20:01]\nA\n\n")

    def test_chunk_keeps_fitting_messages_whole(self):
        ms = self.load([msg("user", "a"), msg("assistant", "b"), msg("user", "c")]).messages
        parts = sessions.chunk(ms, 80)
        self.assertEqual("".join(parts), sessions.render(ms))
        self.assertEqual(len(parts), 2)

    def test_chunk_splits_oversized_message_and_repeats_its_header(self):
        text = "".join("line %d\n" % i for i in range(60)) + "z" * 300
        ms = self.load([msg("user", "a"), msg("assistant", text), msg("user", "c")]).messages
        parts = sessions.chunk(ms, 100)
        self.assertTrue(all(len(p) <= 100 for p in parts), [len(p) for p in parts])
        header = "[L3 assistant 2026-12-01T20:02]\n"
        bodies = [p[len(header):-2] for p in parts if p.startswith(header)]
        self.assertEqual("".join(bodies), text)
        self.assertTrue(bodies[0].endswith("\n"))

    def test_start_is_first_message_not_header(self):
        s = self.load([msg("user", "A"), msg("assistant", "B")])
        self.assertEqual(s.start, s.messages[0].ts)

    def edit_header(self, path, **changes):
        lines = path.read_text().split("\n")
        head = json.loads(lines[0])
        for key, value in changes.items():
            head.pop(key) if value is None else head.update({key: value})
        path.write_text("\n".join([json.dumps(head)] + lines[1:]))

    def test_broken_session_is_skipped_with_a_warning(self):
        write_session(self.dir, "/p", [msg("user", "A")], sid="good")
        for sid, ts in (("missing", None), ("garbage", "yesterday"), ("number", 5)):
            self.edit_header(write_session(self.dir, "/p", [msg("user", "A")], sid=sid), timestamp=ts)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual([s.id for s in sessions.iter_sessions(self.dir)], ["good"])
        for sid in ("missing", "garbage", "number"):
            self.assertIn("%s.jsonl" % sid, err.getvalue())


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.json"
        example = Path(__file__).resolve().parent.parent / "config.example.json"
        self.data = json.loads(example.read_text(encoding="utf-8"))

    def test_example_loads_with_spec_values_and_expands_home(self):
        self.data.update(pi_command=["env", "~/bin/pi"], sessions_dir="~/x")
        self.path.write_text(json.dumps(self.data))
        with mock.patch.dict(os.environ, {"HOME": "/h", "MEM_CONFIG": str(self.path)}):
            c = config.load_config()
        self.assertEqual(c.sessions_dir, Path("/h/x"))
        self.assertEqual(c.pi_command, ["env", "/h/bin/pi"])
        self.assertEqual((c.reader.model, c.reader.thinking), ("claude-haiku-5-5", "high"))
        self.assertEqual((c.judge.model, c.judge.thinking), ("claude-sonnet-5-5", "high"))
        self.assertEqual((c.chunk_chars, c.audit_every, c.runner), (15000, 10, "claude"))

    def test_config_missing_key_named(self):
        del self.data["notes_dir"]
        self.path.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(config.ConfigError, "notes_dir"):
            config.load_config(self.path)

    def test_missing_file_and_bad_runner(self):
        with self.assertRaisesRegex(config.ConfigError, "config.json"):
            config.load_config(self.path)
        self.data["runner"] = "gpt"
        self.path.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(config.ConfigError, "runner"):
            config.load_config(self.path)

    def test_tiny_chunk_size_rejected(self):
        self.data["chunk_chars"] = 0
        self.path.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(config.ConfigError, "chunk_chars"):
            config.load_config(self.path)


if __name__ == "__main__":
    unittest.main()
