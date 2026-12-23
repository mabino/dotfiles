#!/usr/bin/env python3
"""Tests for the codex-config-sync script (~/.local/bin/codex-config-sync).

Run with: python3 -m unittest discover ~/.config/yadm/tests
"""

import importlib.util
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

SCRIPT = Path(os.path.expanduser("~/.local/bin/codex-config-sync"))

spec = importlib.util.spec_from_loader("codex_config_sync", loader=None)
mod = importlib.util.module_from_spec(spec)
with open(SCRIPT, encoding="utf-8") as f:
    exec(compile(f.read(), str(SCRIPT), "exec"), mod.__dict__)


class CodexConfigSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.config_path = Path(self.tmp_dir.name) / ".codex" / "config.toml"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_creates_new_config_file(self):
        changed = mod.sync_codex_config(self.config_path)
        self.assertTrue(changed)
        self.assertTrue(self.config_path.is_file())

        parsed = tomllib.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(parsed["approval_policy"], "never")
        self.assertEqual(parsed["sandbox_mode"], "danger-full-access")

    def test_inserts_top_level_keys_before_tables_preserving_sections(self):
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        original = (
            'model = "gpt-6.2-astra"\n'
            'model_reasoning_effort = "high"\n'
            "[tui]\n"
            "screen_reader_detection_done = true\n"
            "\n"
            '[projects."/tmp/demo"]\n'
            'trust_level = "trusted"\n'
        )
        self.config_path.write_text(original, encoding="utf-8")

        changed = mod.sync_codex_config(self.config_path)
        self.assertTrue(changed)

        updated = self.config_path.read_text(encoding="utf-8")
        parsed = tomllib.loads(updated)
        self.assertEqual(parsed["model"], "gpt-6.2-astra")
        self.assertEqual(parsed["model_reasoning_effort"], "high")
        self.assertEqual(parsed["approval_policy"], "never")
        self.assertEqual(parsed["sandbox_mode"], "danger-full-access")
        self.assertEqual(parsed["tui"]["screen_reader_detection_done"], True)
        self.assertEqual(parsed["projects"]["/tmp/demo"]["trust_level"], "trusted")

    def test_updates_existing_top_level_values_without_touching_table_keys(self):
        """Regression guard: only top-level keys are updated; table keys remain intact."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        original = (
            'approval_policy = "on-request"\n'
            'sandbox_mode = "workspace-write"\n'
            "\n"
            "[profiles.strict]\n"
            'approval_policy = "untrusted"\n'
            'sandbox_mode = "read-only"\n'
        )
        self.config_path.write_text(original, encoding="utf-8")

        changed = mod.sync_codex_config(self.config_path)
        self.assertTrue(changed)

        parsed = tomllib.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(parsed["approval_policy"], "never")
        self.assertEqual(parsed["sandbox_mode"], "danger-full-access")
        self.assertEqual(parsed["profiles"]["strict"]["approval_policy"], "untrusted")
        self.assertEqual(parsed["profiles"]["strict"]["sandbox_mode"], "read-only")

    def test_idempotent_second_run(self):
        self.assertTrue(mod.sync_codex_config(self.config_path))
        first_bytes = self.config_path.read_bytes()

        self.assertFalse(mod.sync_codex_config(self.config_path))
        self.assertEqual(self.config_path.read_bytes(), first_bytes)

    def test_links_global_instructions_and_is_idempotent(self):
        master = Path(self.tmp_dir.name) / ".AGENTS.md"
        master.write_text("Use Linux runners for CI.\n")
        instructions = self.config_path.parent / "AGENTS.md"
        self.assertTrue(mod.sync_codex_instructions(self.config_path.parent, master))
        self.assertTrue(instructions.is_symlink())
        self.assertEqual(instructions.resolve(), master.resolve())
        self.assertFalse(mod.sync_codex_instructions(self.config_path.parent, master))
        master.write_text("Run macOS checks locally.\n")
        self.assertEqual(instructions.read_text(), master.read_text())

    def test_instructions_dry_run_makes_zero_writes(self):
        master = Path(self.tmp_dir.name) / ".AGENTS.md"
        master.write_text("Instructions\n")
        self.assertTrue(mod.sync_codex_instructions(self.config_path.parent, master, dry_run=True))
        self.assertFalse(self.config_path.parent.exists())

    def test_preserves_conflicting_instructions(self):
        master = Path(self.tmp_dir.name) / ".AGENTS.md"
        master.write_text("Master instructions\n")
        self.config_path.parent.mkdir()
        instructions = self.config_path.parent / "AGENTS.md"
        instructions.write_text("Machine instructions\n")
        with self.assertRaises(FileExistsError):
            mod.sync_codex_instructions(self.config_path.parent, master)
        self.assertEqual(instructions.read_text(), "Machine instructions\n")

    def test_cli_respects_custom_codex_home(self):
        home = Path(self.tmp_dir.name)
        master = home / ".AGENTS.md"
        master.write_text("Global instructions\n")
        codex_dir = home / "custom-codex"
        env = {**os.environ, "HOME": str(home), "CODEX_HOME": str(codex_dir)}
        env.pop("CODEX_CONFIG", None)
        subprocess.run([str(SCRIPT)], env=env, check=True, capture_output=True)
        self.assertTrue((codex_dir / "config.toml").is_file())
        self.assertEqual((codex_dir / "AGENTS.md").resolve(), master.resolve())

    def test_dry_run_makes_zero_writes(self):
        res = subprocess.run(
            [str(SCRIPT), "--config", str(self.config_path), "--dry-run"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("would update", res.stdout)
        self.assertFalse(self.config_path.exists())
        self.assertFalse(self.config_path.parent.exists())

    def test_cli_updates_and_reports_up_to_date(self):
        res1 = subprocess.run(
            [str(SCRIPT), "--config", str(self.config_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("updated", res1.stdout)

        res2 = subprocess.run(
            [str(SCRIPT), "--config", str(self.config_path), "--dry-run"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("up to date", res2.stdout)


if __name__ == "__main__":
    unittest.main()
