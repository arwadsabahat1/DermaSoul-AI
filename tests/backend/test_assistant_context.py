"""Owner-only assistant reads using temporary SQLite storage, synthetic users and mocked mail."""
import unittest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
import test_doctor_reviews as previous
from app.middleware.private_responses import PrivateResponsesMiddleware
from app.models import Consultation, User
from app.schemas.assistant_context_schema import AssistantAssessmentContext


class AssistantContextTests(unittest.TestCase):
    setUpClass = classmethod(previous.DoctorReviewTests.setUpClass.__func__)
    consultation = previous.DoctorReviewTests.consultation
    approve = previous.DoctorReviewTests.approve
    headers = previous.DoctorReviewTests.headers

    def setUp(self):
        previous.DoctorReviewTests.setUp(self)
        self.client = TestClient(PrivateResponsesMiddleware(self.app))
        self.addCleanup(self.client.close)

    def get(self, path='/case1/assistant-context', actor='patient'):
        return self.client.get('/api/consultations' + path, headers=self.headers(actor))

    def test_projection_is_owned_minimal_private_and_does_not_modify_assessment(self):
        with self.sessions() as db:
            before = dict(db.execute(text("SELECT * FROM consultations WHERE id='case1'")).mappings().one())
        statements = []
        def track(_connection, _cursor, statement, _params, _context, _many):
            if 'consultations' in statement and statement.lstrip().upper().startswith('SELECT'):
                statements.append(statement)
        event.listen(self.engine, 'before_cursor_execute', track)
        try:
            result = self.get()
        finally:
            event.remove(self.engine, 'before_cursor_execute', track)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(set(result.json()), set(AssistantAssessmentContext.model_fields))
        self.assertEqual(result.json()['disease_confidence'], .72)
        self.assertIn('no-store', result.headers['cache-control'])
        for private in ('"symptoms":', '"medical_history":', 'image_filename', 'Itching on forearm', 'PRIVATE PROFILE', 'trace_id', 'hashed_password'):
            self.assertNotIn(private, result.text)
        self.assertEqual(len(statements), 1)
        selected_columns = statements[0].split('FROM')[0]
        self.assertNotIn('symptoms', selected_columns)
        self.assertNotIn('medical_history', selected_columns)
        with self.sessions() as db:
            after = dict(db.execute(text("SELECT * FROM consultations WHERE id='case1'")).mappings().one())
        self.assertEqual(before, after)
        self.mail.assert_not_called()

    def test_other_patient_doctors_and_admin_have_no_ownership_bypass(self):
        for actor in ('other', 'doctor', 'doctor2', 'admin'):
            result = self.get(actor=actor)
            self.assertEqual(result.status_code, 404, (actor, result.text))
            self.assertEqual(result.json(), {'detail':'Assessment unavailable.'})
        self.assertEqual(self.get('/missing/assistant-context').json(), self.get(actor='other').json())
        self.assertIn(self.client.get('/api/consultations/case1/assistant-context').status_code, (401,403))

    def test_picker_paginates_dates_only_for_owner(self):
        page = self.get('/assistant-selection').json()
        self.assertEqual({row['id'] for row in page['items']}, {'case1','unshared'})
        self.assertTrue(all(set(row) == {'id','created_at'} for row in page['items']))
        self.assertEqual(self.get('/assistant-selection', 'admin').json(), {'items':[], 'total':0})
        self.assertEqual(self.get('/assistant-selection?offset=-1').status_code, 422)
        with self.sessions() as db:
            db.add_all(self.consultation(f'extra-{index}') for index in range(12)); db.commit()
        first = self.get('/assistant-selection').json()
        second = self.get('/assistant-selection?offset=10').json()
        self.assertEqual(first['total'], 14); self.assertEqual(len(first['items']), 10)
        self.assertEqual(len(second['items']), 4)
        self.assertFalse({row['id'] for row in first['items']} & {row['id'] for row in second['items']})

    def test_deleted_and_inactive_context_cannot_be_read(self):
        self.assertEqual(self.get().status_code, 200)
        with self.sessions() as db:
            db.delete(db.get(Consultation, 'case1')); db.commit()
        self.assertEqual(self.get().status_code, 404)
        with self.sessions() as db:
            db.get(User, 'patient').is_active = False; db.commit()
        self.assertIn(self.get('/unshared/assistant-context').status_code, (401,403))

    def test_invalid_model_scores_are_unavailable_not_invented_probabilities(self):
        for value in (float('nan'), float('inf'), -1, 72, True, '0.72'):
            self.assertIsNone(AssistantAssessmentContext.valid_model_score(value))
        self.assertEqual(AssistantAssessmentContext.valid_model_score(.72), .72)


if __name__ == '__main__':
    unittest.main()
