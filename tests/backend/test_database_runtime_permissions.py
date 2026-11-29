"""Exercise deployment role grants inside the explicitly disposable test cluster."""
import os
from pathlib import Path
import unittest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from app.database import Base
from app.models import User, ConsultationModelArtifact
from app.services.report_service import save_consultation_result


@unittest.skipUnless(os.environ.get("DERMASOUL_TEST_POSTGRES"), "Disposable PostgreSQL required")
class RuntimeDatabasePermissionsTests(unittest.TestCase):
    def test_runtime_can_save_assessment_and_provenance_but_cannot_create_tables(self):
        engine = create_engine(os.environ["DERMASOUL_TEST_POSTGRES"], hide_parameters=True)
        self.addCleanup(engine.dispose)
        runtime = "dermasoul_runtime"
        backup = "dermasoul_backup"
        # The roles are fixed by the template; refuse pre-existing roles rather
        # than modifying or deleting somebody else's cluster configuration.
        with engine.connect() as connection:
            existing = connection.scalar(text("SELECT count(*) FROM pg_roles WHERE rolname IN ('dermasoul_runtime','dermasoul_backup')"))
            existing_tables = connection.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'"))
        if existing or existing_tables:
            self.skipTest("Requires fresh disposable public schema and absent deployment roles")
        try:
            with engine.begin() as connection:
                Base.metadata.create_all(connection)
                # Providers may remove PUBLIC's default database CONNECT grant.
                database = connection.scalar(text("SELECT current_database()"))
                quoted_database = connection.dialect.identifier_preparer.quote(database)
                connection.execute(text("REVOKE CONNECT ON DATABASE " + quoted_database + " FROM PUBLIC"))
                template = Path(__file__).resolve().parents[2] / "deployment/least-privilege.sql.example"
                # Compile literal percent signs in PostgreSQL format('%I', ...)
                # correctly for psycopg2's percent-based parameter syntax.
                connection.execute(text(template.read_text(encoding="utf-8")))
                # Future owner-created tables must inherit the same grants.
                connection.execute(text("CREATE TABLE future_release_probe (id integer)"))
            with engine.begin() as connection:
                flags = connection.execute(text("SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit FROM pg_roles WHERE rolname=:role"), {"role": runtime}).one()
                self.assertEqual(tuple(flags), (False, False, False, False, False, False))
                self.assertTrue(connection.scalar(text("SELECT has_database_privilege(:role,current_database(),'CONNECT')"), {"role": runtime}))
                self.assertTrue(connection.scalar(text("SELECT has_database_privilege(:role,current_database(),'CONNECT')"), {"role": backup}))
                connection.execute(text("SET LOCAL ROLE dermasoul_runtime"))
                self.assertTrue(connection.scalar(text("SELECT has_table_privilege(current_user, 'future_release_probe', 'SELECT,INSERT,UPDATE,DELETE')")))
                db = sessionmaker(bind=connection)()
                try:
                    db.add(User(id="runtime-probe", email="runtime-probe@example.org", hashed_password="unused", role="user", is_active=True))
                    db.flush()
                    result = dict(symptoms="Synthetic runtime check", predicted_disease="Eczema", disease_confidence=.7,
                        disease_confidence_level="Moderate", predicted_skin_type="Dry", skin_type_confidence=.8,
                        skin_type_confidence_level="High", risk_level="Moderate", doctor_warning="Synthetic guidance",
                        model_artifacts={"disease_model": {"sha256": "a" * 64, "size_bytes": 16, "architecture": "efficientnet-b3"}})
                    row = save_consultation_result(db, "runtime-probe", result, commit=False)
                    db.flush()
                    self.assertIsNotNone(db.get(ConsultationModelArtifact, (row.id, "disease_model")))
                finally:
                    db.close()
            with self.assertRaises(DBAPIError):
                with engine.begin() as connection:
                    connection.execute(text("SET LOCAL ROLE dermasoul_runtime"))
                    connection.execute(text("CREATE TABLE forbidden_runtime_ddl (id integer)"))
            for statement in ("ALTER TABLE future_release_probe ADD COLUMN forbidden integer",
                              "DROP TABLE future_release_probe", "TRUNCATE future_release_probe"):
                with self.subTest(statement=statement), self.assertRaises(DBAPIError):
                    with engine.begin() as connection:
                        connection.execute(text("SET LOCAL ROLE dermasoul_runtime"))
                        connection.execute(text(statement))
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE dermasoul_backup"))
                self.assertTrue(connection.scalar(text("SELECT has_table_privilege(current_user, 'consultations', 'SELECT')")))
                self.assertFalse(connection.scalar(text("SELECT has_table_privilege(current_user, 'consultations', 'UPDATE')")))
        finally:
            # Cleanup touches only tables/roles created after the empty-schema
            # precondition above. Tests never accept an application DB implicitly.
            with engine.begin() as connection:
                Base.metadata.drop_all(connection)
                connection.execute(text("DROP TABLE IF EXISTS future_release_probe"))
                for role in (runtime, backup):
                    if connection.scalar(text("SELECT count(*) FROM pg_roles WHERE rolname=:role"), {"role": role}):
                        connection.execute(text("DROP OWNED BY " + role))
                        connection.execute(text("DROP ROLE " + role))
