import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE = "When continuing earlier work, run `mem notes` first to see this project's notes; use `mem search` when you need the original details."


class InstallTests(unittest.TestCase):
    """Every folder has an unusual name, so a built-in guess would fail."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "ho me"
        self.agent, self.bin = self.home / "odd/agent", self.home / "tools"
        self.notes = self.home / "My Vault/deep/Notes"
        for d in (self.agent / "sessions", self.bin, self.notes, self.home / "My Vault/.obsidian"):
            d.mkdir(parents=True)
        self.config = self.home / "conf/pi-memory/config.json"
        self.env = {"HOME": str(self.home), "PATH": "%s:/usr/bin:/bin" % self.bin,
                    "PI_CODING_AGENT_DIR": str(self.agent), "XDG_CONFIG_HOME": str(self.home / "conf"),
                    "XDG_STATE_HOME": str(self.home / "st")}
        py = self.bin / "python3"
        py.symlink_to(os.path.realpath(os.sys.executable))
        self.program("claude")
        self.args = ["--notes", str(self.notes), "--runner", "claude"]

    def program(self, name, folder=None):
        path = (folder or self.bin) / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return path

    def install(self, *args, **env):
        e = {k: v for k, v in {**self.env, **env}.items() if v is not None}
        return subprocess.run(["sh", str(ROOT / "install.sh")] + list(args), capture_output=True,
                              text=True, env=e, stdin=subprocess.DEVNULL, cwd=str(self.home))

    def saved(self):
        return json.loads(self.config.read_text())

    def files(self):
        return sorted(str(p) for p in self.home.rglob("*"))

    def refuse(self, text, *args, **env):
        before = self.files()
        r = self.install(*args, **env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.files(), before)

    def test_everything_goes_where_this_machine_says(self):
        r = self.install(*self.args)
        self.assertEqual(r.returncode, 0, r.stderr)
        c = self.saved()
        self.assertEqual((c["notes_dir"], c["sessions_dir"], c["wiki_dir"], c["state_dir"], c["runner"]), (
            str(self.notes), str(self.agent / "sessions"), str(self.home / "My Vault/Wiki"),
            str(self.home / "st/pi-memory"), "claude"))
        self.assertEqual((self.bin / "mem").resolve(), ROOT / "bin/mem")
        for s in ("handoff", "pickup", "dream"):
            self.assertEqual((self.agent / "skills" / s).resolve(), ROOT / "skills" / s)
        self.assertEqual((self.agent / "extensions/pi-memory-handoff.ts").resolve(), ROOT / "extensions/handoff.ts")
        self.assertIn(LINE, (self.agent / "AGENTS.md").read_text())
        self.assertFalse((self.home / ".pi").exists() or (self.home / ".local").exists()
                         or (self.home / ".agents").exists() or (self.home / ".config").exists())
        r = subprocess.run(["mem", "config", "notes_dir"], capture_output=True, text=True, env=self.env)
        self.assertEqual((r.returncode, r.stdout), (0, str(self.notes) + "\n"), r.stderr)

    def test_options_override_everything(self):
        for d in ("s", "b", "k"):
            (self.home / d).mkdir()
        r = self.install(*self.args, "--sessions", "s", "--bin", "b", "--skills", "k", "--wiki", "w", "--state", "z")
        self.assertEqual(r.returncode, 0, r.stderr)
        c = self.saved()
        self.assertEqual((c["sessions_dir"], c["wiki_dir"], c["state_dir"]),
                         tuple(str(self.home / d) for d in "swz"))
        self.assertTrue((self.home / "b/mem").is_symlink() and (self.home / "k/dream").is_symlink())

    def test_sessions_folder_from_pi_environment_then_settings(self):
        for d in ("one", "two"):
            (self.home / d).mkdir()
        (self.agent / "settings.json").write_text(json.dumps({"sessionDir": "~/two"}))
        self.assertIn(str(self.home / "two"), self.install("--dry-run", *self.args).stdout)
        out = self.install("--dry-run", *self.args, PI_CODING_AGENT_SESSION_DIR=str(self.home / "one")).stdout
        self.assertIn(str(self.home / "one"), out)
        self.assertNotIn(str(self.home / "two"), out)

    def test_unknown_locations_are_asked_for_not_guessed(self):
        self.refuse("--notes", "--runner", "claude")
        self.refuse("--notes", "--notes", str(self.home / "typo"), "--runner", "claude")
        self.refuse("--runner", "--notes", str(self.notes))
        self.refuse("--agent-dir", *self.args, PI_CODING_AGENT_DIR=None)
        self.refuse("--sessions", *self.args, "--sessions", "typo")
        self.refuse("--bin", *self.args, PATH="/usr/bin:/bin")

    def test_known_vaults_are_offered_as_a_hint(self):
        app = self.home / "Library/Application Support/obsidian"
        app.mkdir(parents=True)
        (app / "obsidian.json").write_text(json.dumps({"vaults": {"x": {"path": "/some/Vault"}}}))
        self.refuse("/some/Vault", "--runner", "claude")

    def test_notes_outside_a_vault_leave_the_wiki_unset(self):
        plain = self.home / "plain"
        plain.mkdir()
        r = self.install("--notes", str(plain), "--runner", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("wiki_dir", self.saved())
        self.assertIn("--wiki", r.stdout)

    def test_pi_runner_needs_model_names_and_finds_pi(self):
        args = ["--notes", str(self.notes), "--runner", "pi"]
        self.refuse("--reader", *args)
        args += ["--reader", "corp/small", "--judge", "corp/big"]
        self.refuse("--pi-command", *args)
        (self.agent / "bin").mkdir()
        pi = self.program("pi", self.agent / "bin")
        r = self.install(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        c = self.saved()
        self.assertEqual((c["reader"]["model"], c["judge"]["model"], c["pi_command"]),
                         ("corp/small", "corp/big", [str(pi)]))

    def test_pi_command_can_be_given_with_arguments(self):
        r = self.install("--notes", str(self.notes), "--runner", "pi", "--reader", "a/b", "--judge", "a/c",
                         "--pi-command", "env 'X=a b' claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.saved()["pi_command"], ["env", "X=a b", "claude"])

    def test_second_run_keeps_the_config_and_needs_no_options(self):
        self.install(*self.args)
        before = self.config.read_bytes()
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual((self.agent / "AGENTS.md").read_text().count(LINE), 1)

    def test_existing_skill_is_not_overwritten(self):
        mine = self.agent / "skills/handoff"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("old")
        r = self.install(*self.args)
        self.assertEqual(r.returncode, 1)
        self.assertIn(str(mine), r.stderr)
        self.assertEqual((mine / "SKILL.md").read_text(), "old")
        self.assertEqual(os.listdir(mine), ["SKILL.md"])
        self.assertTrue((self.agent / "skills/dream").is_symlink())

    def test_same_skill_in_the_other_folder_pi_reads_is_not_doubled(self):
        mine = self.home / ".agents/skills/handoff"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("old")
        r = self.install(*self.args)
        self.assertEqual(r.returncode, 1)
        self.assertIn(str(mine), r.stderr)
        self.assertFalse(os.path.lexists(self.agent / "skills/handoff"))
        self.assertTrue((self.agent / "skills/dream").is_symlink())

    def test_guide_goes_into_the_instructions_file_pi_reads(self):
        (self.agent / "CLAUDE.md").write_text("my rules")
        self.install(*self.args)
        text = (self.agent / "CLAUDE.md").read_text()
        self.assertTrue(text.startswith("my rules\n"))
        self.assertIn(LINE, text)
        self.assertFalse((self.agent / "AGENTS.md").exists())

    def test_dry_run_changes_nothing(self):
        before = self.files()
        r = self.install("--dry-run", *self.args)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.files(), before)
        for text in ("AGENTS.md", str(self.config), str(self.bin / "mem")):
            self.assertIn(text, r.stdout)


if __name__ == "__main__":
    unittest.main()
