import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import add_medcat_measurement_overlay as overlay


def existing(text, span, action='context_only', category='lab_result_or_value'):
    start = text.index(span)
    return dict(note_row_id='N', span=span, span_start=start, span_end=start+len(span),
                concept_id='existing-source-id', concept_id_system='SNOMED_CT',
                pretty_name=span, concept_category_preview=category, filter_action=action,
                assertion_status_preview='present', numeric_value=None, filter_flags=[])


class LocalMeasurementPolicyTests(unittest.TestCase):
    def process(self, text, records=(), policy='local_v1'):
        overlay.init_note_worker({'N': {'text': text}}, {'N': list(records)},
                                 overlay.alias_patterns(), policy)
        return [json.loads(line) for line in overlay.process_note('N')[0].splitlines()]

    def test_repairs_observation_before_unrelated_medication_section(self):
        text = 'LABORATORY DATA: sodium 135, potassium 4.7.\n\nDischarge Medications:\nAspirin 81 mg PO daily.'
        initial = [existing(text, 'sodium'), existing(text, 'potassium')]
        result = self.process(text, initial)
        for alias, number in [('sodium', 135), ('potassium', 4.7)]:
            target = [r for r in result if r['span'] == alias]
            self.assertEqual(len(target), 1)
            self.assertEqual(float(target[0]['numeric_value']), number)
            self.assertEqual(target[0]['measurement_context'], 'observed_patient')
            self.assertEqual(target[0]['filter_action'], 'value_parse')
        self.assertTrue(all(r['filter_action'] == 'context_only' for r in initial))

    def test_dose_goal_reference_and_family_are_not_new_observations(self):
        for text in ['Take potassium 20 mEq PO BID.',
                     'Docusate Sodium 100 mg Capsule PO daily.',
                     'Keep sodium 145 for now.',
                     'If sodium 145, call the clinic.',
                     'Creatinine Ref Range: 0.6-1.2 mg/dL.',
                     'Mother had sodium 140.',
                     'Sodium pending.']:
            with self.subTest(text=text):
                self.assertEqual(self.process(text), [])

    def test_hard_reject_and_retained_drug_are_not_overwritten(self):
        for text, span, action, category in [
            ('sodium 140.', 'sodium', 'reject_candidate', 'lab_result_or_value'),
            ('Docusate Sodium 100.', 'Docusate Sodium', 'keep_candidate', 'medication_or_substance')]:
            with self.subTest(text=text):
                initial = existing(text, span, action, category)
                self.assertEqual(self.process(text, [initial]), [initial])

    def test_new_alias_has_original_offsets_and_existing_identifier(self):
        text = 'Labs: WBC: 0.'
        result = self.process(text)
        self.assertEqual(len(result), 1)
        row = result[0]
        self.assertEqual(text[row['span_start']:row['span_end']], 'WBC')
        self.assertEqual(float(row['numeric_value']), 0)
        self.assertEqual(row['concept_id'], overlay.TARGET_CONCEPTS['wbc']['concept_id'])
        self.assertEqual(row['measurement_policy'], 'local_v1')

    def test_legacy_alias_pass_preserves_parser_but_respects_protected_spans(self):
        text = 'Docusate Sodium 100. Salt tablets were started when his Na was 130.'
        drug = existing(text, 'Docusate Sodium', 'keep_candidate', 'medication_or_substance')
        result = self.process(text, [drug])
        self.assertIn(drug, result)
        self.assertFalse(any(row['span'] == 'Sodium' for row in result))
        self.assertTrue(any(row['span'] == 'Na' and row.get('numeric_value') == '130'
                            for row in result))
        legacy = self.process(text, [drug], 'legacy')
        self.assertTrue(any(row['span'] == 'Sodium' for row in legacy))

    def test_no_value_is_not_resurrected_and_bad_offsets_abstain(self):
        text = 'Sodium discussed.'
        initial = existing(text, 'Sodium')
        self.assertEqual(self.process(text, [initial]), [initial])
        bad = dict(initial, span_start=1)
        result = self.process(text, [bad])
        self.assertEqual(result[0]['span_start'], 1)
        self.assertEqual(result[0]['measurement_scope_abstention'], 'source_alignment')
        self.assertEqual(result[0]['filter_action'], 'context_only')

    def test_cli_recovers_zero_linker_note_without_gold_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes, candidates = root/'notes.jsonl.gz', root/'candidates.jsonl.gz'
            with gzip.open(notes, 'wt') as handle:
                handle.write(json.dumps(dict(row_id='N', text='Labs: sodium 139.'))+'\n')
            with gzip.open(candidates, 'wt'):
                pass
            for policy, expected in [('legacy', 0), ('local_v1', 1)]:
                out = root/policy
                subprocess.run([sys.executable, str(SCRIPTS/'add_medcat_measurement_overlay.py'),
                    '--notes-jsonl-gz', str(notes), '--candidate-jsonl', str(candidates),
                    '--output-dir', str(out), '--summary-json', str(root/(policy+'.json')),
                    '--measurement-policy', policy], check=True, capture_output=True,
                    env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
                with gzip.open(out/'medcat_candidates.jsonl.gz', 'rt') as handle:
                    result = [json.loads(line) for line in handle if line.strip()]
                self.assertEqual(len(result), expected)
                if result:
                    self.assertEqual(float(result[0]['numeric_value']), 139)

    def test_temporal_when_does_not_remove_existing_observed_value(self):
        text = 'Salt tablets were started when his Na was 130.'
        initial = existing(text, 'Salt', category='other')
        before = self.process(text, [initial], 'legacy')
        after = self.process(text, [initial])
        before_na = [r for r in before if r['span'] == 'Na' and r.get('numeric_value') == '130']
        self.assertEqual(len(before_na), 1)
        self.assertIn(before_na[0], after)

    def test_existing_value_and_status_are_preserved(self):
        text = 'URINE pH-8.0. Sodium 123.'
        initial = existing(text, 'URINE', category='other')
        before = self.process(text, [initial], 'legacy')
        after = self.process(text, [initial])
        numeric = [r for r in before if r.get('filter_action') == 'value_parse']
        self.assertTrue(numeric)
        for row in numeric:
            self.assertIn(row, after)


if __name__ == '__main__':
    unittest.main()
