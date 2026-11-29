"""Read-only startup check. Schema changes belong to explicit release migrations."""
import sys


def main():
    try:
        from app.database import Base, engine
        from app import models  # Register expected tables without loading AI models.
        from app.services.schema_readiness_service import require_runtime_schema
        try:
            require_runtime_schema(engine, Base.metadata)
        finally:
            engine.dispose()
    except Exception:
        print("Database startup check failed. Check connectivity and run release migrations "
              "with the migration-owner account before starting services.", file=sys.stderr)
        return 1
    print("Database schema is ready; no schema or account changes were made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

