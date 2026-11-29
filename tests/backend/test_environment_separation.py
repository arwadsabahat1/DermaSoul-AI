"""Production configuration isolation; no live database, provider or model access."""
import contextlib
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pydantic import ValidationError
from app import config
from test_production_safety import production


class EnvironmentSeparationTests(unittest.TestCase):
    def test_development_reads_its_existing_env_independent_of_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text("DATABASE_URL=sqlite:///synthetic.sqlite\nJWT_SECRET_KEY=local-only\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(config, "BACKEND_ROOT", root):
                loaded = config.load_settings()
            self.assertEqual(loaded.JWT_SECRET_KEY, "local-only")
            self.assertFalse(loaded.session_cookie_secure)

    def test_production_missing_credentials_never_reads_local_env(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text("DATABASE_URL=postgresql://secret:PRIVATE_DB@localhost/demo\n"
                                      "JWT_SECRET_KEY=PRIVATE_SESSION_SECRET_FROM_LOCAL_FILE\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"ENVIRONMENT": "production"}, clear=True), \
                    mock.patch.object(config, "BACKEND_ROOT", root), \
                    self.assertRaises(RuntimeError) as raised:
                config.load_settings()
            self.assertNotIn("PRIVATE", str(raised.exception))
            self.assertTrue(raised.exception.__suppress_context__)

    def test_explicit_production_environment_does_not_inherit_local_email_credentials(self):
        values = production().model_dump()
        environment = {key: str(value).lower() if isinstance(value, bool) else str(value)
                       for key, value in values.items()}
        environment.pop("SMTP_PASSWORD")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text("SMTP_PASSWORD=PRIVATE_LOCAL_EMAIL_PASSWORD\n", encoding="utf-8")
            with mock.patch.dict(os.environ, environment, clear=True), mock.patch.object(config, "BACKEND_ROOT", root):
                loaded = config.load_settings()
            self.assertEqual(loaded.SMTP_PASSWORD, "")
            self.assertTrue(loaded.session_cookie_secure)

    def test_production_cannot_be_enabled_only_inside_development_dotenv(self):
        values = production().model_dump()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text("\n".join(f"{key}={value}" for key, value in values.items()), encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(config, "BACKEND_ROOT", root), \
                    self.assertRaises(RuntimeError):
                config.load_settings()

    def test_remote_database_requires_certificate_verification(self):
        for suffix in ("", "?sslmode=disable", "?sslmode=require", "?sslmode=verify-full&sslmode=disable"):
            with self.subTest(suffix=suffix), self.assertRaises(ValidationError):
                production(DATABASE_URL="postgresql://runtime:synthetic@db.example.org/demo" + suffix)
        production(DATABASE_URL="postgresql://runtime:synthetic@db.example.org/demo?sslmode=verify-full")
        with self.assertRaises(ValidationError):
            production(DATABASE_URL="postgresql://runtime:synthetic@localhost/demo?host=db.example.org&sslmode=disable")

    def test_public_origins_and_ports_must_be_safe_and_match(self):
        for value in ("http://app.example.org", "https://elsewhere.example.org", "https://app.example.org/path",
                      "https://user:PRIVATE_PASSWORD@app.example.org", "https://app.example.org:invalid"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                production(PUBLIC_BASE_URL=value)
        with self.assertRaises(ValidationError):
            production(FRONTEND_BASE_URL="https://YOUR_DOMAIN", PUBLIC_BASE_URL="https://YOUR_DOMAIN",
                       BACKEND_CORS_ORIGINS="https://YOUR_DOMAIN")

    def test_api_and_worker_reject_each_others_transaction_policy_and_role(self):
        with self.assertRaises(ValidationError):
            production(DB_IDLE_TRANSACTION_TIMEOUT_MS=0)
        with self.assertRaises(ValidationError):
            production(SERVICE_ROLE="worker", DB_IDLE_TRANSACTION_TIMEOUT_MS=60000)
        api = production()
        worker = production(SERVICE_ROLE="worker", DB_IDLE_TRANSACTION_TIMEOUT_MS=0)
        api.require_service_role("api")
        worker.require_service_role("worker")
        for settings, expected in ((api, "worker"), (worker, "api")):
            with self.assertRaises(RuntimeError):
                settings.require_service_role(expected)

    def test_invalid_environment_and_unbounded_or_inverted_deadlines_are_rejected(self):
        for changes in ({"ENVIRONMENT": "prodution"}, {"DB_LOCK_TIMEOUT_MS": 15000},
                        {"DB_STATEMENT_TIMEOUT_MS": 300001}, {"SERVICE_ROLE": "unknown"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                production(**changes)
        self.assertEqual(production(ENVIRONMENT=" Production ").ENVIRONMENT, "production")

    def test_validation_error_text_hides_input_values(self):
        with self.assertRaises(ValidationError) as raised:
            production(JWT_SECRET_KEY="PRIVATE_SHORT_SECRET")
        self.assertNotIn("PRIVATE_SHORT_SECRET", str(raised.exception))

    def test_wrong_api_role_stops_before_schema_access(self):
        from app import main
        from fastapi.testclient import TestClient
        worker = production(SERVICE_ROLE="worker", DB_IDLE_TRANSACTION_TIMEOUT_MS=0)
        with mock.patch.object(main, "settings", worker), \
                mock.patch.object(main, "require_runtime_schema") as schema:
            with self.assertRaises(RuntimeError):
                with TestClient(main.app):
                    pass
        schema.assert_not_called()

    def test_wrong_worker_role_stops_before_queue_access_or_model_loading(self):
        from app.workers import analysis_worker
        factory, prepare = mock.Mock(), mock.Mock()
        with mock.patch.object(analysis_worker, "settings", production()), self.assertRaises(RuntimeError):
            analysis_worker.run(factory=factory, prepare=prepare)
        factory.assert_not_called()
        prepare.assert_not_called()


class ProductionDraftTests(unittest.TestCase):
    def test_generator_cannot_write_inside_checkout(self):
        from deployment.prepare_environment import prepare_environment
        with self.assertRaises(ValueError):
            prepare_environment(Path(__file__).resolve().parents[2] / "deployment/private-draft")

    @unittest.skipUnless(os.name == "posix", "Production host POSIX permissions required")
    def test_drafts_are_private_unique_and_never_overwrite_an_existing_installation(self):
        from deployment.prepare_environment import prepare_environment
        from dotenv import dotenv_values
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root / "first", root / "second"
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                prepare_environment(first)
                prepare_environment(second)
            one = dotenv_values(first / "production.env", interpolate=False)
            two = dotenv_values(second / "production.env", interpolate=False)
            self.assertGreaterEqual(len(one["JWT_SECRET_KEY"]), 64)
            self.assertNotEqual(one["JWT_SECRET_KEY"], two["JWT_SECRET_KEY"])
            self.assertNotIn(one["JWT_SECRET_KEY"], output.getvalue())
            self.assertIn("REPLACE", one["DATABASE_URL"])
            self.assertEqual(stat.S_IMODE(first.stat().st_mode), 0o700)
            for name in ("production.env", "api.env", "worker.env"):
                self.assertEqual(stat.S_IMODE((first / name).stat().st_mode), 0o600)
            before = (first / "production.env").read_bytes()
            with self.assertRaises(FileExistsError):
                prepare_environment(first)
            self.assertEqual((first / "production.env").read_bytes(), before)

    def test_templates_match_valid_runtime_settings_after_replacing_placeholders(self):
        from dotenv import dotenv_values
        from deployment.preflight import check_configuration
        root = Path(__file__).resolve().parents[2] / "deployment"
        common = dict(dotenv_values(root / "production.env.example", interpolate=False))
        common.update(ENVIRONMENT="production", JWT_SECRET_KEY="synthetic-only-configuration-secret-0000000000",
                      DATABASE_URL="postgresql://runtime:synthetic@127.0.0.1/disposable",
                      FRONTEND_BASE_URL="https://app.example.org", PUBLIC_BASE_URL="https://app.example.org",
                      BACKEND_CORS_ORIGINS="https://app.example.org", SMTP_ENABLED="true",
                      SMTP_USERNAME="synthetic", SMTP_PASSWORD="synthetic", SMTP_FROM_EMAIL="synthetic@example.org",
                      GOOGLE_CLIENT_ID="synthetic.apps.googleusercontent.com")
        api = dict(dotenv_values(root / "api.env.example", interpolate=False))
        worker = dict(dotenv_values(root / "worker.env.example", interpolate=False))
        for overrides in (api, worker):
            config.Settings(_env_file=None, **(common | overrides))
        checks = check_configuration(common, api, worker)
        self.assertTrue(all(row["status"] == "passed" for row in checks), checks)
