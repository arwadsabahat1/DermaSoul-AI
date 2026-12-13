"""Bounded, non-locking assistant reads; no clinical text, updates or notifications."""
from fastapi import HTTPException
from sqlalchemy import and_, case as sql_case, exists, func, or_

from app.models import Dermatologist, User
from app.models.doctor_review import DoctorAccess, DoctorReview
from app.models.doctor_workflow import AppointmentSlot, ReviewAppointment, ReviewQuestion
from app.schemas.assistant_case_schema import AssistantCaseContext
from app.services.doctor_review_service import now


def _doctor_available():
    # Same active account/listing/approval and assignment requirements as
    # doctor_review_service.authorised_case. An admin role alone grants nothing.
    return exists().where(and_(
        DoctorAccess.dermatologist_id == DoctorReview.dermatologist_id,
        DoctorAccess.user_id == DoctorReview.doctor_user_id,
        DoctorAccess.is_active.is_(True),
        Dermatologist.id == DoctorAccess.dermatologist_id,
        Dermatologist.is_active.is_(True),
        User.id == DoctorAccess.user_id, User.is_active.is_(True),
    )).correlate(DoctorReview)


def _visible(user, scope=None):
    patient = DoctorReview.patient_id == user.id
    doctor = and_(DoctorReview.doctor_user_id == user.id, _doctor_available())
    participant = patient if scope == 'sent' else doctor if scope == 'received' else or_(patient, doctor)
    # The patient's original case page still keeps historical withdrawn records.
    # The assistant is deliberately narrower: ending sharing removes its context.
    return and_(DoctorReview.status != 'withdrawn', participant)


def selection(db, user, scope, offset):
    query = db.query(DoctorReview.id, DoctorReview.created_at, DoctorReview.status).filter(_visible(user, scope))
    total = query.with_entities(func.count(DoctorReview.id)).scalar()
    rows = query.order_by(DoctorReview.created_at.desc(), DoctorReview.id.desc()).offset(offset).limit(10).all()
    return {'items': [dict(row._mapping) for row in rows], 'total': total}


def context(db, user, case_id):
    unanswered = (db.query(func.count(ReviewQuestion.id)).filter(
        ReviewQuestion.review_id == DoctorReview.id, ReviewQuestion.answer.is_(None)
    ).correlate(DoctorReview).scalar_subquery())
    query = db.query(
        DoctorReview.id, DoctorReview.created_at, DoctorReview.status,
        (DoctorReview.patient_id == user.id).label('is_patient'),
        _doctor_available().label('doctor_available'),
        unanswered.label('unanswered_questions'),
        and_(DoctorReview.status == 'reviewed', DoctorReview.assessment.is_not(None), DoctorReview.assessment != '').label('has_feedback'),
        DoctorReview.reviewed_at,
    ).filter(DoctorReview.id == case_id, _visible(user))
    row = query.first()
    if not row:
        raise HTTPException(404, 'Shared case unavailable.')
    appointments = (db.query(ReviewAppointment.status, AppointmentSlot.starts_at, AppointmentSlot.ends_at, AppointmentSlot.mode)
        .join(AppointmentSlot, AppointmentSlot.id == ReviewAppointment.slot_id)
        .filter(ReviewAppointment.review_id == case_id))
    total = appointments.with_entities(func.count(ReviewAppointment.id)).scalar()
    # Show upcoming active reservations first, then latest recorded history.
    upcoming = and_(ReviewAppointment.status.in_(['requested', 'confirmed']), AppointmentSlot.starts_at > now())
    rows = appointments.order_by(sql_case((upcoming, 0), else_=1),
        sql_case((upcoming, AppointmentSlot.starts_at), else_=None).asc(),
        ReviewAppointment.created_at.desc(), ReviewAppointment.id.desc()).limit(5).all()
    # Recheck sharing/doctor access after the related reads; never return a stale
    # authorised ORM object if a concurrent withdrawal/revocation has committed.
    row = query.first()
    if not row:
        raise HTTPException(404, 'Shared case unavailable.')
    values = dict(row._mapping)
    values['viewer_role'] = 'patient' if values.pop('is_patient') else 'doctor'
    return AssistantCaseContext(**values, appointments=[dict(item._mapping) for item in rows],
                                appointment_total=total, checked_at=now())
