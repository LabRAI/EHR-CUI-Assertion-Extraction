#!/usr/bin/env python3
"""One-config fixed CPU handoff. No model-driven parameter updates."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {"notes", "modelpack", "cdb_path", "output_root"}
OPTIONAL = {"workers", "max_notes", "long_note_mode"}


def path_value(value, base, label):
    if not isinstance(value, str) or not value.strip() or "<" in value:
        raise ValueError(label + " must be a local path")
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def read_config(path):
    path = path.expanduser().resolve()
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not REQUIRED <= config.keys() or config.keys() - REQUIRED - OPTIONAL:
        raise ValueError("Config requires notes, modelpack, cdb_path, output_root; optional: workers, max_notes, long_note_mode")
    if not isinstance(config["notes"], list) or not config["notes"]:
        raise ValueError("notes must be a nonempty list of JSONL/JSONL.GZ paths")
    notes = [path_value(v, path.parent, "notes") for v in config["notes"]]
    if len(notes) != len(set(notes)):
        raise ValueError("Duplicate note files would repeat extraction; remove duplicate paths")
    for note in notes:
        if not note.is_file() or not str(note).endswith((".jsonl", ".jsonl.gz")):
            raise ValueError("Missing or unsupported notes file: " + str(note))
    config["notes"] = [str(v) for v in notes]
    for field in ("modelpack", "cdb_path", "output_root"):
        config[field] = str(path_value(config[field], path.parent, field))
    modelpack = Path(config["modelpack"])
    if not modelpack.is_file() or modelpack.suffix.lower() != ".zip":
        raise ValueError("modelpack must be an existing, compatible MedCAT ZIP")
    if not Path(config["cdb_path"]).exists():
        raise ValueError("cdb_path does not exist; use the CDB belonging to this modelpack")
    output = Path(config["output_root"])
    if output == ROOT or ROOT in output.parents:
        raise ValueError("output_root must be outside the repository to keep clinical outputs private")
    if output.exists() and not output.is_dir():
        raise ValueError("output_root exists but is not a directory")
    for key in ("workers", "max_notes"):
        value = config.setdefault(key, 0)
        if type(value) is not int or value < 0:
            raise ValueError(key + " must be a nonnegative integer")
    mode = config.setdefault("long_note_mode", "truncate")
    if mode not in ("truncate", "chunk"):
        raise ValueError("long_note_mode must be truncate or chunk")
    allocated = os.environ.get("SLURM_CPUS_PER_TASK")
    if allocated and config["workers"] > int(allocated):
        raise ValueError("workers exceeds SLURM_CPUS_PER_TASK")
    return config


def command_for(config, dry_run=False):
    command = [sys.executable, str(ROOT / "scripts/run_final_extraction.py")]
    for path in config["notes"]:
        command += ["--notes-jsonl-gz", path]
    command += ["--modelpack", config["modelpack"], "--cdb-path", config["cdb_path"],
        "--filter-policy", str(ROOT / "configs/linker_filter_policy.example.json"),
        "--output-root", config["output_root"], "--variant-name", "final",
        "--workers", str(config["workers"]), "--notes-per-task", "0",
        "--max-notes", str(config["max_notes"]), "--max-note-chars", "7000",
        "--long-note-mode", config["long_note_mode"], "--chunk-overlap-chars", "1000",
        "--context-policy", "legacy", "--measurement-policy", "legacy",
        "--medcat-batch-size", "-1", "--medcat-batch-size-chars", "1000000"]
    if dry_run:
        command.append("--dry-run")
    return command


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--check-config", action="store_true", help="Check local paths/settings only; do not load notes or models")
    parser.add_argument("--dry-run", action="store_true", help="Prepare commands inside a compute allocation without loading the model")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        config = read_config(args.config)
        if args.check_config:
            print("Configuration and local paths OK. Model compatibility is checked when the model loads.")
            return 0
        if not os.environ.get("SLURM_JOB_ID") or "login" in socket.gethostname().lower():
            raise ValueError("Run through SLURM on a compute node, never on a login node")
        output = Path(config["output_root"])
        manifest_path = output / "release_run.json"
        if manifest_path.exists() or (output / "variant_final").exists() or (output / "final.run_manifest.json").exists():
            raise ValueError("This output directory already contains a run; choose a fresh output_root")
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        output.chmod(0o700)
        release = json.loads((ROOT / "RELEASE.json").read_text())
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
        command = command_for(config, args.dry_run)
        manifest = dict(release=release, commit=revision.stdout.strip() if revision.returncode == 0 else None,
            effective_config=config, command=command, slurm_job_id=os.environ["SLURM_JOB_ID"],
            hostname=socket.gethostname(), dry_run=args.dry_run, status="running", external_llm_calls=False)
        manifest_path.write_text(json.dumps(manifest, indent=2)+"\n")
        manifest_path.chmod(0o600)
        if config["long_note_mode"] == "truncate":
            print("NOTICE: compatibility profile links only the first 7,000 characters per note. See HANDOFF.md.", flush=True)
        else:
            print("NOTICE: full-note chunking is opt-in; outputs/runtime differ from the compatibility profile.", flush=True)
        env = dict(os.environ)
        env.setdefault("PYTHONHASHSEED", "20260610")
        result = subprocess.run(command, env=env, check=False)
        manifest.update(status="dry_run_complete" if args.dry_run and result.returncode == 0 else
                        "complete" if result.returncode == 0 else "failed", returncode=result.returncode)
        manifest_path.write_text(json.dumps(manifest, indent=2)+"\n")
        return result.returncode
    except (OSError, ValueError) as error:
        print("ERROR: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
