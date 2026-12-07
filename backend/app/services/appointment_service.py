from datetime import timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, exists
from sqlalchemy.exc import IntegrityError

from app.models import User
from app.models.doctor_review import DoctorReview
from app.models.doctor_workflow import AppointmentSlot, ReviewAppointment
from app.services.doctor_review_service import active_access, authorised_case, now
from app.services.review_workflow_service import require_open
from app.services.review_events import audit, event

ACTIVE = ("requested", "confirmed")


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def require_doctor(db, user, *, lock=False):
    access = active_access(db, user_id=user.id, lock=lock)
    if not access:
        raise HTTPException(403, "An approved, active dermatologist account is required.")
    return access


def slot_summary(row):
    return {key: getattr(row, key) for key in ("id", "dermatologist_id", "starts_at", "ends_at", "mode", "location", "is_active")}


def create_slot(db, data, doctor):
    access = require_doctor(db, doctor, lock=True)
    if not now() < data.starts_at <= now() + timedelta(days=180):
        raise HTTPException(422, "Choose a future start time within 180 days.")
    duration = (data.ends_at - data.starts_at).total_seconds() / 60
    if not 15 <= duration <= 180:
        raise HTTPException(422, "An appointment must last between 15 and 180 minutes.")
    overlap = db.query(AppointmentSlot.id).filter(AppointmentSlot.doctor_user_id == doctor.id,
               AppointmentSlot.is_active.is_(True), AppointmentSlot.starts_at < data.ends_at,
               AppointmentSlot.ends_at > data.starts_at).first()
    if overlap:
        raise HTTPException(409, "This time overlaps another available or reserved slot.")
    future_count = db.query(AppointmentSlot).filter(AppointmentSlot.doctor_user_id == doctor.id,
                    AppointmentSlot.is_active.is_(True), AppointmentSlot.starts_at > now()).count()
    if future_count >= 200:
        raise HTTPException(409, "You already have 200 future slots. Remove unused slots first.")
    row = AppointmentSlot(dermatologist_id=access.dermatologist_id, doctor_user_id=doctor.id,
                          starts_at=data.starts_at, ends_at=data.ends_at, mode=data.mode, location=data.location)
    db.add(row); db.flush()
    audit(db, doctor, "slot.created", dermatologist_id=access.dermatologist_id,
          resource_type="slot", resource_id=row.id, role="doctor")
    db.commit()
    return row


def available_slots(db, dermatologist_id):
    access = active_access(db, dermatologist_id=dermatologist_id)
    if not access:
        return db.query(AppointmentSlot).filter(False)
    booked = exists().where(and_(ReviewAppointment.slot_id == AppointmentSlot.id, ReviewAppointment.status.in_(ACTIVE)))
    return db.query(AppointmentSlot).filter(AppointmentSlot.dermatologist_id == dermatologist_id,
                AppointmentSlot.doctor_user_id == access.user_id, AppointmentSlot.is_active.is_(True),
                AppointmentSlot.starts_at > now(), ~booked)


def remove_slot(db, slot_id, doctor):
    require_doctor(db, doctor, lock=True)
    row = db.query(AppointmentSlot).filter_by(id=slot_id, doctor_user_id=doctor.id).with_for_update().first()
    if not row:
        raise HTTPException(404, "Appointment slot not found.")
    if db.query(ReviewAppointment.id).filter(ReviewAppointment.slot_id == row.id, ReviewAppointment.status.in_(ACTIVE)).first():
        raise HTTPException(409, "Cancel the active appointment before removing this slot.")
    row.is_active = False
    audit(db, doctor, "slot.removed", dermatologist_id=row.dermatologist_id, resource_type="slot", resource_id=row.id, role="doctor")
    db.commit()


def request_appointment(db, data, patient):
    existing = db.query(DoctorReview).filter_by(id=data.review_id, patient_id=patient.id).first()
    if not existing:
        raise HTTPException(404, "Review request not found.")
    access = active_access(db, dermatologist_id=existing.dermatologist_id, lock=True)
    if not access or access.user_id != existing.doctor_user_id:
        raise HTTPException(409, "The assigned dermatologist is currently unavailable.")
    # Serialise this patient's bookings across different doctors/cases as well as this doctor's slots.
    # NO KEY UPDATE still serializes this patient's bookings, while allowing the
    # foreign-key checks made by a simultaneous case withdrawal's audit events.
    # FOR UPDATE would deadlock with withdrawal: user -> case versus case -> user.
    db.query(User).filter(User.id == patient.id).with_for_update(key_share=True).one()
    # Booking never changes case identity; stay compatible with the SMTP KEY SHARE
    # guard while still excluding concurrent case changes and withdrawal.
    case = db.query(DoctorReview).filter_by(id=existing.id, patient_id=patient.id).with_for_update(key_share=True).populate_existing().one()
    require_open(case)
    slot = db.query(AppointmentSlot).filter_by(id=data.slot_id, dermatologist_id=case.dermatologist_id,
                doctor_user_id=case.doctor_user_id).with_for_update().populate_existing().first()
    if not slot or not slot.is_active or utc(slot.starts_at) <= now():
        raise HTTPException(409, "This appointment slot is no longer available.")
    if db.query(ReviewAppointment.id).filter(ReviewAppointment.slot_id == slot.id, ReviewAppointment.status.in_(ACTIVE)).first():
        raise HTTPException(409, "Someone has already reserved this slot. Choose another time.")
    overlap = (db.query(ReviewAppointment.id).join(AppointmentSlot).filter(ReviewAppointment.patient_id == patient.id,
               ReviewAppointment.status.in_(ACTIVE), AppointmentSlot.starts_at < slot.ends_at,
               AppointmentSlot.ends_at > slot.starts_at).first())
    if overlap:
        raise HTTPException(409, "You already have an appointment at this time.")
    row = ReviewAppointment(review_id=case.id, slot_id=slot.id, patient_id=patient.id, patient_note=data.note)
    db.add(row)
    try:
        db.flush()
        notification = event(db, case, case.doctor_user_id, "appointment_requested", f"appointment:{row.id}:requested")
        audit(db, patient, "appointment.requested", case=case, resource_type="appointment", resource_id=row.id, role="patient")
        db.flush(); event_id = notification.id
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This slot was just reserved. Refresh and choose another time.")
    return row, event_id


def appointment_summary(db, row, user, *, case=None, slot=None):
    case = case if case is not None else db.get(DoctorReview, row.review_id)
    slot = slot if slot is not None else db.get(AppointmentSlot, row.slot_id)
    notes_visible = case.status != "withdrawn" or user.id == case.patient_id
    return {"id": row.id, "review_id": row.review_id, "status": row.status, "patient_note": row.patient_note if notes_visible else "",
            "doctor_note": row.doctor_note if notes_visible else "", "doctor_name": case.doctor_name,
            "patient_name": case.patient_name if case.status != "withdrawn" or user.id == case.patient_id else "Sharing ended",
            "is_patient": row.patient_id == user.id, "case_shared": case.status != "withdrawn",
            "slot": slot_summary(slot), "created_at": row.created_at, "updated_at": row.updated_at}


def change_appointment(db, appointment_id, data, user):
    existing = db.get(ReviewAppointment, appointment_id)
    if not existing:
        raise HTTPException(404, "Appointment not found.")
    case = authorised_case(db, existing.review_id, user, lock=True)
    row = db.query(ReviewAppointment).filter_by(id=appointment_id).with_for_update().populate_existing().one()
    slot = db.get(AppointmentSlot, row.slot_id)
    patient_action = case.patient_id == user.id
    if patient_action and data.status != "cancelled":
        raise HTTPException(403, "Only the assigned doctor can change an appointment outcome.")
    transitions = {"requested": {"confirmed", "declined", "cancelled", "expired"},
                   "confirmed": {"cancelled", "completed", "not_attended"}}
    if row.status == data.status:
        return row, None
    if data.status not in transitions.get(row.status, set()):
        raise HTTPException(409, "This appointment can no longer make that status change.")
    if data.status in {"completed", "expired", "not_attended"}:
        if utc(slot.ends_at) > now():
            raise HTTPException(409, "An appointment outcome can be recorded after its scheduled end.")
    elif utc(slot.starts_at) <= now():
        raise HTTPException(409, "This appointment time has already started.")
    if data.status == "declined" and len(data.note.strip()) < 5:
        raise HTTPException(422, "Include a reason for declining the appointment.")
    row.status, row.updated_at = data.status, now()
    if not patient_action:
        row.doctor_note = data.note
    recipient = case.doctor_user_id if patient_action else case.patient_id
    notification = event(db, case, recipient, "appointment_" + data.status, f"appointment:{row.id}:{data.status}")
    audit(db, user, "appointment." + data.status, case=case, resource_type="appointment", resource_id=row.id,
          role="patient" if patient_action else "doctor")
    db.flush(); event_id = notification.id
    db.commit()
    return row, event_id
