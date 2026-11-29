"""Add email verification without changing existing account access or inventing verification dates."""
from sqlalchemy import text
from app.database import engine


def migrate(connection):
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMP WITH TIME ZONE"))
    connection.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verification_required BOOLEAN NOT NULL DEFAULT FALSE"))


if __name__ == "__main__":
    with engine.begin() as connection:
        migrate(connection)
    print("Email-verification migration complete; existing accounts retain their access.")
