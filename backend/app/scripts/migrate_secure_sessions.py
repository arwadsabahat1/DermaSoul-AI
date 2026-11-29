"""Additive, repeatable session-table migration; existing accounts and records are untouched."""
from sqlalchemy import text
from app.database import engine
from app.models.auth_session import AuthSession


def migrate(connection):
    if connection.dialect.name == "postgresql":
        connection.execute(text("SET LOCAL lock_timeout = '5s'"))
        connection.execute(text("SELECT pg_advisory_xact_lock(723120001)"))
    AuthSession.__table__.create(connection, checkfirst=True)


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Revocable session storage is ready. Existing records were not modified.")
