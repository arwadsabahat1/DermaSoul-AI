"""Transactional, repeatable extension of the existing review workflow (PostgreSQL)."""
from sqlalchemy import inspect, text
from app.database import engine
from app.models import DoctorReview, ReviewNotification
from app.models.doctor_workflow import ReviewQuestion, ReviewAddendum, ReviewProgress, AppointmentSlot, ReviewAppointment, ReviewAudit

ADDITIONS = {
    "doctor_reviews": {"accepted_at": "TIMESTAMP WITH TIME ZONE", "started_at": "TIMESTAMP WITH TIME ZONE",
                       "declined_at": "TIMESTAMP WITH TIME ZONE", "decline_reason": "TEXT"},
    "review_notifications": {"event_key": "VARCHAR(120)", "attempt_count": "INTEGER NOT NULL DEFAULT 0",
                             "last_attempt_at": "TIMESTAMP WITH TIME ZONE", "next_attempt_at": "TIMESTAMP WITH TIME ZONE"},
}


def migrate(connection):
    if connection.dialect.name == "postgresql":
        connection.execute(text("SET LOCAL lock_timeout = '5s'"))
        connection.execute(text("SELECT pg_advisory_xact_lock(723119001)"))
    for table in (DoctorReview.__table__, ReviewNotification.__table__):
        table.create(connection, checkfirst=True)
    for table_name, columns in ADDITIONS.items():
        existing = {row["name"] for row in inspect(connection).get_columns(table_name)}
        for column, definition in columns.items():
            if column not in existing:
                connection.execute(text(f'ALTER TABLE "{table_name}" ADD COLUMN "{column}" {definition}'))
    if connection.dialect.name == "postgresql":
        connection.execute(text('ALTER TABLE review_notifications DROP CONSTRAINT IF EXISTS uq_review_notification'))
    connection.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS uq_review_notification_event ON review_notifications (review_id, recipient_id, event_key)'))
    connection.execute(text('CREATE INDEX IF NOT EXISTS ix_review_notifications_next_attempt_at ON review_notifications (next_attempt_at)'))
    for table in (ReviewQuestion.__table__, ReviewAddendum.__table__, ReviewProgress.__table__, AppointmentSlot.__table__,
                  ReviewAppointment.__table__, ReviewAudit.__table__):
        table.create(connection, checkfirst=True)


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Review collaboration, scheduling, delivery retries and activity tables are ready.")
