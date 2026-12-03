import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import run_release as release


class ReleaseWrapperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/"notes.jsonl").write_text('{"row_id":"toy","text":"No fever."}\n')
        (self.root/"model.zip").touch()
        (self.root/"cdb").mkdir()
        self.cfg = dict(notes=["notes.jsonl"], modelpack="model.zip", cdb_path="cdb", output_root="output")
        self.path = self.root/"config.json"

    def config(self):
        self.path.write_text(json.dumps(self.cfg))
        return release.read_config(self.path)

    def test_defaults_are_fixed_and_paths_are_config_relative(self):
        cfg = self.config()
        self.assertEqual(cfg["notes"], [str(self.root/"notes.jsonl")])
        self.assertEqual(cfg["workers"], 0)
        command = release.command_for(cfg)
        self.assertEqual(command[command.index("--context-policy")+1], "legacy")
        self.assertEqual(command[command.index("--measurement-policy")+1], "legacy")
        self.assertEqual(command[command.index("--long-note-mode")+1], "truncate")
        self.assertNotIn("--allow-no-slurm", command)
        self.assertNotIn("adapt", " ".join(command))

    def test_unknown_configuration_is_not_silently_ignored(self):
        self.cfg["llm"] = True
        with self.assertRaises(ValueError): self.config()

    def test_duplicate_note_files_are_rejected(self):
        self.cfg["notes"] *= 2
        with self.assertRaises(ValueError): self.config()

    def test_private_output_cannot_be_inside_repository(self):
        self.cfg["output_root"] = str(release.ROOT/"outputs/test")
        with self.assertRaises(ValueError): self.config()

    def test_invalid_types_and_modes_are_rejected(self):
        for field, value in (("workers", True), ("max_notes", -1), ("long_note_mode", "auto")):
            original = self.cfg.copy()
            self.cfg[field] = value
            with self.assertRaises(ValueError): self.config()
            self.cfg = original

    def test_workers_respect_allocation(self):
        self.cfg["workers"] = 8
        with patch.dict(os.environ, {"SLURM_CPUS_PER_TASK":"4"}):
            with self.assertRaises(ValueError): self.config()

    def test_check_config_never_launches_processing(self):
        self.config()
        with patch.object(release.subprocess, "run", side_effect=AssertionError("Must not launch")):
            self.assertEqual(release.main(["--config", str(self.path), "--check-config"]), 0)
        self.assertFalse((self.root/"output").exists())

    def test_compute_allocation_is_required(self):
        self.config()
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(release.main(["--config", str(self.path)]), 2)

    def test_chunking_is_explicit_not_a_hidden_default(self):
        self.cfg["long_note_mode"] = "chunk"
        command = release.command_for(self.config())
        self.assertEqual(command[command.index("--long-note-mode")+1], "chunk")

    def test_dry_run_has_a_manifest_and_cannot_overwrite(self):
        self.config()
        with patch.dict(os.environ, {"SLURM_JOB_ID":"release-test", "SLURM_CPUS_PER_TASK":"1"}), \
             patch.object(release.socket, "gethostname", return_value="compute-test"):
            self.assertEqual(release.main(["--config", str(self.path), "--dry-run"]), 0)
            manifest = json.loads((self.root/"output/release_run.json").read_text())
            self.assertEqual(manifest["status"], "dry_run_complete")
            self.assertFalse(manifest["external_llm_calls"])
            self.assertEqual((self.root/"output/release_run.json").stat().st_mode & 0o777, 0o600)
            self.assertEqual(release.main(["--config", str(self.path), "--dry-run"]), 2)


if __name__ == "__main__": unittest.main()
