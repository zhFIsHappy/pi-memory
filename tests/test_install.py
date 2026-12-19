import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE = "When continuing earlier work, run `mem notes` first to see this project's notes; use `mem search` when you need the original details."


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.agents = self.home / ".pi/agent/AGENTS.md"
        self.skills = self.home / ".agents/skills"

    def install(self, *args):
        return subprocess.run(["sh", str(ROOT / "install.sh")] + list(args), capture_output=True,
                              text=True, env={**os.environ, "HOME": str(self.home)})

    def test_fresh_install(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.home / ".config/pi-memory/config.json").read_text(),
                         (ROOT / "config.example.json").read_text())
        self.assertEqual((self.home / ".local/bin/mem").resolve(), ROOT / "bin/mem")
        for s in ("handoff", "dream"):
            self.assertEqual((self.skills / s).resolve(), ROOT / "skills" / s)
        self.assertIn(LINE, self.agents.read_text())

    def test_idempotent(self):
        self.install()
        config = self.home / ".config/pi-memory/config.json"
        config.write_text("mine")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(config.read_text(), "mine")
        self.assertEqual(self.agents.read_text().count(LINE), 1)

    def test_existing_handoff_skill_not_overwritten(self):
        (self.skills / "handoff").mkdir(parents=True)
        (self.skills / "handoff/SKILL.md").write_text("old")
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn("handoff", r.stderr)
        self.assertEqual((self.skills / "handoff/SKILL.md").read_text(), "old")
        self.assertEqual(os.listdir(self.skills / "handoff"), ["SKILL.md"])
        self.assertTrue((self.skills / "dream").is_symlink())

    def test_existing_agents_md_preserved(self):
        self.agents.parent.mkdir(parents=True)
        self.agents.write_text("my rules")
        self.install()
        self.assertTrue(self.agents.read_text().startswith("my rules\n"))
        self.assertIn(LINE, self.agents.read_text())

    def test_dry_run_changes_nothing(self):
        r = self.install("--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertIn("AGENTS.md", r.stdout)


if __name__ == "__main__":
    unittest.main()
