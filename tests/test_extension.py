"""Run /handoff in a real Pi against a fake model on this computer. Nothing is sent anywhere.

Skipped unless Pi starts. If `pi` in PATH needs another Node, set PI_TEST_COMMAND, for example
PI_TEST_COMMAND="env PATH=/path/to/node/bin:/usr/bin:/bin /path/to/pi".
"""
import json
import os
import queue
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PI = shlex.split(os.environ.get("PI_TEST_COMMAND", "pi"))
WRITE = ("printf -- '---\\nproject: %%s\\nstatus: active\\nsession_id: %%s\\n---\\nnote\\n' \"$PWD\" "
         "\"$PI_SESSION_ID\" > '%s/2026-12-01 1000 mine.md'")


def starts():
    try:
        return subprocess.run(PI + ["--version"], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def text_of(message):
    content = message.get("content") or ""
    return content if isinstance(content, str) else "\n".join(p.get("text", "") for p in content)


class FakeModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages, server = body["messages"], self.server
        server.seen.append(messages)
        asked = any(m["role"] == "user" and "# Handoff to Obsidian" in text_of(m) for m in messages)
        if asked and server.write and messages[-1]["role"] == "user":
            delta = {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {
                "name": "bash", "arguments": json.dumps({"command": server.write})}}]}
            reason = "tool_calls"
        else:
            delta, reason = {"content": "done"}, "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for d, r in ((dict(delta, role="assistant"), None), ({}, reason)):
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m",
                     "choices": [{"index": 0, "delta": d, "finish_reason": r}]}
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


@unittest.skipUnless(starts(), "Pi does not start here")
class HandoffCommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.agent, self.notes, self.proj = home / "agent", home / "no tes", home / "proj"
        tools = home / "tools"
        for d in (self.agent / "sessions", self.notes, self.proj, tools):
            d.mkdir(parents=True)
        (tools / "python3").symlink_to(os.path.realpath(sys.executable))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
        self.server.daemon_threads = True
        self.server.seen, self.server.write = [], WRITE % self.notes
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        (self.agent / "models.json").write_text(json.dumps({"providers": {"fake": {
            "baseUrl": "http://127.0.0.1:%d/v1" % self.server.server_port, "api": "openai-completions",
            "apiKey": "none", "models": [{"id": "m"}]}}}))
        env = {"HOME": str(home), "PATH": "%s:%s" % (tools, os.environ["PATH"]),
               "PI_CODING_AGENT_DIR": str(self.agent), "XDG_CONFIG_HOME": str(home / "conf"),
               "XDG_STATE_HOME": str(home / "state"), "PI_OFFLINE": "1"}
        r = subprocess.run(["sh", str(ROOT / "install.sh"), "--notes", str(self.notes), "--runner", "pi",
                            "--reader", "fake/m", "--judge", "fake/m", "--bin", str(tools),
                            "--pi-command", shlex.join(PI)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Written by a session running in parallel, with a later name: the wrong note to pick up.
        (self.notes / "2026-12-31 2359 other.md").write_text(
            "---\nproject: %s\nstatus: active\nsession_id: other\n---\nx\n" % self.proj)
        self.pi = subprocess.Popen(PI + ["--mode", "rpc", "--model", "fake/m"], env=env, cwd=str(self.proj),
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True)
        self.addCleanup(self.stop)
        self.events = queue.Queue()
        threading.Thread(target=self.read, args=(self.pi.stdout,), daemon=True).start()

    def read(self, stream):
        for line in stream:
            self.events.put(json.loads(line))

    def stop(self):
        self.pi.stdin.close()
        try:
            self.pi.wait(10)
        except subprocess.TimeoutExpired:
            self.pi.kill()
            self.pi.wait()
        self.pi.stdout.close()

    def send(self, message):
        self.pi.stdin.write(json.dumps({"type": "prompt", "message": message}) + "\n")
        self.pi.stdin.flush()

    def until(self, wanted):
        end, seen = time.monotonic() + 60, []
        while time.monotonic() < end:
            try:
                seen.append(self.events.get(timeout=1))
            except queue.Empty:
                continue
            if wanted(seen[-1]):
                return seen[-1]
        self.fail("Did not happen. Last events: %s" % str(seen[-8:])[:3000])

    def heads(self):
        return [json.loads(p.read_text().splitlines()[0]) for p in self.agent.glob("sessions/**/*.jsonl")]

    def test_new_session_continues_from_the_note_this_session_wrote(self):
        self.send("/handoff do the tests")
        mine = str(self.notes / "2026-12-01 1000 mine.md")
        self.until(lambda e: e.get("type") == "message_start" and e["message"]["role"] == "user"
                   and mine in text_of(e["message"]))
        self.until(lambda e: e["type"] == "agent_settled")
        first, last = self.server.seen[0], self.server.seen[-1]
        self.assertTrue(any("do the tests" in text_of(m) for m in first))
        said = [text_of(m) for m in last if m["role"] == "user"]
        self.assertTrue(any(mine in s for s in said), said)
        self.assertTrue(any("mem notes" in s and "wiki" in s for s in said), said)
        self.assertTrue(any("check" in s and "still true" in s for s in said), said)
        self.assertFalse(any("# Handoff to Obsidian" in s or "other.md" in s for s in said), said)
        children = [h for h in self.heads() if h.get("parentSession")]
        self.assertEqual(len(children), 1)
        parent = Path(children[0]["parentSession"])
        self.assertTrue(any(str(parent) in s for s in said), said)
        self.assertIn("session_id: %s\n" % json.loads(parent.read_text().splitlines()[0])["id"],
                      Path(mine).read_text())

    def test_stays_in_the_session_when_no_note_was_saved(self):
        self.server.write = None
        self.send("/handoff")
        e = self.until(lambda e: e.get("method") == "notify" and "note" in e.get("message", ""))
        self.assertEqual(e["notifyType"], "error")
        self.assertFalse([h for h in self.heads() if h.get("parentSession")])


if __name__ == "__main__":
    unittest.main()
