from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Consultation, Dermatologist, Profile, User
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.schemas.doctor_review_schema import SharedAssessment
from app.services.review_events import audit


def now():
    return datetime.now(timezone.utc)


def active_access(db, *, user_id=None, dermatologist_id=None, lock=False):
    query = (db.query(DoctorAccess).join(Dermatologist, Dermatologist.id == DoctorAccess.dermatologist_id)
             .join(User, User.id == DoctorAccess.user_id)
             .filter(DoctorAccess.is_active.is_(True), Dermatologist.is_active.is_(True), User.is_active.is_(True)))
    if user_id is not None:
        query = query.filter(DoctorAccess.user_id == user_id)
    if dermatologist_id is not None:
        query = query.filter(DoctorAccess.dermatologist_id == dermatologist_id)
    if lock:
        query = query.with_for_update(of=DoctorAccess)
    return query.first()


def approve_doctor(db: Session, data, admin):
    doctor = db.query(Dermatologist).filter(Dermatologist.id == data.dermatologist_id).with_for_update().first()
    if not doctor or not doctor.is_active:
        raise HTTPException(400, "Choose an active dermatologist listing.")
    user = db.query(User).filter(func.lower(User.email) == str(data.account_email).lower()).first()
    if not user or not user.is_active:
        raise HTTPException(400, "The doctor must first register an active DermaSoul account with this email.")
    access = db.query(DoctorAccess).filter(DoctorAccess.dermatologist_id == doctor.id).with_for_update().first()
    if access and access.user_id != user.id:
        raise HTTPException(409, "This listing is already linked to another account. Revoke its access before investigating the account link.")
    other = db.query(DoctorAccess).filter(DoctorAccess.user_id == user.id, DoctorAccess.dermatologist_id != doctor.id).first()
    if other:
        raise HTTPException(409, "This account is already linked to another dermatologist listing.")
    if not access:
        access = DoctorAccess(dermatologist_id=doctor.id, user_id=user.id)
        db.add(access)
    access.approved_by = admin.id
    access.credential_reference = data.credential_reference
    access.approved_at = now()
    access.revoked_at = None
    access.is_active = True
    audit(db, admin, "doctor.approved", dermatologist_id=doctor.id, resource_type="doctor_access", resource_id=access.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The doctor account link changed. Refresh and try again.")
    return access


def access_summary(db, access, *, admin=False):
    doctor = db.get(Dermatologist, access.dermatologist_id)
    user = db.get(User, access.user_id)
    result = {"id": access.id, "dermatologist_id": access.dermatologist_id, "doctor_name": doctor.full_name,
              "is_active": access.is_active, "available": bool(access.is_active and doctor.is_active and user.is_active),
              "approved_at": access.approved_at, "revoked_at": access.revoked_at}
    if admin:
        result.update(account_email=user.email, credential_reference=access.credential_reference)
    return result


def case_summary(case):
    return {key: getattr(case, key) for key in (
        "id", "consultation_id", "dermatologist_id", "doctor_name", "patient_name", "patient_message",
        "status", "assessment", "advice", "follow_up", "consented_at", "reviewed_at", "withdrawn_at", "created_at",
        "accepted_at", "started_at", "declined_at", "decline_reason",
    )}


def authorised_case(db, case_id, user, *, lock=False):
    # A role alone grants no access. The case must belong to this patient or this approved doctor.
    existing = db.get(DoctorReview, case_id)
    if not existing:
        raise HTTPException(404, "Review request not found or access has ended.")
    access = active_access(db, user_id=user.id, lock=lock) if existing.patient_id != user.id else None
    query = db.query(DoctorReview).filter(DoctorReview.id == case_id)
    if lock:
        # Serialize clinical updates without blocking the outbox's KEY SHARE guard
        # during SMTP. Case identities stay immutable; withdrawal/revocation keep
        # their explicit FOR UPDATE locks so ending access still waits for delivery.
        query = query.with_for_update(key_share=True).populate_existing()
    case = query.first()
    if not case or (case.patient_id != user.id and not (
        access and access.dermatologist_id == case.dermatologist_id
        and case.doctor_user_id == user.id and case.status != "withdrawn"
    )):
        raise HTTPException(404, "Review request not found or access has ended.")
    return case


def create_case(db, data, patient):
    # Use the same doctor -> access lock order as approval and listing deletion.
    db.query(Dermatologist).filter(Dermatologist.id == data.dermatologist_id).with_for_update().first()
    access = active_access(db, dermatologist_id=data.dermatologist_id, lock=True)
    if not access:
        raise HTTPException(409, "This dermatologist is not accepting reviews through DermaSoul.")
    if access.user_id == patient.id:
        raise HTTPException(400, "You cannot request a review from your own doctor account.")
    consultation = (db.query(Consultation).filter(Consultation.id == data.consultation_id,
                    Consultation.user_id == patient.id).with_for_update().first())
    if not consultation:
        raise HTTPException(404, "Consultation not found.")
    existing = db.query(DoctorReview).filter(DoctorReview.consultation_id == consultation.id,
                                            DoctorReview.dermatologist_id == access.dermatologist_id).first()
    if existing:
        raise HTTPException(409, "A request for this assessment and doctor already exists. Open it from My reviews.")
    doctor = db.get(Dermatologist, access.dermatologist_id)
    profile = db.query(Profile).filter(Profile.user_id == patient.id).first()
    case = DoctorReview(consultation_id=consultation.id, patient_id=patient.id,
                        dermatologist_id=doctor.id, doctor_user_id=access.user_id, doctor_name=doctor.full_name,
                        patient_name=((profile.full_name if profile else None) or "Patient")[:100],
                        patient_message=data.patient_message)
    db.add(case)
    try:
        db.flush()
        notification = ReviewNotification(review_id=case.id, recipient_id=access.user_id, kind="request_received")
        db.add(notification)
        audit(db, patient, "case.shared", case=case, role="patient")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A request already exists or the doctor is no longer available. Refresh and try again.")
    return case, notification.id


def submit_review(db, case_id, data, doctor):
    case = authorised_case(db, case_id, doctor, lock=True)
    if case.doctor_user_id != doctor.id or case.patient_id == doctor.id:
        raise HTTPException(403, "Only the assigned dermatologist can submit a review.")
    if case.status not in {"pending", "accepted", "in_review"}:
        raise HTTPException(409, "This request has already been reviewed or withdrawn.")
    case.assessment, case.advice, case.follow_up = data.assessment, data.advice, data.follow_up
    case.status, case.reviewed_at = "reviewed", now()
    # Existing API clients can still publish directly; publishing also records acceptance/start.
    case.accepted_at = case.accepted_at or case.reviewed_at
    case.started_at = case.started_at or case.reviewed_at
    notification = ReviewNotification(review_id=case.id, recipient_id=case.patient_id, kind="review_received")
    db.add(notification)
    audit(db, doctor, "review.published", case=case, role="doctor")
    db.commit()
    return case, notification.id


def case_detail(db, case, user):
    consultation = db.get(Consultation, case.consultation_id)
    access = active_access(db, dermatologist_id=case.dermatologist_id)
    return {**case_summary(case), "is_patient": case.patient_id == user.id,
            "doctor_available": bool(access and access.user_id == case.doctor_user_id),
            "consultation": SharedAssessment.model_validate(consultation).model_dump(),
            "has_image": bool(consultation.image_filename)}


def image_path(db, case):
    consultation = db.get(Consultation, case.consultation_id)
    root = Path(settings.UPLOAD_DIR).resolve()
    path = (root / (consultation.image_filename or "")).resolve()
    if not consultation.image_filename or path.parent != root or not path.is_file():
        raise HTTPException(404, "Stored image not available.")
    return path
