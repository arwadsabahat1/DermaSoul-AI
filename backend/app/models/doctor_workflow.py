"""Additive case collaboration, scheduling and activity records."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, LargeBinary, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.doctor_review import now


def new_id():
    return str(uuid.uuid4())


class ReviewQuestion(Base):
    __tablename__ = "review_questions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(ForeignKey("doctor_reviews.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewAddendum(Base):
    __tablename__ = "review_addenda"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(ForeignKey("doctor_reviews.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    author_name: Mapped[str] = mapped_column(String(150))
    reason: Mapped[str] = mapped_column(Text)
    correction: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ReviewProgress(Base):
    __tablename__ = "review_progress"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(ForeignKey("doctor_reviews.id", ondelete="CASCADE"), index=True)
    symptoms: Mapped[str] = mapped_column(Text)
    # Kept with the clinical record so deletion is transactional and hosting needs no new file service.
    photo_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AppointmentSlot(Base):
    __tablename__ = "appointment_slots"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    dermatologist_id: Mapped[str] = mapped_column(ForeignKey("dermatologists.id", ondelete="CASCADE"), index=True)
    doctor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(20))
    location: Mapped[str] = mapped_column(String(300), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ReviewAppointment(Base):
    __tablename__ = "review_appointments"
    __table_args__ = (Index("uq_active_appointment_slot", "slot_id", unique=True,
                           postgresql_where=text("status IN ('requested', 'confirmed')"),
                           sqlite_where=text("status IN ('requested', 'confirmed')")),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(ForeignKey("doctor_reviews.id", ondelete="CASCADE"), index=True)
    slot_id: Mapped[str] = mapped_column(ForeignKey("appointment_slots.id", ondelete="RESTRICT"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="requested", index=True)
    patient_note: Mapped[str] = mapped_column(Text, default="")
    doctor_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ReviewAudit(Base):
    __tablename__ = "review_audit"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    actor_role: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(60), index=True)
    review_id: Mapped[str | None] = mapped_column(ForeignKey("doctor_reviews.id", ondelete="SET NULL"), index=True)
    dermatologist_id: Mapped[str | None] = mapped_column(ForeignKey("dermatologists.id", ondelete="SET NULL"))
    resource_type: Mapped[str] = mapped_column(String(30))
    resource_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
