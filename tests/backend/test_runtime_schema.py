"""Normal startup may inspect the schema but cannot create or repair it."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, event, inspect, text

from app.services.schema_readiness_service import require_runtime_schema, SchemaNotReadyError
from app.scripts.run_release_migrations import migration_url


class RuntimeSchemaTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        self.metadata = MetaData()
        Table("records", self.metadata, Column("id", Integer, primary_key=True), Column("value", String))

    def test_complete_schema_check_emits_no_ddl_or_data_writes(self):
        self.metadata.create_all(self.engine)
        statements = []
        @event.listens_for(self.engine, "before_cursor_execute")
        def capture(_connection, _cursor, statement, *_args):
            statements.append(statement.lstrip().split()[0].upper())
        require_runtime_schema(self.engine, self.metadata)
        self.assertTrue(statements)
        self.assertFalse(set(statements) & {"CREATE", "ALTER", "DROP", "TRUNCATE", "INSERT", "UPDATE", "DELETE"})

    def test_missing_table_fails_without_creating_it(self):
        with self.assertRaisesRegex(SchemaNotReadyError, "migration-owner"):
            require_runtime_schema(self.engine, self.metadata)
        self.assertEqual(inspect(self.engine).get_table_names(), [])

    def test_missing_column_fails_without_altering_existing_data(self):
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE records (id integer PRIMARY KEY)"))
            connection.execute(text("INSERT INTO records VALUES (7)"))
        with self.assertRaises(SchemaNotReadyError):
            require_runtime_schema(self.engine, self.metadata)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT * FROM records")).all(), [(7,)])

    def test_extra_legacy_columns_are_allowed(self):
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE records (id integer PRIMARY KEY, value text, legacy text)"))
        require_runtime_schema(self.engine, self.metadata)

    def test_api_lifespan_uses_check_instead_of_creating_schema(self):
        from fastapi.testclient import TestClient
        from app import main
        with mock.patch.object(main, "require_runtime_schema") as check, \
             mock.patch.object(main.Base.metadata, "create_all", side_effect=AssertionError("Startup DDL")):
            with TestClient(main.app) as client:
                self.assertEqual(client.get("/health").status_code, 200)
        check.assert_called_once_with(main.engine, main.Base.metadata)


class MigrationCredentialTests(unittest.TestCase):
    def test_normal_runtime_env_is_not_a_migration_credential_source(self):
        with self.assertRaises(ValueError):
            migration_url(Path(__file__).resolve().parents[2] / "backend/.env")

    def test_missing_or_nonpostgresql_migration_configuration_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "owner.env"
            with self.assertRaises(ValueError):
                migration_url(path)
            path.write_text("DATABASE_URL=sqlite:///unused.sqlite\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                migration_url(path)

    def test_private_owner_file_is_read_without_interpolating_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "owner.env"
            value = "postgresql://synthetic:${NOT_AN_ENV_EXPANSION}@localhost/disposable"
            path.write_text("DATABASE_URL=" + value + "\n", encoding="utf-8")
            self.assertEqual(migration_url(path), value)


if __name__ == "__main__":
    unittest.main()
