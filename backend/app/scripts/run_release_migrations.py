"""Run migrations with an explicit private owner configuration, never runtime credentials."""
import argparse
import os
from pathlib import Path
import sys

from dotenv import dotenv_values


def migration_url(path):
    runtime = Path(__file__).resolve().parents[2] / ".env"
    if path.resolve() == runtime.resolve() or not path.is_file():
        raise ValueError("An explicit separate migration-owner configuration is required.")
    value = dotenv_values(path, interpolate=False).get("DATABASE_URL")
    if not value or not value.startswith(("postgresql://", "postgresql+psycopg2://")):
        raise ValueError("A PostgreSQL migration-owner connection is required.")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    engine = None
    try:
        # Set this before importing settings/database. No credentials enter shell arguments.
        os.environ["DATABASE_URL"] = migration_url(args.env_file)
        from sqlalchemy import text
        from app.database import engine
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL statement_timeout = '10s'"))
            if not connection.scalar(text("SELECT has_schema_privilege(current_user, current_schema(), 'CREATE')")):
                raise ValueError("The selected account cannot run schema migrations.")
            if not args.check_only:
                from app.scripts.migrate_release import migrate
                migrate(connection)
        print("Migration-owner connection verified; no migrations run." if args.check_only
              else "Release migrations completed using the separate migration-owner account.")
        return 0
    except Exception:
        print("Migration command failed. Check the private owner configuration, database "
              "permissions and schema. Credential and exception values are not displayed.", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

