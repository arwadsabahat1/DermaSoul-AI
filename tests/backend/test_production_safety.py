"""Production safeguards, exercised without provider calls or inference imports."""
import os
import unittest
from unittest import mock

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.config import Settings, settings
from app.database import engine_options
from app.middleware.csrf import CSRFMiddleware
from app.middleware.private_responses import PrivateResponsesMiddleware
from app.services import readiness_service


def production(**overrides):
    values = dict(DATABASE_URL="postgresql://synthetic@localhost/test",
        JWT_SECRET_KEY="synthetic-test-secret-never-production-123456", ENVIRONMENT="production",
        FRONTEND_BASE_URL="https://app.example.org", BACKEND_CORS_ORIGINS="https://app.example.org",
        PUBLIC_BASE_URL="https://app.example.org", DB_IDLE_TRANSACTION_TIMEOUT_MS=60000,
        DB_STATEMENT_TIMEOUT_MS=15000, DB_LOCK_TIMEOUT_MS=3000)
    return Settings(_env_file=None, **(values | overrides))


class ProductionConfigurationTests(unittest.TestCase):
    def test_valid_production_settings_enable_host_only_secure_sessions(self):
        config = production()
        self.assertTrue(config.session_cookie_secure)
        self.assertEqual(config.session_cookie_name, "__Host-dermasoul_session")

    def test_production_refuses_missing_database_deadlines(self):
        for field in ("DB_STATEMENT_TIMEOUT_MS", "DB_LOCK_TIMEOUT_MS"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                production(**{field: 0})

    def test_example_secrets_cannot_start_a_production_service(self):
        for secret in ("REPLACE_WITH_A_RANDOM_SECRET_OF_AT_LEAST_32_BYTES", "use-a-long-random-string-in-production"):
            with self.subTest(secret=secret), self.assertRaises(ValidationError): production(JWT_SECRET_KEY=secret)

    def test_cors_and_transport_reject_wildcards_credentials_paths_and_http(self):
        for origin in ("*", "https://*.example.org", "http://app.example.org", "https://user:pass@app.example.org", "https://app.example.org/path", "https://other.example.org"):
            with self.subTest(origin=origin), self.assertRaises(ValidationError):
                production(BACKEND_CORS_ORIGINS=origin)

    def test_database_tls_and_cookie_guards_remain_enforced(self):
        for overrides in ({"DATABASE_URL": "sqlite:///test.sqlite"}, {"SMTP_ENABLED": True, "SMTP_USE_TLS": False}, {"FRONTEND_BASE_URL": "http://localhost:5173"}, {"JWT_SECRET_KEY": "short"}):
            # Avoid duplicate constructor keywords while keeping all guard inputs explicit.
            values = production().model_dump() | overrides
            with self.subTest(fields=list(overrides)), self.assertRaises(ValidationError):
                Settings(_env_file=None, **values)

    def test_local_settings_retain_zero_deadlines_and_sqlite_support(self):
        config = Settings(_env_file=None, DATABASE_URL="sqlite:///unused.sqlite", JWT_SECRET_KEY="test", ENVIRONMENT="test")
        self.assertFalse(config.session_cookie_secure)
        self.assertEqual(engine_options(config), {"connect_args": {"check_same_thread": False}})

    def test_worker_can_keep_idle_transaction_deadline_disabled_during_inference(self):
        config = production(SERVICE_ROLE="worker", DB_IDLE_TRANSACTION_TIMEOUT_MS=0)
        self.assertIn("idle_in_transaction_session_timeout=0", engine_options(config)["connect_args"]["options"])


class PrivateResponseTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        @app.get("/api/private")
        def private(): return {"synthetic": "private medical response"}
        @app.get("/api/denied")
        def denied(): raise HTTPException(403, "Access denied")
        @app.post("/api/change")
        def change(): return {"ok": True}
        app.add_middleware(CSRFMiddleware)
        app.add_middleware(PrivateResponsesMiddleware)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_private_success_error_missing_and_csrf_responses_are_not_cacheable(self):
        for response in (self.client.get("/api/private"), self.client.get("/api/denied"),
                         self.client.get("/api/missing"), self.client.post("/api/change")):
            with self.subTest(status=response.status_code):
                self.assertEqual(response.headers["cache-control"], "private, no-store")
                self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                self.assertIn("Cookie", response.headers["vary"])

    def test_cors_vary_and_streamed_bytes_are_preserved(self):
        from starlette.middleware.cors import CORSMiddleware
        from starlette.responses import StreamingResponse
        app = FastAPI()
        @app.get("/api/photo")
        def photo(): return StreamingResponse(iter([b"synthetic", b"-photo"]), media_type="image/png")
        app.add_middleware(CORSMiddleware, allow_origins=["https://app.example.org"], allow_credentials=True)
        app.add_middleware(PrivateResponsesMiddleware)
        with TestClient(app) as client:
            result = client.get("/api/photo", headers={"Origin": "https://app.example.org"})
        self.assertEqual(result.content, b"synthetic-photo")
        self.assertIn("Origin", result.headers["vary"])
        self.assertEqual(result.headers["access-control-allow-origin"], "https://app.example.org")


class ReadinessFailureTests(unittest.TestCase):
    def test_database_failure_returns_unavailable_without_private_error_values(self):
        with mock.patch("app.database.SessionLocal", side_effect=RuntimeError("PRIVATE_PASSWORD")):
            payload, status = readiness_service.probe_queue_readiness()
        self.assertEqual(status, 503)
        self.assertFalse(payload["ready"])
        self.assertNotIn("PRIVATE", str(payload))

    def test_unavailable_worker_does_not_report_ready(self):
        with mock.patch("app.database.SessionLocal"), mock.patch("app.services.analysis_queue_service.worker_health", return_value={"available":False,"queued":1}):
            payload, status = readiness_service.probe_queue_readiness()
        self.assertEqual(status, 503)
        self.assertFalse(payload["ready"])


class ProxyTrustTests(unittest.TestCase):
    def setUp(self):
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
        app = FastAPI()
        @app.get("/")
        def details(request: Request):
            return {"client":request.client.host,"scheme":request.url.scheme}
        self.app = ProxyHeadersMiddleware(app, trusted_hosts=["127.0.0.1"])

    def test_untrusted_peer_cannot_spoof_client_address_or_https(self):
        with TestClient(self.app, client=("198.51.100.5",123)) as client:
            response = client.get("/", headers={"X-Forwarded-For":"203.0.113.99","X-Forwarded-Proto":"https"})
        self.assertEqual(response.json(), {"client":"198.51.100.5","scheme":"http"})

    def test_trusted_proxy_uses_the_nearest_untrusted_client(self):
        with TestClient(self.app, client=("127.0.0.1",123)) as client:
            response = client.get("/", headers={"X-Forwarded-For":"203.0.113.99, 198.51.100.5","X-Forwarded-Proto":"https"})
        self.assertEqual(response.json(), {"client":"198.51.100.5","scheme":"https"})


@unittest.skipUnless(os.environ.get("DERMASOUL_TEST_POSTGRES"), "Disposable PostgreSQL required")
class DatabaseDeadlineTests(unittest.TestCase):
    def make_engine(self, **overrides):
        values = production().model_dump() | {"DATABASE_URL": os.environ["DERMASOUL_TEST_POSTGRES"]} | overrides
        config = Settings(_env_file=None, **values)
        engine = create_engine(config.DATABASE_URL, **engine_options(config), hide_parameters=True)
        self.addCleanup(engine.dispose)
        return engine

    def test_real_api_and_worker_connections_apply_different_idle_policies(self):
        for overrides, expected in (({}, "1min"), ({"SERVICE_ROLE": "worker", "DB_IDLE_TRANSACTION_TIMEOUT_MS": 0}, "0")):
            with self.subTest(expected=expected):
                engine = self.make_engine(**overrides)
                with engine.connect() as connection:
                    self.assertEqual(connection.scalar(text("SHOW idle_in_transaction_session_timeout")), expected)

    def test_real_lock_wait_expires_and_waiting_connection_remains_usable(self):
        engine = self.make_engine(DB_STATEMENT_TIMEOUT_MS=1000, DB_LOCK_TIMEOUT_MS=100)
        with engine.connect() as owner, engine.connect() as waiter:
            owner.execute(text("SELECT pg_advisory_xact_lock(743910628)"))
            with self.assertRaises(DBAPIError):
                waiter.execute(text("SELECT pg_advisory_xact_lock(743910628)"))
            waiter.rollback()
            self.assertEqual(waiter.scalar(text("SELECT 1")), 1)
            owner.rollback()

    def test_real_postgresql_applies_deadlines_and_cancels_slow_query(self):
        values = production().model_dump() | {"DATABASE_URL":os.environ["DERMASOUL_TEST_POSTGRES"],
            "DB_STATEMENT_TIMEOUT_MS":150, "DB_LOCK_TIMEOUT_MS":100}
        config = Settings(_env_file=None, **values)
        engine = create_engine(config.DATABASE_URL, **engine_options(config), hide_parameters=True)
        try:
            with engine.connect() as connection:
                self.assertEqual(connection.scalar(text("SHOW statement_timeout")), "150ms")
                self.assertEqual(connection.scalar(text("SHOW lock_timeout")), "100ms")
                with self.assertRaises(DBAPIError):
                    connection.execute(text("SELECT pg_sleep(1)"))
                connection.rollback()
                self.assertEqual(connection.scalar(text("SELECT 1")), 1)
        finally:
            engine.dispose()
