"""Add Google identity linking and short-lived, hashed authentication challenges."""

from sqlalchemy import text

from app.database import engine
from app.models.auth_challenge import AuthChallenge


def migrate(connection) -> None:
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS google_subject VARCHAR(255)"))
    connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_subject ON users (google_subject)"))
    AuthChallenge.__table__.create(bind=connection, checkfirst=True)


def main() -> None:
    with engine.begin() as connection:
        migrate(connection)
    print("Google sign-in and password-reset migration complete.")


if __name__ == "__main__":
    main()
