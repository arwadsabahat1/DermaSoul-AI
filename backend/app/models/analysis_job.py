"""Durable work records. Input bytes are private and removed when a job finishes."""
import uuid
from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, Boolean
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_analysis_user_submission"),
        Index("ix_analysis_claim", "status", "available_at", "created_at"),
        Index("ix_analysis_retention", "status", "finished_at"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), index=True, default="queued")
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, deferred=True)
    image_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True, deferred=True)
    consultation_id: Mapped[str | None] = mapped_column(ForeignKey("consultations.id", ondelete="SET NULL"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    photo_cleanup_done: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class AnalysisWorker(Base):
    __tablename__ = "analysis_workers"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ready: Mapped[bool] = mapped_column(Boolean, default=False)
    models: Mapped[list] = mapped_column(JSONB, default=list)
