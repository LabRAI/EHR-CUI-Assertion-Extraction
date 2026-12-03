from io import StringIO
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import apply_assertion_scope_overlay as overlay
import refine_tracka_candidates as refine
from mention_context import bind_mention, mention_view


def row(text, target, occurrence=0):
    start = -1
    for _ in range(occurrence+1):
        start = text.index(target, start+1)
    return dict(note_row_id="1", span=target, span_start=start, span_end=start+len(target),
                concept_id="TEST:ANCHOR", concept_id_system="TEST",
                concept_category_preview="disease_or_diagnosis",
                assertion_status_preview="present", filter_action="keep_candidate")


class SharedMentionContextTests(unittest.TestCase):
    def test_same_source_view_and_labels_in_both_real_stages(self):
        for text, target in (("No evidence of\npneumonia.", "pneumonia"),
                             ("No fever\nAssessment: pneumonia confirmed.", "pneumonia"),
                             ("Pneumonia\n  cannot be excluded.", "Pneumonia")):
            original = row(text, target)
            updated, _ = overlay.overlay_row(original, note_text=text, context_policy="mention_v1")
            independently_refined = dict(original)
            refine.refine_assertion(independently_refined, text, context_policy="mention_v1")
            for key in ("assertion_status_preview", "assertion_context_start", "assertion_context_end"):
                self.assertEqual(updated[key], independently_refined[key])
            for key in ("span_start", "span_end", "span", "concept_id", "concept_id_system"):
                self.assertEqual(updated[key], original[key])

    def test_specific_repeated_occurrence(self):
        text = "No pneumonia. Pneumonia was diagnosed today."
        result, _ = overlay.overlay_row(row(text, "Pneumonia"), note_text=text, context_policy="mention_v1")
        self.assertEqual(result["assertion_status_preview"], "present")

    def test_invalid_alignment_abstains(self):
        original = row("pneumonia", "pneumonia")
        original["span_start"] = 2
        result, changed = overlay.overlay_row(original, note_text="pneumonia", context_policy="mention_v1")
        self.assertFalse(changed)
        self.assertTrue(result["assertion_scope_overlay_reason"].startswith("shared_context_abstain:"))

    def test_family_is_separate_from_raw_concept(self):
        text = "Breast cancer: Mother"
        original = row(text, "Breast cancer")
        result, _ = overlay.overlay_row(original, note_text=text, context_policy="mention_v1")
        self.assertEqual(result["experiencer_preview"], "family")
        self.assertEqual(result["concept_id"], original["concept_id"])
        self.assertEqual(result["concept_category_preview"], original["concept_category_preview"])

    def test_default_does_not_activate_new_policy(self):
        original = row("No pneumonia.", "pneumonia")
        original.update(evidence="No pneumonia.", evidence_context="No pneumonia.")
        self.assertEqual(overlay.overlay_row(original), overlay.overlay_row(original, context_policy="legacy"))
        self.assertNotIn("assertion_context_policy", overlay.overlay_row(original)[0])

    def test_worker_count_preserves_output(self):
        text = "No evidence of\npneumonia."
        lines = json.dumps(row(text, "pneumonia")) + "\n"
        notes = {"1": {"text": text}}
        one = list(overlay.processed_batches(StringIO(lines), 1, "mention_v1", notes))
        two = list(overlay.processed_batches(StringIO(lines), 2, "mention_v1", notes))
        self.assertEqual(one, two)

    def test_missing_note_is_not_silently_scored(self):
        with self.assertRaises(ValueError):
            overlay.process_lines([json.dumps(row("pneumonia", "pneumonia"))], "mention_v1", {})

    def test_no_invented_specificity_or_shared_condition_loss(self):
        text = "If fever develops, obtain cultures and start cefepime."
        original = row(text, "cefepime")
        self.assertIn("If fever develops", bind_mention(original, text)[0])
        text = "CT shows a pancreatic\n  head mass."
        original = row(text, "pancreatic\n  head mass")
        view, a, b, left = bind_mention(original, text)
        self.assertEqual((a+left, b+left), (original["span_start"], original["span_end"]))
        self.assertNotIn("cancer", view)

    def test_ongoing_treatment_does_not_become_past_from_treated(self):
        for text in ("Diabetes is actively treated.", "Diabetes is being treated.",
                     "Diabetes remains under active treatment."):
            result, _ = overlay.overlay_row(row(text, "Diabetes"), note_text=text, context_policy="mention_v1")
            self.assertEqual(result["assertion_status_preview"], "present")
        for suffix in (" was actively treated in 2010", " is not being treated",
                       " will be treated", " is no longer actively treated"):
            self.assertIsNone(overlay.ONGOING_TREATMENT_AFTER.match(suffix))

    def test_uncertain_exclusion_precedes_embedded_negative_phrase(self):
        for text in ("Pneumonia cannot be ruled out.", "Pneumonia can not be excluded.",
                     "Pneumonia cannot be entirely ruled out.", "Pneumonia could not be excluded.",
                     "We are unable to exclude pneumonia."):
            target = "Pneumonia" if text.startswith("Pneumonia") else "pneumonia"
            result, _ = overlay.overlay_row(row(text, target), note_text=text, context_policy="mention_v1")
            self.assertEqual(result["assertion_status_preview"], "possible", text)
        for text in ("Pneumonia was ruled out.", "Pneumonia was excluded."):
            result, _ = overlay.overlay_row(row(text, "Pneumonia"), note_text=text, context_policy="mention_v1")
            self.assertEqual(result["assertion_status_preview"], "absent", text)
        text = "Pneumonia cannot be ruled out; no effusion."
        result, _ = overlay.overlay_row(row(text, "effusion"), note_text=text, context_policy="mention_v1")
        self.assertEqual(result["assertion_status_preview"], "absent")


if __name__ == "__main__":
    unittest.main()
