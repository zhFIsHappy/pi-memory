"""The only place that calls a model. Tools are always off; the prompt goes in on stdin."""
import json
import subprocess
import tempfile
from typing import List

from .config import Config, ModelSpec

TIMEOUT = 600


class ModelError(Exception):
    pass


class _BadOutput(Exception):
    pass


def _claude_args(cfg: Config, spec: ModelSpec, system: str) -> List[str]:
    return cfg.claude_command + [
        "-p", "--safe-mode", "--tools", "", "--no-session-persistence",
        "--model", spec.model, "--effort", spec.thinking,
        "--output-format", "json", "--system-prompt", system]


def _pi_args(cfg: Config, spec: ModelSpec, system: str) -> List[str]:
    return cfg.pi_command + [
        "-p", "--no-session", "--no-tools", "--no-mcp", "--no-extensions", "--no-skills",
        "--no-context-files", "--model", spec.model, "--thinking", spec.thinking,
        "--system-prompt", system]


def _run(args: List[str], prompt: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as empty:
        try:
            return subprocess.run(args, input=prompt, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  cwd=empty, timeout=TIMEOUT, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            raise ModelError("The model did not answer within %s seconds" % TIMEOUT)
        except OSError as e:
            raise ModelError("Cannot start %s: %s" % (args[0], e))


def _reply(cfg: Config, spec: ModelSpec, system: str, prompt: str) -> str:
    if cfg.runner == "pi":
        done = _run(_pi_args(cfg, spec, system), prompt)
        text = done.stdout
    else:
        done = _run(_claude_args(cfg, spec, system), prompt)
        try:
            data = json.loads(done.stdout)
            text = data.get("result") or ""
            if data.get("is_error"):
                raise ModelError("Model call failed: %s" % text[:300])
        except (ValueError, AttributeError):
            text = done.stdout
    if done.returncode:
        raise ModelError("Model call failed: %s" % (done.stderr.strip() or text.strip())[:300])
    return text


def _parse(text: str) -> List[dict]:
    try:
        items = json.loads(text)
    except ValueError:
        # Prose or a code fence around the JSON: the first bracket tells which kind it is.
        start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=0)
        end = text.rfind("]" if text[start:start + 1] == "[" else "}")
        try:
            items = json.loads(text[start:end + 1])
        except ValueError:
            raise _BadOutput(text)
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise _BadOutput(text)
    return items


def ask(cfg: Config, spec: ModelSpec, system: str, prompt: str) -> List[dict]:
    """Return the JSON array of objects the model produced. Malformed output is retried once."""
    for attempt in range(2):
        try:
            return _parse(_reply(cfg, spec, system, prompt))
        except _BadOutput as e:
            bad = str(e)
    raise ModelError("The model returned invalid JSON twice: %s" % bad[:200])
