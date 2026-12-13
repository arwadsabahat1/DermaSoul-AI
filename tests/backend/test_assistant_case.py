"""Isolated synthetic workflow metadata and participant authorization checks."""
import unittest
from datetime import timedelta
from fastapi.testclient import TestClient
from sqlalchemy import event, text
import test_doctor_reviews as previous
from app.middleware.private_responses import PrivateResponsesMiddleware
from app.config import settings
from app.models.auth_session import AuthSession
from app.services.session_service import digest
from app.models import Dermatologist, User
from app.models.doctor_review import DoctorAccess, DoctorReview
from app.models.doctor_workflow import AppointmentSlot, ReviewAppointment, ReviewQuestion
from app.schemas.assistant_case_schema import AssistantCaseContext
from app.services.doctor_review_service import now


class AssistantCaseTests(unittest.TestCase):
    setUpClass = classmethod(previous.DoctorReviewTests.setUpClass.__func__)
    consultation = previous.DoctorReviewTests.consultation
    approve = previous.DoctorReviewTests.approve
    create = previous.DoctorReviewTests.create
    headers = previous.DoctorReviewTests.headers

    def setUp(self):
        previous.DoctorReviewTests.setUp(self)
        self.case_id = self.create().json()['id']
        self.client = TestClient(PrivateResponsesMiddleware(self.app))
        self.addCleanup(self.client.close)
        self.mail.reset_mock()

    def get(self, actor='patient', path=None):
        return self.client.get('/api/doctor-reviews' + (path or f'/cases/{self.case_id}/assistant-context'), headers=self.headers(actor))

    def populate(self):
        with self.sessions() as db:
            case = db.get(DoctorReview, self.case_id)
            case.status, case.assessment, case.advice = 'reviewed', 'PRIVATE CLINICAL FEEDBACK', 'PRIVATE ADVICE'
            case.reviewed_at = now()
            db.add(ReviewQuestion(id='unanswered',review_id=self.case_id,question='PRIVATE QUESTION'))
            db.add(ReviewQuestion(id='answered',review_id=self.case_id,question='PRIVATE OTHER QUESTION',answer='PRIVATE ANSWER'))
            for index, status in enumerate(['requested','confirmed','declined','cancelled','completed','expired','not_attended']):
                start = now()+timedelta(days=index+1)
                db.add(AppointmentSlot(id=f'slot-{index}',dermatologist_id='doc1',doctor_user_id='doctor',starts_at=start,ends_at=start+timedelta(minutes=30),mode='video',location='PRIVATE VIDEO LINK'))
                db.flush()
                db.add(ReviewAppointment(id=f'appt-{index}',review_id=self.case_id,slot_id=f'slot-{index}',patient_id='patient',status=status,patient_note='PRIVATE BOOKING NOTE',doctor_note='PRIVATE APPOINTMENT ADVICE'))
            db.commit()

    def test_minimal_projection_counts_bounded_appointments_and_no_business_writes(self):
        self.populate()
        with self.sessions() as db:
            before = {table:list(db.execute(text(f'SELECT * FROM {table}')).mappings()) for table in ('doctor_reviews','review_questions','review_appointments','review_audit','review_notifications')}
        statements=[]
        def track(_c,_cursor,statement,_params,_context,_many):
            statements.append(statement)
        event.listen(self.engine,'before_cursor_execute',track)
        try:
            result=self.get()
        finally:
            event.remove(self.engine,'before_cursor_execute',track)
        self.assertEqual(result.status_code,200,result.text)
        body=result.json()
        self.assertEqual(set(body),set(AssistantCaseContext.model_fields))
        self.assertEqual(body['viewer_role'],'patient')
        self.assertEqual(body['unanswered_questions'],1)
        self.assertTrue(body['doctor_available']);self.assertTrue(body['has_feedback'])
        self.assertEqual(body['appointment_total'],7);self.assertEqual(len(body['appointments']),5)
        self.assertEqual([row['status'] for row in body['appointments'][:2]],['requested','confirmed'])
        self.assertTrue(body['created_at'].endswith('Z'));self.assertTrue(body['appointments'][0]['starts_at'].endswith('Z'))
        self.assertIn('no-store',result.headers['cache-control'])
        for private in ('PRIVATE','patient_name','doctor_name','patient_message','consultation_id','patient_id','doctor_user_id','"assessment":','"advice":','"question":','location','photo'):
            self.assertNotIn(private,result.text)
        case_reads=[sql for sql in statements if sql.lstrip().upper().startswith('SELECT') and 'doctor_reviews' in sql]
        self.assertLessEqual(len(case_reads),4)
        self.assertTrue(all('doctor_reviews.advice' not in sql and 'doctor_reviews.patient_message' not in sql for sql in case_reads))
        with self.sessions() as db:
            after={table:list(db.execute(text(f'SELECT * FROM {table}')).mappings()) for table in before}
        self.assertEqual(before,after);self.mail.assert_not_called()

    def test_patient_assigned_doctor_only_and_uniform_missing_response(self):
        self.assertEqual(self.get('doctor').json()['viewer_role'],'doctor')
        for actor in ('other','doctor2','admin'):
            result=self.get(actor);self.assertEqual(result.status_code,404,result.text)
            self.assertEqual(result.json(),{'detail':'Shared case unavailable.'})
        self.assertEqual(self.get(path='/cases/missing/assistant-context').json(),self.get('other').json())
        self.assertIn(self.client.get(f'/api/doctor-reviews/cases/{self.case_id}/assistant-context').status_code,(401,403))

    def test_cookie_session_reads_are_private_and_revocation_rejects_replay(self):
        secret=self.headers('patient')['Authorization'].removeprefix('Bearer ')
        self.client.cookies.set(settings.session_cookie_name,secret)
        path=f'/api/doctor-reviews/cases/{self.case_id}/assistant-context'
        result=self.client.get(path)
        self.assertEqual(result.status_code,200,result.text)
        self.assertIn('no-store',result.headers['cache-control'])
        self.assertNotIn(secret,result.text)
        with self.sessions() as db:
            session=db.query(AuthSession).filter_by(secret_hash=digest(secret)).one()
            session.revoked_at=now();db.commit()
        replay=self.client.get(path)
        self.assertEqual(replay.status_code,401,replay.text)
        self.assertIn('no-store',replay.headers['cache-control'])

    def test_unpublished_text_does_not_claim_published_feedback(self):
        with self.sessions() as db:
            case=db.get(DoctorReview,self.case_id);case.status='in_review';case.assessment='PRIVATE UNPUBLISHED TEXT';db.commit()
        result=self.get();self.assertEqual(result.status_code,200,result.text)
        self.assertFalse(result.json()['has_feedback']);self.assertNotIn('PRIVATE',result.text)

    def test_access_is_rechecked_after_related_reads(self):
        changed=False
        def withdraw_during_read(connection,_cursor,statement,_params,_context,_many):
            nonlocal changed
            if not changed and statement.lstrip().upper().startswith('SELECT') and 'appointment_slots.starts_at' in statement:
                changed=True
                connection.execute(text("UPDATE doctor_reviews SET status='withdrawn' WHERE id=:case_id"),{'case_id':self.case_id})
        event.listen(self.engine,'before_cursor_execute',withdraw_during_read)
        try:
            result=self.get()
        finally:
            event.remove(self.engine,'before_cursor_execute',withdraw_during_read)
        self.assertTrue(changed);self.assertEqual(result.status_code,404,result.text)

    def test_withdrawal_deletion_and_revocation_remove_access_on_the_next_read(self):
        self.assertEqual(self.get('doctor').status_code,200)
        with self.sessions() as db:
            access=db.query(DoctorAccess).filter_by(user_id='doctor').one();access.is_active=False;db.commit()
        self.assertEqual(self.get('doctor').status_code,404)
        self.assertFalse(self.get().json()['doctor_available'])
        self.assertEqual(self.get('doctor','/assistant-selection?scope=received').json()['items'],[])
        with self.sessions() as db:
            db.get(DoctorReview,self.case_id).status='withdrawn';db.commit()
        for actor in ('patient','doctor'):
            self.assertEqual(self.get(actor).status_code,404)
        self.assertEqual(self.get(path='/assistant-selection').json()['items'],[])
        with self.sessions() as db:
            db.delete(db.get(DoctorReview,self.case_id));db.commit()
        self.assertEqual(self.get().status_code,404)

    def test_active_account_listing_and_approval_requirements_are_enforced(self):
        with self.sessions() as db:
            db.get(Dermatologist,'doc1').is_active=False;db.commit()
        self.assertEqual(self.get('doctor').status_code,404)
        self.assertFalse(self.get().json()['doctor_available'])
        with self.sessions() as db:
            db.get(Dermatologist,'doc1').is_active=True;db.get(User,'doctor').is_active=False;db.commit()
        self.assertFalse(self.get().json()['doctor_available'])
        self.assertIn(self.get('doctor').status_code,(401,403))
        with self.sessions() as db:
            db.get(User,'patient').is_active=False;db.commit()
        self.assertIn(self.get().status_code,(401,403))

    def test_picker_is_participant_scoped_minimal_stable_and_paginated(self):
        for actor,scope,expected in [('patient','sent',1),('doctor','received',1),('doctor','sent',0),('other','sent',0),('doctor2','received',0),('admin','received',0)]:
            result=self.get(actor,f'/assistant-selection?scope={scope}')
            self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()['total'],expected)
            self.assertTrue(all(set(row)=={'id','created_at','status'} for row in result.json()['items']))
        self.assertEqual(self.get(path='/assistant-selection?offset=-1').status_code,422)
        self.assertEqual(self.get(path='/assistant-selection?scope=admin').status_code,422)
        with self.sessions() as db:
            for index in range(12):
                db.add(self.consultation(f'new-{index}'));db.flush()
                db.add(DoctorReview(id=f'new-review-{index}',consultation_id=f'new-{index}',patient_id='patient',dermatologist_id='doc1',doctor_user_id='doctor',doctor_name='Private doctor',patient_name='Private patient',status='pending'))
            db.commit()
        first=self.get(path='/assistant-selection').json();second=self.get(path='/assistant-selection?offset=10').json()
        self.assertEqual(first['total'],13);self.assertEqual(len(first['items']),10);self.assertEqual(len(second['items']),3)
        self.assertFalse({row['id'] for row in first['items']} & {row['id'] for row in second['items']})


if __name__ == '__main__':
    unittest.main()
