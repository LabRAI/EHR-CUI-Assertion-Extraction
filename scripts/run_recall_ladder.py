#!/usr/bin/env python3
"""Replay nested retention views; descriptive statistics are NOT gold recall."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import socket
import time

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("L0_strict", "L1_current_targets", "L2_broad_candidates")
ACTIONS = {"keep_candidate", "review_candidate", "value_parse"}
RESTORABLE = {
    "tracka_strict_anatomy_aggressive", "tracka_strict_clinical_attribute_aggressive",
    "tracka_strict_other_aggressive", "tracka_strict_lab_without_value",
}
CUI_RE = re.compile(r"C[0-9]{7}\Z")


def open_text(path):
    return gzip.open(path, "rt", encoding="utf-8") if str(path).endswith(".gz") else open(path, encoding="utf-8")


def iter_rows(path, digest=None):
    with open_text(path) as stream:
        for line_no, line in enumerate(stream, 1):
            if digest is not None:
                digest.update(line.encode("utf-8"))
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("Input rows must be objects")
            yield line_no, row


def identifier(row):
    for key in ("note_row_id", "row_id", "ROW_ID", "note_id"):
        if row.get(key) is not None and str(row[key]) != "":
            return str(row[key])
    raise ValueError("Missing note identifier")


def score(row):
    try:
        value = float(row.get("linker_score"))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def valid_span(row, note_length=None):
    start, end = row.get("span_start"), row.get("span_end")
    return (type(start) is int and type(end) is int and 0 <= start < end
            and (note_length is None or end <= note_length)
            and isinstance(row.get("span"), str) and bool(row["span"].strip()))


def strict_candidate(row, minimum):
    value = score(row)
    if value is None or value < minimum or not valid_span(row):
        return False
    if row.get("filter_action") == "keep_candidate":
        return row.get("needs_review") is False
    if row.get("filter_action") != "value_parse":
        return False
    number = row.get("numeric_value")
    return (number is not None and str(number).strip() not in {"", "None", "nan"}
            and row.get("value_parse_method") not in {None, "", "not_parsed", "not_applicable"}
            and row.get("value_status") not in {None, "", "unknown", "not_applicable"}
            and row.get("measurement_context") == "observed_patient")


def levels_for(row, cfg):
    current = row.get("filter_action") in ACTIONS
    restored = (row.get("filter_action") == "context_only"
                and row.get("tracka_strict_previous_action") in ACTIONS
                and row.get("tracka_strict_reason") in cfg["broad_restore_reasons"]
                and valid_span(row))
    levels = []
    if current and strict_candidate(row, cfg["strict_min_score"]):
        levels.append(LEVELS[0])
    if current:
        levels.append(LEVELS[1])
    if current or restored:
        levels.append(LEVELS[2])
    return levels, restored


def quantiles(values):
    values = sorted(values)
    if not values:
        return {"min": None, "p50": None, "p90": None, "p95": None, "max": None, "mean": None}
    def percentile(p):
        index = (len(values) - 1) * p
        low, high = math.floor(index), math.ceil(index)
        return values[low] + (values[high] - values[low]) * (index - low)
    return {"min": values[0], "p50": percentile(.5), "p90": percentile(.9),
            "p95": percentile(.95), "max": values[-1], "mean": sum(values) / len(values)}


def encoded_key(row, nid):
    data = [nid, row.get("span_start"), row.get("span_end"), row.get("concept_id_system"), row.get("concept_id")]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).digest()


class ViewStats:
    def __init__(self):
        self.rows = 0
        self.keys, self.spans, self.ids, self.cuis = set(), set(), set(), set()
        self.by_note = Counter()
        self.mix = {key: Counter() for key in ("concept_category_preview", "assertion_status_preview", "value_status",
                                             "filter_action", "concept_id_system", "linker_name", "category")}
        self.invalid_offsets = self.beyond_cap = self.numeric = self.review_flags = 0

    def add(self, row, nid, key, valid, beyond_cap):
        self.rows += 1
        self.keys.add(key)
        if valid:
            self.spans.add((nid, row["span_start"], row["span_end"]))
        self.ids.add((str(row.get("concept_id_system") or "unknown"), str(row.get("concept_id") or "")))
        for cui in (row.get("umls_cui"), row.get("concept_id")):
            if isinstance(cui, str) and CUI_RE.fullmatch(cui):
                self.cuis.add(cui)
        self.by_note[nid] += 1
        for field in self.mix:
            self.mix[field][str(row.get(field) or "unknown")] += 1
        self.invalid_offsets += not valid
        self.beyond_cap += beyond_cap
        self.numeric += row.get("numeric_value") is not None and str(row.get("numeric_value")).strip() != ""
        self.review_flags += row.get("needs_review") is True

    def report(self, note_ids):
        return {
            "rows": self.rows, "unique_span_concept_records": len(self.keys),
            "duplicate_span_concept_records": self.rows - len(self.keys),
            "unique_mention_offsets": len(self.spans), "unique_namespaced_concept_ids": len(self.ids),
            "unique_umls_formatted_cuis": len(self.cuis),
            "notes_with_targets": len(self.by_note), "zero_target_notes": len(note_ids) - len(self.by_note),
            "targets_per_note": quantiles([self.by_note[nid] for nid in note_ids]),
            "numeric_rows": self.numeric, "needs_review_rows": self.review_flags,
            "invalid_offset_rows": self.invalid_offsets, "rows_ending_after_linker_cap": self.beyond_cap,
            "distributions": {name: dict(counts) for name, counts in self.mix.items()},
        }


def choose_review_notes(notes, stats, cfg):
    buckets = defaultdict(list)
    for nid, meta in notes.items():
        group = meta["patient_id"] or "unknown-patient-note:" + nid
        value = hashlib.sha256((str(cfg["seed"]) + ":" + group).encode()).digest()[0]
        split = "calibration" if value % 2 == 0 else "heldout_review"
        addition = stats[LEVELS[2]].by_note[nid] > stats[LEVELS[1]].by_note[nid]
        stratum = (split, addition, meta["length"] > cfg["linker_character_cap"], meta["category"])
        buckets[stratum].append(nid)
    rng = random.Random(cfg["seed"])
    for values in buckets.values():
        rng.shuffle(values)
    selected = {}
    for split in ("calibration", "heldout_review"):
        groups = [values for key, values in sorted(buckets.items()) if key[0] == split]
        while groups and sum(s == split for s in selected.values()) < cfg["review_notes_per_split"]:
            next_groups = []
            for values in groups:
                if sum(s == split for s in selected.values()) >= cfg["review_notes_per_split"]:
                    break
                selected[values.pop()] = split
                if values:
                    next_groups.append(values)
            groups = next_groups
    return selected


def private_json(path, value):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def run(notes_path, candidates_path, out, cfg, expected_notes,
        source_linker_mode="truncate", source_pipeline_manifest=None):
    if source_linker_mode not in {"truncate", "chunk"}:
        raise ValueError("Unknown source linker mode")
    if source_linker_mode == "chunk":
        if source_pipeline_manifest is None:
            raise ValueError("Chunk provenance requires the source pipeline manifest")
        manifest = json.loads(Path(source_pipeline_manifest).read_text())
        if (manifest.get("long_note_mode") != "chunk"
                or manifest.get("selected_notes") != expected_notes
                or Path(manifest.get("final_candidates", "")).resolve() != candidates_path.resolve()):
            raise ValueError("Source pipeline manifest does not match these candidates")
    if cfg.get("automatic_llm_calls") is not False:
        raise ValueError("No external/local LLM calls are part of this retention replay")
    if not set(cfg["broad_restore_reasons"]) <= RESTORABLE:
        raise ValueError("Unapproved demotion reason; noise exclusions must remain protected")
    if not 0 <= cfg["strict_min_score"] <= 1 or cfg["review_notes_per_split"] < 0:
        raise ValueError("Invalid ladder settings")
    started = time.monotonic()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    notes_hash, candidates_hash = hashlib.sha256(), hashlib.sha256()
    notes = {}
    for _, row in iter_rows(notes_path, notes_hash):
        nid = identifier(row)
        if nid in notes:
            raise ValueError("Duplicate note identifier")
        text = row.get("text", row.get("TEXT"))
        if not isinstance(text, str):
            raise ValueError("Missing note text")
        patient = row.get("subject_id", row.get("SUBJECT_ID"))
        notes[nid] = {"length": len(text), "category": str(row.get("category", row.get("CATEGORY", "unknown"))),
                      "patient_id": str(patient) if patient is not None and str(patient) else None}
    if len(notes) != expected_notes:
        raise ValueError("Frozen cohort count mismatch")
    stats = {name: ViewStats() for name in LEVELS}
    all_actions, all_demotions = Counter(), Counter()
    raw_rows = restored_rows = ignored_context = 0
    with ExitStack() as stack:
        indexes = {name: stack.enter_context(gzip.open(out / (name + ".index.jsonl.gz"), "wt", encoding="utf-8", compresslevel=1)) for name in LEVELS}
        extras = stack.enter_context(gzip.open(out / "broad_additions.jsonl.gz", "wt", encoding="utf-8", compresslevel=1))
        for line_no, row in iter_rows(candidates_path, candidates_hash):
            raw_rows += 1
            nid = identifier(row)
            if nid not in notes:
                raise ValueError("Candidate belongs to a different cohort")
            all_actions[str(row.get("filter_action") or "unknown")] += 1
            if row.get("tracka_strict_reason"):
                all_demotions[row["tracka_strict_reason"]] += 1
            levels, restored = levels_for(row, cfg)
            if not levels:
                ignored_context += 1
                continue
            key = encoded_key(row, nid)
            valid = valid_span(row, notes[nid]["length"])
            beyond = valid and row["span_end"] > cfg["linker_character_cap"]
            ref = json.dumps({"source_line": line_no, "record_key_sha256": key.hex()}, separators=(",", ":")) + "\n"
            for name in levels:
                stats[name].add(row, nid, key, valid, beyond)
                indexes[name].write(ref)
            if restored:
                restored_rows += 1
                extras.write(json.dumps({"source_line": line_no, "record_key_sha256": key.hex(),
                    "proposed_use": "review_candidate_only", "source_record": row}, ensure_ascii=False) + "\n")
            if raw_rows % 500000 == 0:
                print(json.dumps({"stage": "retention_replay", "source_rows_processed": raw_rows}), flush=True)
    if not stats[LEVELS[0]].keys <= stats[LEVELS[1]].keys <= stats[LEVELS[2]].keys:
        raise AssertionError("Retention views are not nested")
    chosen = choose_review_notes(notes, stats, cfg)
    with ExitStack() as stack:
        review_notes = {split: stack.enter_context(gzip.open(out / (split + ".notes.jsonl.gz"), "wt", encoding="utf-8", compresslevel=1)) for split in ("calibration", "heldout_review")}
        review_candidates = {split: stack.enter_context(gzip.open(out / (split + ".candidates.jsonl.gz"), "wt", encoding="utf-8", compresslevel=1)) for split in review_notes}
        notes_again, candidates_again = hashlib.sha256(), hashlib.sha256()
        for _, row in iter_rows(notes_path, notes_again):
            nid = identifier(row)
            if nid in chosen:
                review_notes[chosen[nid]].write(json.dumps(row, ensure_ascii=False) + "\n")
        for line_no, row in iter_rows(candidates_path, candidates_again):
            nid = identifier(row)
            if nid in chosen:
                levels, restored = levels_for(row, cfg)
                if levels:
                    review_candidates[chosen[nid]].write(json.dumps({"source_line": line_no,
                        "levels": levels, "requires_broad_review": restored, "source_record": row}, ensure_ascii=False) + "\n")
        if notes_hash.digest() != notes_again.digest() or candidates_hash.digest() != candidates_again.digest():
            raise ValueError("Source files changed during replay")
    report = {
        "experiment": "retained_pool_replay_not_full_linker_sweep", "config": cfg,
        "source_linker_mode": source_linker_mode,
        "source_pipeline_manifest": str(source_pipeline_manifest) if source_pipeline_manifest else None,
        "source_notes": str(notes_path.resolve()), "source_candidates": str(candidates_path.resolve()),
        "source_notes_uncompressed_sha256": notes_hash.hexdigest(),
        "source_candidates_uncompressed_sha256": candidates_hash.hexdigest(),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "slurm_job_id": os.environ.get("SLURM_JOB_ID"), "allocated_cpus": os.environ.get("SLURM_CPUS_PER_TASK"),
        "notes": len(notes), "note_categories": dict(Counter(row["category"] for row in notes.values())),
        "note_length_characters": quantiles([row["length"] for row in notes.values()]),
        "notes_longer_than_linker_cap": sum(row["length"] > cfg["linker_character_cap"] for row in notes.values()),
        "source_output_rows": raw_rows, "source_filter_actions": dict(all_actions),
        "source_demotion_reasons": dict(all_demotions), "context_or_noise_not_promoted": ignored_context,
        "restored_candidate_rows": restored_rows,
        "broad_new_mention_offsets_vs_current": len(stats[LEVELS[2]].spans - stats[LEVELS[1]].spans),
        "broad_new_span_concept_records_vs_current": len(stats[LEVELS[2]].keys - stats[LEVELS[1]].keys),
        "views": {name: value.report(notes) for name, value in stats.items()},
        "nested_membership_verified": True,
        "review_samples": dict(Counter(chosen.values())),
        "review_selection": "stratified by added candidates, note length and category; not prevalence sampling",
        "patient_ids_missing": sum(meta["patient_id"] is None for meta in notes.values()),
        "evaluation": {"gold_metrics": None, "collaborator_comparison": "not_available", "llm_cleanup": "not_run"},
        "limitations": [("Source uses overlapping full-note chunks; coverage validation is reported separately"
                         if source_linker_mode == "chunk" else
                         f"Source linker was truncated at {cfg['linker_character_cap']} characters"),
                        "Original pre-linker rejects are not recovered; reject audit samples are not a census",
                        "Counts are not recall, precision, clinical accuracy or gold F1",
                        "Broad restored rows remain untrusted candidates with original fields unchanged",
                        "Anatomy/attribute/other are not necessarily gold target categories; harmonize with collaborator",
                        "1.0 overlay scores are not calibrated probabilities; inspect source-specific distributions"],
        "total_replay_seconds": time.monotonic() - started,
    }
    private_json(out / "statistics.json", report)
    private_json(out / "review_split_manifest.json", {"selection": chosen,
        "grouping": "subject_id; note fallback only where patient unknown", "gold_labels": "not supplied"})
    lines = ["# Retention Ladder: Descriptive Results", "", "Same frozen cohort; no model/LLM inference was run.", "",
             "| View | Candidate rows | Unique mention offsets | Notes with targets | Median targets/note |",
             "|---|---:|---:|---:|---:|"]
    for name in LEVELS:
        view = report["views"][name]
        lines.append(f"| {name} | {view['rows']:,} | {view['unique_mention_offsets']:,} | {view['notes_with_targets']:,} | {view['targets_per_note']['p50']:g} |")
    lines += ["", f"Source linker mode: {source_linker_mode}.",
              f"Notes: {len(notes):,}; notes exceeding the historical cap: {report['notes_longer_than_linker_cap']:,}.",
              f"Restored review-candidate rows: {restored_rows:,}.",
              f"Replay time (NOT extraction time): {report['total_replay_seconds']:.2f} seconds.", "",
              "Gold F1, comparator performance and LLM-cleaned performance: not evaluated.",
              "Index files reference original source-file line numbers. Original actions, IDs and fields are unchanged.",
              "Complete information is not established; evaluate on independently labeled notes.", ""]
    with (out / "statistics.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    print(json.dumps({"status": "completed", "notes": len(notes), "level_rows": {name: stats[name].rows for name in LEVELS},
                      "replay_seconds": report["total_replay_seconds"], "gold_metrics": None}), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notes", type=Path, required=True)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "configs/recall_ladder.example.json")
    parser.add_argument("--expected-notes", type=int, default=10000)
    parser.add_argument("--source-linker-mode", choices=["truncate", "chunk"], default="truncate")
    parser.add_argument("--source-pipeline-manifest", type=Path)
    args = parser.parse_args()
    if not os.environ.get("SLURM_JOB_ID") or "login" in socket.gethostname().lower():
        parser.error("Run only on a SLURM compute node")
    os.umask(0o077)
    run(args.notes, args.candidates, args.output_dir, json.loads(args.config.read_text()), args.expected_notes,
        args.source_linker_mode, args.source_pipeline_manifest)


if __name__ == "__main__":
    main()
