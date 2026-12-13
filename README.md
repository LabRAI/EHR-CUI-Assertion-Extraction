# EHR CUI-Assertion Extraction

**v2026.12.01: CPU-only, one configuration, one extraction run.**

Convert local clinical notes into concept, assertion and measurement records.
MedCAT linking is followed by schema filtering, numeric-layout parsing, ontology
coverage and target-local rule-based refinement. The release command uses no
GPU, external LLM, automatic adaptation or second model-review pass.

**Start with [HANDOFF.md](HANDOFF.md).** See [release validation](docs/release_validation.md)
for the distinction between software checks and clinical performance.
For project history, implementation rationale and research continuation, read the
[project handoff (Chinese)](EHR_PROJECT_HANDOFF.md).

Publication checks: 58 tests passed and 47,289 frozen-source assertion comparisons
had no differences. This is not a new full-pipeline clinical accuracy result.

## Install

Use Linux and Python 3.10. Install on a compute node if required by your cluster.
Licensed model assets are separate and must stay outside Git.

    git clone --branch v2026.12.01 --single-branch https://github.com/LabRAI/EHR-CUI-Assertion-Extraction.git
    cd EHR-CUI-Assertion-Extraction
    python3.10 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    cp configs/release.example.json configs/release.local.json

Set four local paths in the JSON: notes, modelpack ZIP, matching CDB, and a fresh
private output directory. Relative paths resolve against the JSON directory.
The local config is ignored by Git; modelpack and CDB are not bundled.

## Run Once

Check paths without reading notes or loading the model:

    .venv/bin/python scripts/run_release.py --config configs/release.local.json --check-config

Submit from the repository directory:

    sbatch slurm/templates/run_release.sbatch

Or, when already inside an allocated CPU compute node:

    .venv/bin/python scripts/run_release.py --config configs/release.local.json

The template requests 4 CPUs and 68 GB; workers follow the allocation. Supply
your site's account/partition/QoS when required. Memory depends on the modelpack
and data volume; 68 GB is not a guarantee for every batch.

## Outputs

    <output_root>/variant_final/05_final/medcat_candidates.jsonl.gz
    <output_root>/variant_final/final_pipeline_manifest.json
    <output_root>/release_run.json

The candidate stream includes review/rejection decisions, not just confirmed
facts. Read HANDOFF.md before counting entities. Existing runs are not overwritten.

## Important Limits

- Compatibility mode links only the first 7,000 characters per note. Set
  long_note_mode to chunk explicitly for full-note overlapping windows. Coverage,
  outputs and runtime change; this is not the same benchmark setting.
- Preserve identifier namespaces: SNOMED IDs are not UMLS CUIs. Changing the
  modelpack can change outputs. Local extraction needs no UMLS API key; asset
  access/licensing and any required crosswalk remain separate responsibilities.
- CPU-LLM review experiments are not production defaults or clinical validation.
- Never publish notes, outputs, CDBs, modelpacks, credentials or unredacted logs.

## Handoff Files

- [HANDOFF.md](HANDOFF.md): setup, one-run command, outputs and troubleshooting.
- [EHR_PROJECT_HANDOFF.md](EHR_PROJECT_HANDOFF.md): project history, design, evaluation limits and next steps (Chinese; public edition).
- [RELEASE.json](RELEASE.json): version and default-policy contract.
- [docs/release_validation.md](docs/release_validation.md): evidence and limits.
- [docs/maintainer_handoff.md](docs/maintainer_handoff.md): continuation notes for developers/Codex.
- [docs/data_and_license.md](docs/data_and_license.md): restricted-asset boundaries.

The old run_harvard_default.py remains for compatibility. New runs use the
neutral run_release.py entry point and its final output variant.
