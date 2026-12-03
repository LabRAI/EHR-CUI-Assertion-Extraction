# Extraction Handoff

## Which Version

Pin **v2026.12.01** and use **scripts/run_release.py**. This is one CPU extraction
pass, with no second adaptive pass, hosted LLM, Ministral or automatic tuning.
The fixed context/measurement policies remain legacy. Numeric-structure parsing
and CPU execution improvements are included; do not apply a numeric patch again.

## Required Local Assets

1. Linux, Python 3.10 and an allocated SLURM CPU node. Install requirements.txt
   into a virtual environment. Retain the resolved environment for comparisons.
2. JSONL/gzip JSONL notes: each record needs a stable unique row_id and a text
   string. Optional metadata includes subject_id, hadm_id and category. Never
   reuse one ID for different notes or treat row positions as interchangeable IDs.
3. A compatible MedCAT modelpack ZIP and its matching CDB. Obtain these under
   their separate permissions/licenses. Keep the same assets across comparisons.
4. A fresh private output directory outside the checkout, with space for
   intermediate candidates as well as the final compressed file.

Local inference does not need a UMLS API key. A model's native identifiers may
be SNOMED rather than UMLS CUIs. An appropriate local terminology crosswalk is
required when your evaluation needs a different namespace; this release does
not silently convert every ID. Matching names alone do not establish mappings.

## Configure and Run

Copy configs/release.example.json to configs/release.local.json. Fill notes
(a list), modelpack, cdb_path and output_root. Keep workers=0 for allocation-aware
CPU detection and max_notes=0 for all supplied notes. Relative paths are resolved
against the config file's directory, not the current working directory.

    .venv/bin/python scripts/run_release.py --config configs/release.local.json --check-config
    sbatch slurm/templates/run_release.sbatch

The first command checks paths/settings only, not model compatibility or quality.
The job loads the actual model. Submit from the repository directory; pass your
site's account/partition/QoS to sbatch if needed. No local institution's scheduler
account is hardcoded. Change --cpus-per-task on sbatch to change the allocation.
Explicit workers cannot exceed SLURM_CPUS_PER_TASK.

Do not run inference on login nodes. The template starts with 4 CPUs and 68 GB,
but resource needs vary. A historical dense 10K-note run used roughly 145 GiB;
68 GB is not a universal requirement or upper bound. Keep scheduler logs private.

## Long Notes

The compatibility preset uses long_note_mode=truncate and max_note_chars=7000.
This caps the main linker's input, not just batch size. Concepts after that
boundary can be missed; downstream overlays do not guarantee recovery.

Set long_note_mode to chunk explicitly for overlapping full-note linking:
7,000-character windows, 1,000-character overlap, source-offset reconciliation.
Review boundary/conflict flags instead of assuming every chunk candidate is safe.
This changes outputs/runtime. Chunking software tests are not clinical F1 tests.
The wrapper prints which mode was selected.

## Output Contract

    <output_root>/variant_final/05_final/medcat_candidates.jsonl.gz
    <output_root>/variant_final/final_pipeline_manifest.json
    <output_root>/release_run.json

Rows include source IDs/offsets, span, concept identifier/namespace when available,
filter_action, assertion_status_preview and applicable measurement fields.
The stream retains rejected/review-required records for audit. Exclude
reject_candidate from retained counts and report review_candidate separately;
do not count every output line as an accepted entity.

Clinical assertion labels are present, absent, possible, conditional, hypothetical
and historical. Measurement rows can legitimately use not_applicable; it is not
a seventh disease-assertion class. Interpret value, status and unit together with
measurement_context. Medication doses are not automatically patient lab results.

Preserve raw linker identifiers and concept_id_system where present. Do not
compare a native SNOMED ID directly against a gold UMLS CUI or manufacture a CUI
from a matching surface string.

## Evaluation and Troubleshooting

Use identical notes, modelpack/CDB, ID mapping, note-length mode and annotation
conventions for before/after comparisons. Entity F1, supplied-mention AS F1 and
joint entity+AS F1 have different denominators. See docs/release_validation.md.

Check the exit code and release_run.json. dry_run_complete is not extraction.
Choose a new output_root for retries; existing results are not overwritten.
Missing assets, duplicate input files, invalid paths and unknown settings fail
early. A compatible modelpack is still necessary even when path checks succeed.

For support, provide the version/tag, commit, dependency versions, CPU/RAM,
selected mode, aggregate counts and a redacted error category. Review manifests
and logs before sharing: they can expose local paths or source evidence. Do not
send note text, candidate files, credentials, modelpacks or CDBs.
