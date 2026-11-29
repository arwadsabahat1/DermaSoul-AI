from fastapi import HTTPException
from sqlalchemy import func

from app.models.doctor_review import DoctorReview
from app.models.doctor_workflow import ReviewQuestion, ReviewAddendum, ReviewProgress, ReviewAppointment
from app.services.doctor_review_service import active_access, authorised_case, now
from app.services.review_events import audit, event

OPEN_STATUSES = {"accepted", "in_review", "reviewed"}


def collaboration_case(db, case_id, user, *, doctor_only=False):
    existing = db.get(DoctorReview, case_id)
    if not existing:
        raise HTTPException(404, "Review request not found or access has ended.")
    # Lock the assigned permission before the case, matching revoke and appointment operations.
    if existing.patient_id == user.id:
        access = active_access(db, dermatologist_id=existing.dermatologist_id, lock=True)
        if not access or access.user_id != existing.doctor_user_id:
            raise HTTPException(409, "The assigned doctor is unavailable. Existing records remain visible to you.")
    case = authorised_case(db, case_id, user, lock=True)
    if doctor_only and (case.doctor_user_id != user.id or case.patient_id == user.id):
        raise HTTPException(403, "Only the assigned dermatologist can do this.")
    return case


def finish(db, row, notification):
    db.flush()
    event_id = notification.id if notification else None
    db.commit()
    return row, event_id


def cancel_case_appointments(db, case, actor):
    events = []
    for appointment in db.query(ReviewAppointment).filter(ReviewAppointment.review_id == case.id,
                    ReviewAppointment.status.in_(["requested", "confirmed"])).order_by(ReviewAppointment.id).with_for_update():
        appointment.status, appointment.updated_at = "cancelled", now()
        recipient = case.doctor_user_id if actor and actor.id == case.patient_id else case.patient_id
        if recipient:
            events.append(event(db, case, recipient, "appointment_cancelled", f"appointment:{appointment.id}:cancelled"))
        audit(db, actor, "appointment.cancelled", case=case, resource_type="appointment", resource_id=appointment.id)
    return events


def change_status(db, case_id, data, doctor):
    case = collaboration_case(db, case_id, doctor, doctor_only=True)
    transitions = {"pending": {"accepted", "declined"}, "accepted": {"in_review", "declined"}, "in_review": {"declined"}}
    if case.status == data.status:
        return case, []
    if data.status not in transitions.get(case.status, set()):
        raise HTTPException(409, "This status change is no longer available. Refresh the request.")
    if data.status == "declined" and len(data.reason.strip()) < 5:
        raise HTTPException(422, "Explain why you are declining this request (at least 5 characters).")
    case.status = data.status
    if data.status == "accepted":
        case.accepted_at = now()
    elif data.status == "in_review":
        case.started_at = now()
    else:
        case.declined_at, case.decline_reason = now(), data.reason.strip()
    kind = {"accepted": "request_accepted", "in_review": "review_started", "declined": "request_declined"}[data.status]
    events = [event(db, case, case.patient_id, kind, f"status:{data.status}")]
    if data.status == "declined":
        events.extend(cancel_case_appointments(db, case, doctor))
    audit(db, doctor, f"case.{data.status}", case=case, role="doctor")
    db.flush()
    ids = [row.id for row in events]
    db.commit()
    return case, ids


def require_open(case):
    if case.status not in OPEN_STATUSES:
        raise HTTPException(409, "This case must be accepted and still shared before adding updates.")


def ask_question(db, case_id, data, doctor):
    case = collaboration_case(db, case_id, doctor, doctor_only=True)
    require_open(case)
    if db.query(func.count(ReviewQuestion.id)).filter_by(review_id=case.id).scalar() >= 100:
        raise HTTPException(409, "This case has reached its question limit.")
    row = ReviewQuestion(review_id=case.id, question=data.question)
    db.add(row); db.flush()
    notification = event(db, case, case.patient_id, "question_received", f"question:{row.id}")
    audit(db, doctor, "question.asked", case=case, resource_type="question", resource_id=row.id, role="doctor")
    return finish(db, row, notification)


def answer_question(db, case_id, question_id, data, patient):
    case = collaboration_case(db, case_id, patient)
    if case.patient_id != patient.id:
        raise HTTPException(403, "Only this patient can answer the question.")
    require_open(case)
    row = db.query(ReviewQuestion).filter_by(id=question_id, review_id=case.id).with_for_update().first()
    if not row:
        raise HTTPException(404, "Question not found.")
    if row.answer is not None:
        raise HTTPException(409, "This question already has a recorded answer.")
    row.answer, row.answered_at = data.answer, now()
    notification = event(db, case, case.doctor_user_id, "answer_received", f"answer:{row.id}")
    audit(db, patient, "question.answered", case=case, resource_type="question", resource_id=row.id, role="patient")
    return finish(db, row, notification)


def add_correction(db, case_id, data, doctor):
    case = collaboration_case(db, case_id, doctor, doctor_only=True)
    if case.status != "reviewed" or not case.reviewed_at:
        raise HTTPException(409, "A published, shared review is required before adding a correction.")
    row = ReviewAddendum(review_id=case.id, author_id=doctor.id, author_name=case.doctor_name,
                         reason=data.reason, correction=data.correction)
    db.add(row); db.flush()
    notification = event(db, case, case.patient_id, "addendum_received", f"addendum:{row.id}")
    audit(db, doctor, "review.corrected", case=case, resource_type="addendum", resource_id=row.id, role="doctor")
    return finish(db, row, notification)


def add_progress(db, case_id, symptoms, consent, photo, patient):
    if consent is not True:
        raise HTTPException(422, "Confirm that you agree to share this update with the assigned doctor.")
    symptoms = symptoms.strip()
    if not 3 <= len(symptoms) <= 2000:
        raise HTTPException(422, "Describe the update using 3 to 2000 characters.")
    case = collaboration_case(db, case_id, patient)
    if case.patient_id != patient.id:
        raise HTTPException(403, "Only the patient can share a progress update.")
    require_open(case)
    if db.query(func.count(ReviewProgress.id)).filter_by(review_id=case.id).scalar() >= 50:
        raise HTTPException(409, "This case has reached its progress update limit.")
    row = ReviewProgress(review_id=case.id, symptoms=symptoms, photo_data=photo)
    db.add(row); db.flush()
    notification = event(db, case, case.doctor_user_id, "followup_received", f"progress:{row.id}")
    audit(db, patient, "progress.shared", case=case, resource_type="progress", resource_id=row.id, role="patient")
    return finish(db, row, notification)


def question_summary(row):
    return {key: getattr(row, key) for key in ("id", "question", "answer", "created_at", "answered_at")}


def correction_summary(row):
    return {key: getattr(row, key) for key in ("id", "author_name", "reason", "correction", "created_at")}


def progress_summary(row, has_photo):
    return {"id": row.id, "symptoms": row.symptoms, "has_photo": bool(has_photo),
            "created_at": row.created_at, "consented_at": row.consented_at}
