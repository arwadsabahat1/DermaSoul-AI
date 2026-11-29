"""Preserve the retrieval mode used by newly generated consultations."""

from sqlalchemy import text

from app.database import engine


def migrate(connection) -> None:
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text("ALTER TABLE consultations ADD COLUMN IF NOT EXISTS retrieval_status JSONB"))


def main() -> None:
    with engine.begin() as connection:
        migrate(connection)
    print("P2 retrieval-status migration complete.")


if __name__ == "__main__":
    main()
