"""Create provenance storage without altering or guessing historical results."""
from app.database import engine
from app.models.consultation_model_artifact import ConsultationModelArtifact


def migrate(connection):
    ConsultationModelArtifact.__table__.create(connection, checkfirst=True)


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Model provenance storage is ready. Historical assessments were unchanged.")
