"""Idempotent, additive schema changes for session revocation and shared request limits."""

from sqlalchemy import text

from app.database import engine
from app.models.request_rate_limit import RequestRateLimit


def migrate(connection) -> None:
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0"
    ))
    RequestRateLimit.__table__.create(bind=connection, checkfirst=True)


def main() -> None:
    with engine.begin() as connection:
        migrate(connection)
    print("P1 security migration complete: session versions and shared request limits are ready.")


if __name__ == "__main__":
    main()
