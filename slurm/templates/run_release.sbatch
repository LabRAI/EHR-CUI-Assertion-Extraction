#!/bin/bash
#SBATCH --job-name=ehr_extract
#SBATCH --cpus-per-task=4
#SBATCH --mem=68G
#SBATCH --time=24:00:00
#SBATCH --output=ehr_extract_%j.out
#SBATCH --error=ehr_extract_%j.err
set -euo pipefail
umask 077
test -n "$SLURM_JOB_ID"
case "$(hostname)" in *login*) echo "Refusing login-node execution" >&2; exit 2;; esac
if [[ ! -v PROJECT_DIR ]]; then PROJECT_DIR="$SLURM_SUBMIT_DIR"; fi
cd "$PROJECT_DIR"
if [[ ! -v EHR_CONFIG ]]; then EHR_CONFIG=configs/release.local.json; fi
if [[ ! -v PYTHON ]]; then PYTHON="$PROJECT_DIR/.venv/bin/python"; fi
test -x "$PYTHON"
test -f "$EHR_CONFIG"
exec "$PYTHON" scripts/run_release.py --config "$EHR_CONFIG"
