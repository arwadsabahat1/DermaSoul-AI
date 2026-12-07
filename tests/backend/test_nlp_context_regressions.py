"""Synthetic triage regressions: no database, model loads, downloads or email."""
import unittest
from unittest import mock

from app.services import nlp_entities_service, nlp_service
from app.services.nlp_negation_service import has_affirmed_term
from app.services.nlp_pipeline import refresh_urgency, run_nlp_pipeline
from app.services.red_flag_service import calculate_risk_level, detect_red_flags


def assess(narrative, history=None, legacy=False):
    flags = detect_red_flags(narrative, history)
    with mock.patch.object(nlp_entities_service, '_model_entities', return_value=None):
        if legacy:
            with mock.patch.object(nlp_service, 'run_nlp_pipeline', side_effect=RuntimeError('synthetic failure')):
                result = nlp_service.analyze_symptom_text(narrative, medical_history=history, severity_input='mild', red_flags=flags)
        else:
            result = run_nlp_pipeline(symptoms_text=narrative, medical_history=history,
                supplied_duration=None, supplied_severity='mild', risk_level='Uncertain', red_flags=flags)
    risk = calculate_risk_level('Acne', 0.9, flags, result['inferred_severity'], result['urgency_class'])
    refresh_urgency(result, text='\n'.join([narrative, history or '']), red_flags=flags, risk_level=risk)
    return result, flags, risk


class NegatedListTests(unittest.TestCase):
    def test_comma_separated_denials_do_not_raise_risk(self):
        for denial in ('No itching, pain or fever.', 'No itching, pain, or fever.',
                       'No itching, pain, fever, pus or bleeding.',
                       'Patient denies fever, chills, pus and severe pain.',
                       'No evidence of fever, chills, pus or severe pain.'):
            with self.subTest(denial=denial):
                result, flags, risk = assess(denial + ' Dry patch on my arm for 3 days.')
                self.assertEqual(flags, [])
                self.assertNotEqual(risk, 'High')
                self.assertFalse(set(result['extracted_symptoms']) & {'itching', 'pain', 'fever', 'pus_or_discharge', 'bleeding'})

    def test_severity_and_urgency_respect_denied_list(self):
        result, flags, risk = assess('No fever, severe pain or difficulty breathing.')
        self.assertEqual((flags, risk, result['urgency_class']), ([], 'Low to Moderate', 'low'))
        self.assertEqual(result['inferred_severity'], 'mild')

    def test_current_warning_after_contrast_or_new_assertion_survives(self):
        for text, flag in (
            ('No itching or pain, but fever now.', 'fever_with_skin_issue'),
            ('No itching, however severe pain now.', 'severe_pain'),
            ('No fever, I have severe pain.', 'severe_pain'),
            ('No fever, and I have severe pain.', 'severe_pain'),
            ('No itching, fever is present.', 'fever_with_skin_issue'),
            ('No fever; bleeding now.', 'bleeding_lesion'),
            ('No fever\nDifficulty breathing.', 'breathing_or_face_swelling'),
            ('No fever in the morning, fever returned tonight.', 'fever_with_skin_issue'),
            ('No fever, severe pain now.', 'severe_pain'),
        ):
            with self.subTest(text=text):
                result, flags, risk = assess(text)
                self.assertIn(flag, flags)
                self.assertEqual((risk, result['urgency_class']), ('High', 'high'))

    def test_repeat_can_be_denied_then_affirmed(self):
        result, flags, _ = assess('No itching, pain or fever earlier, but fever now.')
        self.assertIn('fever', result['extracted_symptoms'])
        self.assertIn('fever_with_skin_issue', flags)

    def test_whole_word_matching_is_unchanged(self):
        self.assertFalse(has_affirmed_term('I have lupus and push a door.', 'pus'))

    def test_legacy_fallback_respects_denied_lists(self):
        result, flags, risk = assess('No fever, severe pain or bleeding. Itchy rash.', legacy=True)
        self.assertEqual(flags, [])
        self.assertNotEqual(risk, 'High')
        self.assertFalse(set(result['extracted_symptoms']) & {'fever', 'pain', 'bleeding'})


class ResolvedHistoryTests(unittest.TestCase):
    def test_resolved_old_symptoms_do_not_become_current(self):
        for history in (
            'Severe pain and high fever 5 years ago, resolved.',
            'Had severe pain and high fever five years ago, now resolved.',
            'Previous severe pain and fever have resolved.',
            'Severe pain and high fever last year, fully recovered.',
        ):
            with self.subTest(history=history):
                result, flags, risk = assess('Itchy rash on my arm for 3 days.', history)
                self.assertEqual(flags, [])
                self.assertNotEqual(risk, 'High')
                self.assertNotEqual(result['inferred_severity'], 'severe')
                self.assertFalse(set(result['extracted_symptoms']) & {'pain', 'fever'})
                self.assertIn('itching', result['extracted_symptoms'])

    def test_resolved_history_in_narrative_has_same_behavior(self):
        result, flags, risk = assess('Severe pain and fever 5 years ago, resolved. Itchy rash on my arm now.')
        self.assertEqual(flags, [])
        self.assertNotEqual(risk, 'High')
        self.assertNotIn('fever', result['extracted_symptoms'])

    def test_ongoing_uncertain_or_unresolved_history_keeps_warning(self):
        for history in (
            'Difficulty breathing yesterday.',
            'Severe pain and high fever 5 years ago, not resolved.',
            'Had severe pain and fever; it has never resolved.',
            'Had high fever five years ago, still present.',
            'History of severe pain.',
            'Had fever 5 years ago, resolved, but difficulty breathing now.',
            'High fever 5 years ago resolved, and severe pain has returned.',
            'Had fever 5 years ago, resolved, and I have severe pain.',
            'Had fever 5 years ago, resolved and severe pain now.',
            'Had fever 5 years ago, resolved, severe pain now.',
            'Had fever 5 years ago, possibly resolved.',
            'Had fever 5 years ago, may have resolved.',
            'Had fever 5 years ago, has not in fact fully resolved.',
            'Had fever 5 years ago, resolved?',
        ):
            with self.subTest(history=history):
                result, flags, risk = assess('Itchy rash.', history)
                self.assertTrue(flags)
                self.assertEqual((risk, result['urgency_class']), ('High', 'high'))

    def test_current_symptom_survives_same_symptom_in_resolved_history(self):
        result, flags, risk = assess('High fever and rash now.', 'High fever 5 years ago, resolved.')
        self.assertIn('fever', result['extracted_symptoms'])
        self.assertIn('fever_with_skin_issue', flags)
        self.assertEqual(risk, 'High')

    def test_temporality_is_recorded_without_removing_entity_evidence(self):
        result, _, _ = assess('Itchy rash.', 'High fever 5 years ago, resolved.')
        fever = [e for e in result['clinical_entities'] if e['normalized'] == 'fever']
        self.assertTrue(fever)
        self.assertTrue(all(e.get('temporality') == 'historical_resolved' for e in fever))

    def test_legacy_fallback_respects_resolved_history(self):
        result, flags, risk = assess('Itchy rash for 3 days.', 'Severe pain and fever 5 years ago, resolved.', legacy=True)
        self.assertEqual(flags, [])
        self.assertNotEqual(risk, 'High')
        self.assertFalse(set(result['extracted_symptoms']) & {'pain', 'fever'})

    def test_resolved_history_does_not_supply_current_duration_or_body_location(self):
        result, _, _ = assess('Itchy rash.', 'Severe pain on arm 5 years ago, resolved.')
        self.assertIsNone(result['extracted_duration'])
        self.assertTrue(any('body area' in q for q in result['followup_candidates']))


if __name__ == '__main__':
    unittest.main()
