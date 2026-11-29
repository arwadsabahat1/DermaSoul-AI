"""Appointment pages keep bounded queries and patient/withdrawal boundaries."""
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from sqlalchemy import event

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment
from session_helpers import SessionTestClient,session_headers
from app.models import Consultation
from app.models.doctor_review import DoctorReview
from app.models.doctor_workflow import AppointmentSlot,ReviewAppointment
from app.services.session_service import now


class AppointmentQueryTests(unittest.TestCase):
    def setUp(self):
        self.environment=IsolatedEnvironment(postgres_url=os.environ.get("DERMASOUL_TEST_POSTGRES"),users=0,include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.client=SessionTestClient(self.environment.app);self.addCleanup(self.client.close)
        self.headers={owner:session_headers(self.environment.sessions,owner) for owner in ("patient","doctor","other")}
        with self.environment.sessions() as db:
            for index in range(12):
                identifier=f"appointment-{index}"
                db.add(Consultation(id=identifier,user_id="patient",image_filename="sample.png",symptoms="Synthetic rash",predicted_disease="Eczema",
                    disease_confidence=.7,disease_confidence_level="Moderate",predicted_skin_type="Dry",skin_type_confidence=.8,skin_type_confidence_level="High",risk_level="Moderate",doctor_warning="Synthetic guidance"))
            db.flush()
            for index in range(12):
                identifier=f"appointment-{index}";start=now()+timedelta(days=2,minutes=index*30)
                db.add(DoctorReview(id=identifier,consultation_id=identifier,patient_id="patient",dermatologist_id="doctor-profile",doctor_user_id="doctor",
                    doctor_name="Synthetic doctor",patient_name="Synthetic patient",status="withdrawn" if index==0 else "accepted"))
                db.add(AppointmentSlot(id=identifier,dermatologist_id="doctor-profile",doctor_user_id="doctor",starts_at=start,ends_at=start+timedelta(minutes=30),mode="video"))
            db.flush()
            for index in range(12):
                identifier=f"appointment-{index}"
                db.add(ReviewAppointment(id=identifier,review_id=identifier,slot_id=identifier,patient_id="patient",patient_note="Synthetic private note",doctor_note="Synthetic feedback"))
            db.commit()

    def test_page_select_count_is_constant_and_pagination_is_preserved(self):
        counts=[]
        for limit in (1,12):
            statements=[]
            def capture(_connection,_cursor,statement,*_):
                if statement.lstrip().upper().startswith("SELECT"):statements.append(statement)
            event.listen(self.environment.engine,"after_cursor_execute",capture)
            try: response=self.client.get(f"/api/doctor-reviews/appointments?limit={limit}",headers=self.headers["patient"])
            finally:event.remove(self.environment.engine,"after_cursor_execute",capture)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()["total"],12);self.assertEqual(len(response.json()["items"]),limit)
            counts.append(len(statements))
        self.assertEqual(counts[0],counts[1]);self.assertLessEqual(counts[1],5)

    def test_other_patient_cannot_list_appointments(self):
        response=self.client.get("/api/doctor-reviews/appointments",headers=self.headers["other"])
        self.assertEqual(response.status_code,200);self.assertEqual(response.json(),{"total":0,"items":[]})

    def test_withdrawn_notes_remain_private_to_patient(self):
        doctor=self.client.get("/api/doctor-reviews/appointments?scope=doctor",headers=self.headers["doctor"])
        patient=self.client.get("/api/doctor-reviews/appointments",headers=self.headers["patient"])
        self.assertEqual(doctor.status_code,200);self.assertEqual(patient.status_code,200)
        hidden=next(row for row in doctor.json()["items"] if row["id"]=="appointment-0")
        owned=next(row for row in patient.json()["items"] if row["id"]=="appointment-0")
        self.assertEqual((hidden["patient_note"],hidden["doctor_note"],hidden["patient_name"]),("","","Sharing ended"))
        self.assertEqual(owned["patient_note"],"Synthetic private note")
