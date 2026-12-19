import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pi_memory import runner
from pi_memory.config import Config, ModelSpec

FAKE = """#!%s
import json, os, sys, time
log = %r
with open(log, "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "files": os.listdir(".")}) + "\\n")
replies = json.load(open(%r))
n = sum(1 for _ in open(log)) - 1
r = replies[min(n, len(replies) - 1)]
time.sleep(r.get("sleep", 0))
sys.stdout.write(r.get("out", ""))
sys.stderr.write(r.get("err", ""))
sys.exit(r.get("code", 0))
"""


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.log, self.replies, self.exe = d / "log", d / "replies", d / "fake"
        self.exe.write_text(FAKE % (sys.executable, str(self.log), str(self.replies)))
        self.exe.chmod(self.exe.stat().st_mode | stat.S_IXUSR)

    def ask(self, kind, *replies):
        self.replies.write_text(json.dumps(replies))
        cfg = Config(None, None, None, kind, [str(self.exe)], [str(self.exe)],
                     None, None, 15000, 10)
        return runner.ask(cfg, ModelSpec("m1", "high"), "SYS", "PROMPT")

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    @staticmethod
    def claude(text, **kw):
        return {"out": json.dumps({"result": text, "is_error": False, **kw})}

    def test_claude_argv_and_stdin(self):
        self.assertEqual(self.ask("claude", self.claude('[{"a":1}]')), [{"a": 1}])
        c = self.calls()[0]
        self.assertEqual(c["argv"], ["-p", "--safe-mode", "--tools", "", "--no-session-persistence",
                                     "--model", "m1", "--effort", "high", "--output-format", "json",
                                     "--system-prompt", "SYS"])
        self.assertEqual((c["stdin"], c["files"]), ("PROMPT", []))

    def test_pi_argv_and_stdin(self):
        self.assertEqual(self.ask("pi", {"out": '[{"a":1}]\n'}), [{"a": 1}])
        c = self.calls()[0]
        self.assertEqual(c["argv"], ["-p", "--no-session", "--no-tools", "--no-mcp", "--no-extensions",
                                     "--no-skills", "--no-context-files", "--model", "m1",
                                     "--thinking", "high", "--system-prompt", "SYS"])
        self.assertEqual(c["stdin"], "PROMPT")

    def test_json_array_inside_fences(self):
        self.assertEqual(self.ask("pi", {"out": 'Here:\n```json\n[{"a":1}]\n```'}), [{"a": 1}])

    def test_empty_array(self):
        self.assertEqual(self.ask("pi", {"out": "[]"}), [])

    def test_retry_once(self):
        self.assertEqual(self.ask("pi", {"out": "oops"}, {"out": '[{"a":1}]'}), [{"a": 1}])
        self.assertEqual(len(self.calls()), 2)

    def test_bad_twice_fails(self):
        with self.assertRaises(runner.ModelError):
            self.ask("pi", {"out": '["not an object"]'})
        self.assertEqual(len(self.calls()), 2)

    def test_process_failure_not_retried(self):
        with self.assertRaisesRegex(runner.ModelError, "limit reached"):
            self.ask("pi", {"code": 1, "err": "limit reached"})
        self.assertEqual(len(self.calls()), 1)

    def test_claude_is_error_not_retried(self):
        with self.assertRaisesRegex(runner.ModelError, "usage limit"):
            self.ask("claude", self.claude("usage limit", is_error=True))
        self.assertEqual(len(self.calls()), 1)

    def test_timeout_not_retried(self):
        with mock.patch.object(runner, "TIMEOUT", 0.5):
            with self.assertRaises(runner.ModelError):
                self.ask("pi", {"sleep": 5, "out": "[]"})

    def test_missing_program(self):
        os.unlink(self.exe)
        with self.assertRaises(runner.ModelError):
            self.ask("pi", {"out": "[]"})

    def test_single_object_is_wrapped_even_with_an_inner_array(self):
        obj = {"note_text": "x", "refs": []}
        for out in (json.dumps(obj), "Here:\n```json\n%s\n```" % json.dumps(obj)):
            with self.subTest(out=out):
                self.assertEqual(self.ask("pi", {"out": out}), [obj])


if __name__ == "__main__":
    unittest.main()
