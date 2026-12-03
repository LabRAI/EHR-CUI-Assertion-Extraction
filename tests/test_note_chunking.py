import copy
import re
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import note_chunking as chunks
import extract_medcat_candidates as base


class FakeCat:
    def __init__(self, ordering="normal"):
        self.ordering = ordering
        self.texts = []

    def get_entities(self, text):
        self.texts.append(text)
        return {"entities": {str(i): {"start": match.start(), "end": match.end(),
                "cui": "test", "source_value": match.group(), "acc": .95}
                for i, match in enumerate(re.finditer("rheumatoid arthritis|pneumonia|hemoglobin", text, re.I))}, "tokens": []}

    def get_entities_multi_texts(self, texts, **kwargs):
        values = [(key, self.get_entities(text)) for key, text in texts]
        if self.ordering == "reverse":
            values.reverse()
        elif self.ordering == "drop":
            values = values[:-1]
        elif self.ordering == "duplicate":
            values.append(values[0])
        elif self.ordering == "unknown":
            values.append(("unknown", {"entities": {}}))
        yield from values


class NoteChunkingTests(unittest.TestCase):
    def extract(self, text, *, mode="chunk", multi=False, ordering="normal", width=7000, overlap=1000):
        cat = FakeCat(ordering)
        rows = [{"TEXT": text, "ROW_ID": "n1"}]
        result = list(base.iter_note_entity_results(cat, rows, width, 1, -1, 1000000, multi, mode, overlap))
        return cat, result

    def test_windows_are_bounded_gapless_and_progress(self):
        for text in ("", "x", "abc def\n" * 70, "x" * 501):
            for width in (17, 64, 7000):
                for overlap in (0, 1, width // 3, width - 1):
                    ranges = chunks.windows(text, width, overlap)
                    self.assertEqual(ranges[0][0], 0)
                    self.assertEqual(ranges[-1][1], len(text))
                    for start, end in ranges:
                        self.assertLessEqual(end - start, width)
                    for before, after in zip(ranges, ranges[1:]):
                        self.assertLessEqual(after[0], before[1])
                        self.assertGreater(after[1], before[1])

    def test_invalid_options_fail(self):
        for mode, width, overlap in (("bad", 7000, 1000), ("chunk", 0, 0), ("chunk", 100, 100), ("chunk", 100, -1)):
            with self.assertRaises(ValueError):
                chunks.validate_options(mode, width, overlap)

    def test_default_truncation_is_unchanged(self):
        text = "x " * 4000 + "pneumonia"
        cat, result = self.extract(text, mode="truncate")
        self.assertEqual(cat.texts, [text[:7000]])
        self.assertEqual(result[0][1], text[:7000])
        self.assertEqual(result[0][2]["entities"], {})

    def test_short_note_parity_single_and_batched(self):
        text = "No pneumonia. Hemoglobin 0. \u00e9\r\n"
        for multi in (False, True):
            _, old = self.extract(text, mode="truncate", multi=multi)
            cat, new = self.extract(text, multi=multi)
            actual = dict(new[0][2])
            actual.pop("_chunking")
            self.assertEqual(actual, old[0][2])
            self.assertEqual(cat.texts, [text])
            self.assertEqual(new[0][1], text)

    def test_tail_is_linked_at_original_offset(self):
        text = "x " * 5000 + "pneumonia"
        _, result = self.extract(text, multi=True)
        output = result[0][2]
        entity = next(iter(output["entities"].values()))
        self.assertEqual(entity["start"], text.index("pneumonia"))
        self.assertEqual(entity["end"], len(text))
        self.assertEqual(output["_chunking"]["covered_chars"], len(text))

    def test_boundary_phrase_unicode_crlf_and_duplicate_removal(self):
        text = "\u00e9\r\n" + "x " * 3496 + "rheumatoid arthritis " + "x " * 1500 + "pneumonia"
        _, result = self.extract(text, multi=True)
        entities = list(result[0][2]["entities"].values())
        ra = [e for e in entities if e["source_value"] == "rheumatoid arthritis"]
        self.assertEqual(len(ra), 1)
        self.assertEqual(text[ra[0]["start"]:ra[0]["end"]], "rheumatoid arthritis")
        text = "x " * 3100 + "hemoglobin " + "x " * 1400
        _, result = self.extract(text)
        self.assertEqual(len(result[0][2]["entities"]), 1)
        self.assertGreater(result[0][2]["_chunking"]["duplicate_observations_removed"], 0)

    def test_result_order_independent_of_backend(self):
        rows = [{"TEXT": "x " * 4000 + "pneumonia", "ROW_ID": "a"}, {"TEXT": "hemoglobin", "ROW_ID": "b"}]
        kwargs = dict(max_note_chars=7000, n_process=1, batch_size=-1, batch_size_chars=1000000,
                      use_multi_texts=True, long_note_mode="chunk")
        expected = list(base.iter_note_entity_results(FakeCat(), rows, **kwargs))
        actual = list(base.iter_note_entity_results(FakeCat("reverse"), rows, **kwargs))
        self.assertEqual(expected, actual)

    def test_missing_duplicate_unknown_results_fail_closed(self):
        for ordering in ("drop", "duplicate", "unknown"):
            with self.subTest(ordering=ordering), self.assertRaises(ValueError):
                self.extract("x " * 4000 + "pneumonia", multi=True, ordering=ordering)

    def test_offset_validation_and_entity_result_layouts(self):
        entity = {"start": 0, "end": 5, "cui": "test", "source_value": "fever"}
        for result in ({"entities": {"a": entity}}, {"entities": [entity]}, {"a": entity}):
            merged = chunks.merged_result("fever", [(0, 5)], {0: result})
            self.assertEqual(list(merged["entities"].values()), [entity])
        for offsets in ((-1, 2), (0, 6), (True, 2), (0, 0), (0.5, 2)):
            bad = dict(entity, start=offsets[0], end=offsets[1])
            with self.assertRaises(ValueError):
                chunks.merged_result("fever", [(0, 5)], {0: {"entities": [bad]}})

    def test_conflicting_concepts_are_preserved_and_marked(self):
        text = "x " * 60
        a = {"start": 60, "end": 65, "cui": "first", "acc": .8}
        b = {"start": 10, "end": 15, "cui": "second", "acc": .9}
        original = copy.deepcopy([a, b])
        result = chunks.merged_result(text, [(0, 80), (50, 120)], {0: {"entities": [a]}, 1: {"entities": [b]}})
        self.assertEqual(len(result["entities"]), 2)
        self.assertEqual(result["_chunking"]["conflicting_spans"], 1)
        for ent in result["entities"].values():
            flags = set()
            action, reasons = chunks.mark_chunk_review(ent, "keep_candidate", [], flags)
            self.assertEqual(action, "review_candidate")
            self.assertIn("chunk_overlap_concept_conflict", reasons)
        self.assertEqual([a, b], original)

    def test_artificial_edge_is_review_only_and_rejects_stay_rejected(self):
        entity = {"_chunk_artificial_edge": True}
        self.assertEqual(chunks.mark_chunk_review(entity, "keep_candidate", [], set())[0], "review_candidate")
        self.assertEqual(chunks.mark_chunk_review(entity, "reject_candidate", [], set())[0], "reject_candidate")
        self.assertEqual(chunks.mark_chunk_review(entity, "value_parse", [], set())[0], "value_parse")


if __name__ == "__main__":
    unittest.main()
