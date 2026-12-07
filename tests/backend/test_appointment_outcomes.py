"""Past appointment outcomes: isolated HTTP, authorization and timeline checks."""
import unittest
from datetime import datetime, timedelta
from unittest import mock

import test_review_workflow as workflow
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.models.doctor_workflow import ReviewAppointment, ReviewAudit
from app.services import appointment_service


class AppointmentOutcomeTests(unittest.TestCase):
    setUpClass = classmethod(workflow.ReviewWorkflowTests.setUpClass.__func__)
    setUp = workflow.ReviewWorkflowTests.setUp
    headers = workflow.ReviewWorkflowTests.headers
    consultation = workflow.ReviewWorkflowTests.consultation
    approve = workflow.ReviewWorkflowTests.approve
    create = workflow.ReviewWorkflowTests.create
    publish = workflow.ReviewWorkflowTests.publish
    post = workflow.ReviewWorkflowTests.post
    accept = workflow.ReviewWorkflowTests.accept
    slot = workflow.ReviewWorkflowTests.slot
    book = workflow.ReviewWorkflowTests.book
    appointment_status = workflow.ReviewWorkflowTests.appointment_status

    def booked(self, confirmed=False):
        self.accept()
        slot = self.slot().json()
        response = self.book(slot['id'])
        self.assertEqual(response.status_code, 201, response.text)
        row = response.json()
        if confirmed:
            self.assertEqual(self.appointment_status(row['id'], 'confirmed').status_code, 200)
        self.ended_at = appointment_service.utc(datetime.fromisoformat(slot['ends_at'].replace('Z', '+00:00')))
        return row

    def close(self, identifier, status, actor='doctor', note=''):
        with mock.patch.object(appointment_service, 'now', return_value=self.ended_at):
            return self.appointment_status(identifier, status, actor, note)

    def assert_recorded_once(self, identifier, outcome):
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewAppointment, identifier).status, outcome)
            self.assertEqual(db.query(ReviewAudit).filter_by(action='appointment.'+outcome, resource_id=identifier).count(), 1)
            notice = db.query(ReviewNotification).filter_by(kind='appointment_'+outcome).one()
            self.assertEqual(notice.recipient_id, 'patient')
        timeline = self.client.get(self.url+'/timeline', headers=self.headers('patient'))
        self.assertEqual(timeline.status_code, 200, timeline.text)
        self.assertEqual(sum(item['kind']=='appointment_'+outcome for item in timeline.json()['items']), 1)

    def test_past_unconfirmed_request_can_expire_without_deletion(self):
        row = self.booked()
        response = self.close(row['id'], 'expired', note='The scheduled time passed without confirmation.')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['doctor_note'], 'The scheduled time passed without confirmation.')
        self.assert_recorded_once(row['id'], 'expired')
        with self.sessions() as db:
            self.assertEqual(db.get(DoctorReview, self.case_id).status, 'accepted')

    def test_confirmed_visit_can_be_marked_not_attended(self):
        row = self.booked(confirmed=True)
        response = self.close(row['id'], 'not_attended')
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_recorded_once(row['id'], 'not_attended')

    def test_confirmed_visit_can_still_be_completed(self):
        row = self.booked(confirmed=True)
        self.assertEqual(self.close(row['id'], 'completed').status_code, 200)
        self.assert_recorded_once(row['id'], 'completed')

    def test_future_or_in_progress_cannot_be_closed(self):
        for confirmed, outcome in ((False, 'expired'), (True, 'not_attended')):
            with self.subTest(outcome=outcome):
                if confirmed:
                    self.assertEqual(self.appointment_status(row['id'], 'confirmed').status_code, 200)
                else:
                    row = self.booked()
                for moment in (self.ended_at - timedelta(days=1), self.ended_at - timedelta(minutes=1)):
                    with mock.patch.object(appointment_service, 'now', return_value=moment):
                        self.assertEqual(self.appointment_status(row['id'], outcome).status_code, 409)

    def test_patient_and_other_accounts_cannot_assign_outcomes(self):
        row = self.booked()
        for actor, expected in (('patient', 403), ('other', 404), ('doctor2', 404), ('admin', 404)):
            with self.subTest(actor=actor):
                self.assertEqual(self.close(row['id'], 'expired', actor).status_code, expected)
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewAppointment, row['id']).status, 'requested')

    def test_confirmed_cannot_expire_and_unconfirmed_cannot_be_not_attended(self):
        row = self.booked()
        self.assertEqual(self.close(row['id'], 'not_attended').status_code, 409)
        self.assertEqual(self.appointment_status(row['id'], 'confirmed').status_code, 200)
        self.assertEqual(self.close(row['id'], 'expired').status_code, 409)

    def test_repeated_close_is_idempotent_and_cannot_change_terminal_outcome(self):
        row = self.booked()
        self.assertEqual(self.close(row['id'], 'expired').status_code, 200)
        self.assertEqual(self.close(row['id'], 'expired').status_code, 200)
        self.assert_recorded_once(row['id'], 'expired')
        for status in ('confirmed', 'cancelled', 'completed', 'not_attended'):
            self.assertEqual(self.close(row['id'], status).status_code, 409)

    def test_patient_can_read_but_cannot_rewrite_terminal_outcome(self):
        row = self.booked(confirmed=True)
        self.assertEqual(self.close(row['id'], 'not_attended').status_code, 200)
        response = self.client.get('/api/doctor-reviews/appointments', headers=self.headers('patient'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['items'][0]['status'], 'not_attended')
        self.assertEqual(self.close(row['id'], 'not_attended', 'patient').status_code, 403)

    def test_withdrawn_case_cannot_have_outcome_changed_by_doctor(self):
        row = self.booked()
        self.assertEqual(self.client.post(self.url+'/withdraw', headers=self.headers('patient')).status_code, 200)
        self.assertEqual(self.close(row['id'], 'expired').status_code, 404)

    def test_revoked_doctor_cannot_close_past_request(self):
        row = self.booked()
        with self.sessions() as db:
            access_id = db.query(DoctorAccess).filter_by(user_id='doctor').one().id
        response = self.client.delete('/api/doctor-reviews/admin/access/'+access_id, headers=self.headers('admin'))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(self.close(row['id'], 'expired').status_code, (403, 404))


if __name__ == '__main__':
    unittest.main()
