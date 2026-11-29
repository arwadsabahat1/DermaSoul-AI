"""Additive provenance storage; historical assessments are never backfilled."""
from sqlalchemy import Column, ForeignKey, JSON, String
from app.database import Base


class ConsultationModelArtifact(Base):
    __tablename__ = "consultation_model_artifacts"

    consultation_id = Column(String, ForeignKey("consultations.id", ondelete="CASCADE"), primary_key=True)
    model_name = Column(String(40), primary_key=True)
    identity = Column(JSON, nullable=False)
