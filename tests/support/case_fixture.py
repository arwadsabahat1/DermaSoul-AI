"""Synthetic review history for disposable load environments only."""
from datetime import datetime, timedelta, timezone

from app.models import Consultation
from app.models.doctor_review import DoctorReview, ReviewNotification
from app.models.doctor_workflow import ReviewQuestion


def seed_cases(environment, users, cases_per_user):
    if not 0 <= cases_per_user <= 20 or not environment.schema.startswith("dermasoul_verification_"):
        raise ValueError("Case load fixtures require a disposable PostgreSQL schema")
    timestamp = datetime.now(timezone.utc) - timedelta(days=1)
    with environment.sessions() as db:
        for user in range(users):
            for case in range(cases_per_user):
                identifier = f"load{user}-case{case}"
                db.add(Consultation(id=identifier, user_id=f"load{user}", image_filename="sample.png",
                    symptoms="Synthetic test symptoms", predicted_disease="Eczema", disease_confidence=.7,
                    disease_confidence_level="Moderate", predicted_skin_type="Dry", skin_type_confidence=.8,
                    skin_type_confidence_level="High", risk_level="Moderate", doctor_warning="Synthetic test guidance."))
        db.flush()
        for user in range(users):
            for case in range(cases_per_user):
                identifier = f"load{user}-case{case}"
                db.add(DoctorReview(id=identifier, consultation_id=identifier, patient_id=f"load{user}",
                    dermatologist_id="doctor-profile", doctor_user_id="doctor", doctor_name="Dr Synthetic Test",
                    patient_name="Synthetic Test Patient", status="reviewed", consented_at=timestamp,
                    accepted_at=timestamp, started_at=timestamp, reviewed_at=timestamp))
        db.flush()
        for user in range(users):
            for case in range(cases_per_user):
                identifier = f"load{user}-case{case}"
                db.add(ReviewQuestion(review_id=identifier, question="Synthetic test question"))
                db.add(ReviewNotification(review_id=identifier, recipient_id=f"load{user}", kind="review_received",
                                          email_status="disabled", event_key="synthetic-load"))
        db.commit()
