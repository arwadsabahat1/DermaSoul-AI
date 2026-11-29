"""Additive and repeatable; run before starting the API and analysis worker."""
from sqlalchemy import text
from app.database import engine
from app.models.analysis_job import AnalysisJob, AnalysisWorker


def migrate(connection):
    if connection.dialect.name == "postgresql":
        connection.execute(text("SET LOCAL lock_timeout = '5s'"))
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || '/analysis-queue-migration', 0))"))
    AnalysisJob.__table__.create(connection, checkfirst=True)
    AnalysisWorker.__table__.create(connection, checkfirst=True)


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Analysis queue storage is ready; existing records were preserved.")
