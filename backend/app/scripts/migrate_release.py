"""Run additive release migrations once, before starting application services.

No seed changes, model downloads, image conversion or destructive down-migrations.
"""
from sqlalchemy import text
from app.database import Base, engine
from app import models  # Register tables; never imports or loads inference models.
from app.scripts import (migrate_p1_security, migrate_google_and_password_reset,
    migrate_email_verification, migrate_secure_sessions, migrate_doctor_reviews,
    migrate_review_workflow, migrate_p2_retrieval_status, migrate_analysis_queue, migrate_model_artifacts)


def migrate(connection):
    if connection.dialect.name != "postgresql":
        raise ValueError("Release migrations require PostgreSQL.")
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text("SET LOCAL statement_timeout = '120s'"))
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || '/release-migration', 0))"))
    Base.metadata.create_all(connection)
    for module in (migrate_p1_security, migrate_google_and_password_reset,
                   migrate_email_verification, migrate_secure_sessions, migrate_doctor_reviews,
                   migrate_review_workflow, migrate_p2_retrieval_status, migrate_analysis_queue, migrate_model_artifacts):
        module.migrate(connection)


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Release schema is ready. Existing records were preserved; no seed data was changed.")
