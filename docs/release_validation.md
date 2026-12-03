# Release Validation and Limits

This packages the fixed CPU extractor and a neutral configuration wrapper.
Regression/packaging checks are not a new independent clinical evaluation.
No improved Harvard/CLINES accuracy, complete concept coverage or equivalence
across different modelpacks is claimed.

Default context/measurement policies remain legacy. Canonical source-ID checks
reject conflicting notes rather than silently joining unrelated records.
Full-note chunking and alternate internal policies are explicit options, not
silently promoted defaults.

## Historical Evidence, Not a New Release Score

| Source and scope | Result | Interpretation |
| --- | --- | --- |
| Historical 240-note MIMIC-style synthetic regression | Entity exact F1 0.9143; AS macro-F1 0.9437; value bundle 0.8462 | Synthetic reference, not natural MIMIC or private-site accuracy |
| Natural MIMIC targeted panel: 24 patients, 121 supplied mentions scored | Fixed AS micro-F1 76.86%; scoped deterministic 79.34% | Non-expert Codex references; supplied spans; no additional LLM gain over deterministic settings |
| Ownership calibration: 12 patients, 58 supplied mentions | Fixed 47/58; deterministic 50/58; partial LLM-assisted 52/58 | Non-expert references; two extra corrections, zero observed new errors; not held-out validation |

The last smoke was incomplete: 14 keep decisions and two relabels were valid;
eight mentions had rejected replies, two had transport failures and 32 were not
requested. All 58 stayed in the denominator via unchanged deterministic fallback.
Reviewer wall time was about 859.82 seconds, including 34.36 seconds startup.
This does not justify enabling the reviewer by default or claiming efficient
full-batch coverage.

Old automatic/regex-derived labels are not expert gold. Do not combine metrics
from different references, supplied-span tests and end-to-end entity-aware tests.

## Publication Checks

The publication gate completed on a SLURM CPU node on December 1, 2026.
The version remains v2026.12.01; publication is completed after that validation.

| Check | Outcome |
| --- | --- |
| Shipped regression and wrapper tests | 58 passed |
| Frozen-source assertion comparison | 15,763 candidate rows; 47,289 comparisons; zero differences |
| Dependency consistency | pip check passed; top-level pinned versions matched |
| Release CLI and SLURM shell syntax | Passed |
| Code/document private-path and secret-pattern inspection | 70 inspected files; zero findings |

Exact aggregate results are in [release_checks.json](release_checks.json).
The source inspection is a bounded publication safeguard, not proof that a
regular-expression scanner can discover every possible secret. No clinical
records, raw failure cases or licensed model assets are included.

Unit tests, mocked linker checks and CLI dry runs do not establish a fresh full
MedCAT inference run. The receiving site must validate its actual assets and
conduct a labeled local evaluation before adoption.
