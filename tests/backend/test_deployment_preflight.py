"""Verify deployment checks cannot mistake examples or unsafe assets for readiness."""
import json
import itertools
import os
from pathlib import Path
import sys
import tempfile
import subprocess
import shutil
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deployment.preflight import check_configuration, inspect_assets


class DeploymentPreflightTests(unittest.TestCase):
    def setUp(self):
        self.values = dict(ENVIRONMENT="production", JWT_SECRET_KEY="synthetic-configuration-secret-000000000000",
            FRONTEND_BASE_URL="https://demo.example.org", PUBLIC_BASE_URL="https://demo.example.org",
            BACKEND_CORS_ORIGINS="https://demo.example.org", DATABASE_URL="postgresql://runtime:synthetic@127.0.0.1/demo",
            DB_STATEMENT_TIMEOUT_MS="15000", DB_LOCK_TIMEOUT_MS="3000", ANALYSIS_MAX_CONCURRENT="1",
            SMTP_ENABLED="true", SMTP_USE_TLS="true", SMTP_HOST="mail.example.org", SMTP_USERNAME="synthetic",
            SMTP_PASSWORD="DO_NOT_PRINT_THIS_PASSWORD", SMTP_FROM_EMAIL="synthetic@example.org",
            GOOGLE_CLIENT_ID="synthetic.apps.googleusercontent.com")
        self.api = {"SERVICE_ROLE": "api", "DB_IDLE_TRANSACTION_TIMEOUT_MS": "60000"}
        self.worker = {"SERVICE_ROLE": "worker", "DB_IDLE_TRANSACTION_TIMEOUT_MS": "0"}

    def checks(self, **changes):
        return {row["check"]: row for row in check_configuration(self.values | changes, self.api, self.worker)}

    def test_valid_configuration_does_not_expose_secret_values(self):
        checks = self.checks()
        self.assertTrue(all(row["status"] == "passed" for row in checks.values()))
        encoded = json.dumps(checks)
        for key in ("SMTP_PASSWORD", "JWT_SECRET_KEY", "DATABASE_URL"):
            self.assertNotIn(self.values[key], encoded)

    def test_example_secret_and_domain_are_refused(self):
        checks = self.checks(JWT_SECRET_KEY="REPLACE_WITH_A_RANDOM_SECRET_OF_AT_LEAST_32_BYTES",
            FRONTEND_BASE_URL="https://YOUR_DOMAIN", PUBLIC_BASE_URL="https://YOUR_DOMAIN")
        self.assertEqual(checks["nonexample_session_secret"]["status"], "failed")
        self.assertEqual(checks["public_https_origins"]["status"], "failed")

    def test_cross_origin_cookies_or_wildcard_cors_are_refused(self):
        self.assertEqual(self.checks(PUBLIC_BASE_URL="https://other.example.org")["same_origin_cookie_deployment"]["status"], "failed")
        self.assertEqual(self.checks(BACKEND_CORS_ORIGINS="*")["explicit_cors"]["status"], "failed")

    def test_superuser_and_unverified_remote_database_are_refused(self):
        self.assertEqual(self.checks(DATABASE_URL="postgresql://postgres@localhost/demo")["postgresql_runtime_identity"]["status"], "failed")
        self.assertEqual(self.checks(DATABASE_URL="postgresql://runtime@db.example.org/demo?sslmode=require")["remote_database_verified_tls"]["status"], "failed")
        self.assertEqual(self.checks(DATABASE_URL="postgresql://runtime@db.example.org/demo?sslmode=verify-full")["remote_database_verified_tls"]["status"], "passed")
        for url in ("postgresql://runtime@localhost/demo?host=db.example.org&sslmode=disable",
                    "postgresql://runtime@db.example.org/demo?sslmode=verify-full&sslmode=disable"):
            self.assertEqual(self.checks(DATABASE_URL=url)["remote_database_verified_tls"]["status"], "failed")

    def test_disabled_email_cannot_pass_registration_readiness(self):
        self.assertEqual(self.checks(SMTP_ENABLED="false")["transactional_email_configured"]["status"], "failed")

    def test_missing_database_deadlines_are_refused(self):
        self.assertEqual(self.checks(DB_STATEMENT_TIMEOUT_MS="0")["database_deadlines"]["status"], "failed")

    def test_service_overrides_cannot_bypass_shared_security_checks(self):
        for role in ("api", "worker"):
            for field, value, check in (("ENVIRONMENT", "development", "production_environment"),
                    ("JWT_SECRET_KEY", "short", "nonexample_session_secret"),
                    ("DATABASE_URL", "postgresql://postgres@localhost/demo", "postgresql_runtime_identity"),
                    ("BACKEND_CORS_ORIGINS", "*", "explicit_cors"),
                    ("PUBLIC_BASE_URL", "http://app.example.org", "public_https_origins"),
                    ("SMTP_USE_TLS", "false", "transactional_email_configured"),
                    ("DB_STATEMENT_TIMEOUT_MS", "0", "database_deadlines")):
                with self.subTest(role=role, field=field):
                    api, worker = dict(self.api), dict(self.worker)
                    (api if role == "api" else worker)[field] = value
                    results = {row["check"]: row["status"] for row in check_configuration(self.values, api, worker)}
                    self.assertEqual(results[role + "_" + check], "failed")

    def test_swapped_service_files_and_out_of_range_deadlines_fail(self):
        checks = check_configuration(self.values, self.worker, self.api)
        self.assertTrue(any(row["status"] == "failed" for row in checks))
        for value in ("-1", "300001", "not-a-number"):
            self.assertEqual(self.checks(DB_STATEMENT_TIMEOUT_MS=value)["bounded_database_settings"]["status"], "failed")
        self.assertEqual(self.checks(DB_LOCK_TIMEOUT_MS="15000")["bounded_database_settings"]["status"], "failed")

    def test_even_valid_separate_credentials_cannot_split_api_and_worker_databases(self):
        checks = check_configuration(self.values, self.api,
            self.worker | {"DATABASE_URL": "postgresql://runtime:synthetic@127.0.0.1/other"})
        self.assertEqual(next(row for row in checks if row["check"] == "worker_override_scope")["status"], "failed")

    def test_assets_under_public_web_root_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            photo_dir = web / "uploads"
            photo_dir.mkdir()
            checks, _ = inspect_assets({"UPLOAD_DIR": str(photo_dir)}, web)
            self.assertEqual(checks[0]["status"], "failed")

    def test_model_hashes_stream_without_inference_or_path_disclosure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / "synthetic.pth"
            model.write_bytes(b"synthetic weights")
            checks, identities = inspect_assets({"DIAGNOSIS_MODEL_PATH": str(model)}, root / "public")
            self.assertEqual(next(row for row in checks if row["check"] == "diagnosis_model_path_private_and_present")["status"], "passed")
            self.assertEqual(len(identities["DIAGNOSIS_MODEL_PATH"]["sha256"]), 64)
            self.assertNotIn(str(root), json.dumps(identities))


class ReleaseGateTests(unittest.TestCase):
    def test_gate_fails_for_failure_skip_and_cancellation(self):
        import yaml
        root = Path(__file__).resolve().parents[2]
        workflow = yaml.safe_load((root / ".github/workflows/release-checks.yml").read_text(encoding="utf-8"))
        gate = workflow["jobs"]["release-gate"]
        self.assertEqual(set(gate["needs"]), {"verify", "dependencies"})
        self.assertEqual(gate["if"], "always()")
        git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        bash = str(git_bash) if os.name == "nt" and git_bash.is_file() else shutil.which("bash")
        if not bash:
            self.skipTest("Bash required to execute the actual release gate")
        for functional, security in itertools.product(("success", "failure", "skipped", "cancelled"), repeat=2):
            with self.subTest(functional=functional, security=security):
                result = subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", gate["steps"][0]["run"]],
                    env={**os.environ, "VERIFY_RESULT": functional, "DEPENDENCIES_RESULT": security}, capture_output=True, timeout=15)
                self.assertEqual(result.returncode == 0, functional == security == "success")

    def test_workflow_keeps_immutable_actions_and_production_browser_checks(self):
        import yaml
        root = Path(__file__).resolve().parents[2]
        workflow = yaml.safe_load((root / ".github/workflows/release-checks.yml").read_text(encoding="utf-8"))
        for job in workflow["jobs"].values():
            self.assertFalse(job.get("continue-on-error", False))
            for step in job.get("steps", []):
                self.assertFalse(step.get("continue-on-error", False))
                if "uses" in step:
                    self.assertRegex(step["uses"], r"^actions/[a-z-]+@[a-f0-9]{40}$")
        browser = next(step for step in workflow["jobs"]["verify"]["steps"] if step.get("name") == "Critical browser workflows")
        self.assertEqual(browser["env"]["DERMASOUL_TEST_PREVIEW"], "1")
