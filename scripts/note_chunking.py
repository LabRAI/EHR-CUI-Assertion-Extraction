"""Bounded full-note MedCAT calls; retain original text for downstream rules."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
from numbers import Integral


def validate_options(mode, width, overlap):
    if mode not in {"truncate", "chunk"}:
        raise ValueError("Unknown long-note mode")
    if mode == "chunk" and (width <= 0 or overlap < 0 or overlap >= width):
        raise ValueError("Chunk mode requires width > overlap >= 0")


def windows(text, width=7000, overlap=1000):
    validate_options("chunk", width, overlap)
    if not text:
        return [(0, 0)]
    result, start = [], 0
    while start < len(text):
        end = min(len(text), start + width)
        if end < len(text):
            floor = start + max(overlap + 1, width - min(1024, width // 4))
            paragraph = text.rfind("\n", floor, end)
            if paragraph >= floor:
                end = paragraph + 1
            else:
                boundary = max(text.rfind(char, floor, end) for char in (" ", "\t", "\r"))
                if boundary >= floor:
                    end = boundary + 1
        result.append((start, end))
        if end == len(text):
            break
        following = end - overlap
        # Starting at a word boundary can add a little overlap, never a gap.
        floor = max(start + 1, following - min(128, width // 8))
        boundary = max(text.rfind(char, floor, following) for char in (" ", "\n", "\t", "\r"))
        start = boundary + 1 if boundary >= floor else following
    if result[0][0] != 0 or result[-1][1] != len(text):
        raise AssertionError("Chunk planner did not cover note endpoints")
    for left, right in zip(result, result[1:]):
        if not left[0] < right[0] <= left[1] or right[1] <= left[1]:
            raise AssertionError("Chunk planner produced a gap or failed to progress")
    return result


def entity_rows(result):
    if not isinstance(result, dict):
        raise ValueError("Malformed MedCAT result")
    entities = result.get("entities", result)
    if isinstance(entities, dict):
        values = entities.values()
    elif isinstance(entities, list):
        values = entities
    else:
        raise ValueError("Malformed MedCAT entities")
    for entity in values:
        if not isinstance(entity, dict):
            raise ValueError("Malformed MedCAT entity")
        yield entity


def merged_result(text, ranges, results):
    if len(results) != len(ranges):
        raise ValueError("Missing chunk result")
    selected, ranks, counts = {}, {}, Counter()
    for index, (start, end) in enumerate(ranges):
        if index not in results:
            raise ValueError("Missing chunk index")
        for entity in entity_rows(results[index]):
            left, right = entity.get("start"), entity.get("end")
            if (isinstance(left, bool) or isinstance(right, bool)
                    or not isinstance(left, Integral) or not isinstance(right, Integral)
                    or not 0 <= left < right <= end - start):
                raise ValueError("MedCAT returned invalid chunk-relative offsets")
            absolute_start, absolute_end = start + int(left), start + int(right)
            concept = str(entity.get("cui") or entity.get("id") or "")
            key = (absolute_start, absolute_end, concept)
            counts["chunk_entity_observations"] += 1
            margin = min(left if start else len(text), end - start - right if end < len(text) else len(text))
            try:
                confidence = float(entity.get("acc", entity.get("context_similarity", 0)) or 0)
            except (ValueError, TypeError):
                confidence = 0.0
            confidence = confidence if math.isfinite(confidence) else 0.0
            rank = (margin, confidence, -index)
            if key in selected and ranks[key] >= rank:
                continue
            shifted = dict(entity)
            shifted["start"], shifted["end"] = absolute_start, absolute_end
            if (start > 0 and left == 0) or (end < len(text) and right == end - start):
                shifted["_chunk_artificial_edge"] = True
            selected[key], ranks[key] = shifted, rank
    ids_by_span = defaultdict(set)
    for left, right, concept in selected:
        ids_by_span[left, right].add(concept)
    conflicts = {span for span, concepts in ids_by_span.items() if len(concepts) > 1}
    for key, entity in selected.items():
        if key[:2] in conflicts:
            entity["_chunk_overlap_conflict"] = True
    counts.update({
        "notes": 1, "long_notes": int(len(ranges) > 1), "source_chars": len(text),
        "covered_chars": len(text), "submitted_chars_with_overlap": sum(end - start for start, end in ranges),
        "chunk_calls": len(ranges), "unique_entities": len(selected),
        "duplicate_observations_removed": counts["chunk_entity_observations"] - len(selected),
        "conflicting_spans": len(conflicts),
        "artificial_edge_entities": sum(bool(ent.get("_chunk_artificial_edge")) for ent in selected.values()),
    })
    return {"entities": {str(i): selected[key] for i, key in enumerate(sorted(selected))},
            "_chunking": dict(counts)}


def iter_full_note_results(cat, rows, width, overlap, n_process, batch_size, batch_size_chars, use_multi_texts):
    plans = [windows(row["TEXT"], width, overlap) for row in rows]
    pending, seen, completed, collected = {}, set(), {}, defaultdict(dict)
    next_note = 0

    def inputs():
        for note_index, row in enumerate(rows):
            for chunk_index, (start, end) in enumerate(plans[note_index]):
                key = f"{note_index}:{chunk_index}"
                pending[key] = (note_index, chunk_index)
                yield key, row["TEXT"][start:end]

    if n_process <= 1 and not use_multi_texts:
        outputs = ((key, cat.get_entities(text)) for key, text in inputs())
    else:
        outputs = cat.get_entities_multi_texts(inputs(), only_cui=False, n_process=n_process,
                                             batch_size=batch_size, batch_size_chars=batch_size_chars)
    for returned_key, result in outputs:
        key = str(returned_key)
        if key in seen or key not in pending:
            raise ValueError("Duplicate or unknown MedCAT chunk response")
        seen.add(key)
        note_index, chunk_index = pending.pop(key)
        collected[note_index][chunk_index] = result
        if len(collected[note_index]) == len(plans[note_index]):
            text = rows[note_index]["TEXT"]
            merged = merged_result(text, plans[note_index], collected.pop(note_index))
            # Preserve the single-call result contract and ordering on short notes.
            if len(plans[note_index]) == 1:
                entities = result.get("entities", result)
                merged = {**result, "entities": entities, "_chunking": merged["_chunking"]}
            completed[note_index] = merged
        while next_note in completed:
            yield rows[next_note], rows[next_note]["TEXT"], completed.pop(next_note)
            next_note += 1
    if pending or collected or completed or next_note != len(rows):
        raise ValueError("Incomplete MedCAT response stream; refusing partial-note results")


def mark_chunk_review(entity, action, reasons, flags):
    warnings = []
    if entity.get("_chunk_overlap_conflict"):
        warnings.append("chunk_overlap_concept_conflict")
    if entity.get("_chunk_artificial_edge"):
        warnings.append("chunk_artificial_edge")
    if warnings:
        flags.update(warnings)
        reasons = list(reasons) + warnings
        if action == "keep_candidate":
            action = "review_candidate"
    return action, reasons
