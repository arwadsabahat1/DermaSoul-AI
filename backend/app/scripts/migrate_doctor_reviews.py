"""Add review tables without changing existing accounts, directory entries, or assessments."""
from sqlalchemy import text
from app.database import engine
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification


def migrate(connection):
    if connection.dialect.name == "postgresql":
        connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    for table in (DoctorAccess.__table__, DoctorReview.__table__, ReviewNotification.__table__):
        table.create(connection, checkfirst=True)


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Doctor review tables are ready. Existing records were not changed.")
