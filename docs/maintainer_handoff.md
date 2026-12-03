# Maintainer / Codex Handoff

## Current Contract

Read RELEASE.json and HANDOFF.md. Use scripts/run_release.py with one local JSON.
Keep fixed defaults: no implicit LLM, parameter loop or adaptive second pass.
Old entry points remain for compatibility; dated handoff documents are historical.

Included source preserves numeric-structure parsing, batch/prefork linking,
parallel postprocessing, explicit long-note coverage accounting, canonical note
identity checks and default-preserving assertion controls. Supporting research
modules are dependencies, not an endorsement to enable their alternate policies.

## Research State

The proposed architecture is fast rule extraction followed by selective local
CPU-LLM review, evidence-bound shadow corrections and deterministic fallback.
Main extraction must not depend on review completion. This is NOT an operational
self-improving production system.

The prior scoped panel showed no extra LLM benefit beyond deterministic settings.
The latest ownership smoke added two correct assertions but stopped after a
transport failure, leaving substantial unreviewed coverage. See
release_validation.md. Private evaluation controllers, note manifests, transcripts,
model weights and clinical artifacts are deliberately absent from this release.

Before promotion: fix bounded runtime/error handling; freeze prompts/settings;
evaluate new patient/template-separated references; compare deterministic-only
and equal-budget random review; inspect all harmful edits; report abstentions,
untouched targets and CPU cost. A valid JSON response is not clinical correctness.
Codex/non-expert reference labels must remain clearly qualified.

## Working Rules

- Run tests, inference, hashing and dataset processing on compute nodes, never login nodes.
- Preserve source offsets, identifiers/namespaces, raw rows and private artifacts.
- Never tune on a held-out panel and continue describing it as blind.
- Separate compatibility truncation from full-note chunking in both quality and runtime reports.
- Do not commit credentials, clinical text, outputs, modelpacks, CDBs or machine-specific data paths.
- Review manifests/logs before sharing; rerun release checks before tagging; no force pushes.

Report each algorithm change with paired corrected/regressed counts, exact metric
definition, data/label provenance, asset identity and runtime components. Keep
incomplete/failed reviews in the denominator; do not hide them as successful runs.
