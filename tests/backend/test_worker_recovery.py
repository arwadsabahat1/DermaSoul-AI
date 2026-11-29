"""Actual worker process interruptions against a temporary PostgreSQL database."""
import io
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
import psutil
from sqlalchemy.exc import OperationalError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment
from support.analysis_fixture import photo_bytes, synthetic_processor
from app.config import settings
from app.models import Consultation
from app.models.analysis_job import AnalysisJob
from app.workers.analysis_worker import run as run_worker
from app.services import analysis_queue_service as queue
from session_helpers import SessionTestClient, session_headers


@unittest.skipUnless(os.environ.get("DERMASOUL_TEST_POSTGRES"), "Requires disposable PostgreSQL")
class WorkerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.configuration = mock.patch.dict(os.environ, ANALYSIS_LEASE_SECONDS="30", ANALYSIS_TIMEOUT_SECONDS="90")
        self.configuration.start(); self.addCleanup(self.configuration.stop)
        for name, value in (("ANALYSIS_LEASE_SECONDS", 30), ("ANALYSIS_TIMEOUT_SECONDS", 90)):
            patch = mock.patch.object(settings, name, value); patch.start(); self.addCleanup(patch.stop)
        self.environment = IsolatedEnvironment(postgres_url=os.environ["DERMASOUL_TEST_POSTGRES"], users=0, processing_seconds=45, include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.addCleanup(self.kill_owned_worker)
        self.factory = self.environment.sessions
        self.client = SessionTestClient(self.environment.app)
        self.addCleanup(self.client.close)
        self.headers = session_headers(self.factory, "patient")

    def kill_owned_worker(self):
        worker = self.environment.worker
        if not worker or worker.poll() is not None:
            return
        root = psutil.Process(worker.pid)
        processes = root.children(recursive=True) + [root]
        # Windows virtualenv Python may have a launcher plus an actual interpreter.
        # Terminate this exact test process tree, so the crash test kills the worker.
        for process in processes:
            try:
                self.assertIn("worker_fixture.py", " ".join(process.cmdline()))
                process.kill()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(processes, timeout=5)
        self.assertEqual(alive, [])
        worker.wait(timeout=5)

    def wait_for(self, condition, seconds, message):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = condition()
            if value: return value
            time.sleep(.2)
        self.fail(message)

    def row(self, identifier):
        with self.factory() as db:
            row = db.get(AnalysisJob, identifier)
            return {key: getattr(row, key) for key in ("status", "attempts", "lease_expires_at", "lease_token", "consultation_id")}

    def submit(self):
        content = photo_bytes()
        with self.factory() as db:
            row = queue.enqueue(db, "patient", "worker-recovery-key-0001", {"symptoms": "Synthetic rash"}, content, Image.open(io.BytesIO(content)))
            return row.id

    def assert_single_result(self, identifier, attempts):
        self.wait_for(lambda: self.row(identifier)["status"] == "completed", 50, "Recovered worker did not complete the job")
        row = self.row(identifier)
        self.assertEqual(row["attempts"], attempts)
        with self.factory() as db:
            self.assertEqual(db.query(Consultation).count(), 2)  # initial fixture plus one result
            self.assertIsNotNone(db.get(Consultation, row["consultation_id"]))
        self.assertEqual(len(list((self.environment.root / "uploads").glob("analysis-*.png"))), 1)
        self.assertEqual(self.client.get("/api/consultations/" + row["consultation_id"], headers=self.headers).status_code, 200)

    def test_killed_worker_recovers_after_natural_lease_expiry_without_duplicate_result(self):
        identifier = self.submit(); self.environment.start_worker()
        self.wait_for(lambda: self.row(identifier)["status"] == "processing", 25, "Worker never claimed the job")
        old = self.row(identifier)
        self.kill_owned_worker()
        # New connections/process see the durable request, with no HTTP wait on the model.
        self.environment.engine.dispose()
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers).status_code, 200)
        self.assertEqual(self.row(identifier)["status"], "processing")
        self.environment.processing_seconds = .05; self.environment.start_worker()
        self.assert_single_result(identifier, 2)
        self.assertFalse(queue.execute(self.factory, identifier, old["lease_token"], processor=lambda *_: self.fail("Stale worker computed")))

    def test_hung_model_is_stopped_by_timeout_and_request_recovers_after_restart(self):
        os.environ["ANALYSIS_TIMEOUT_SECONDS"] = "30"
        identifier = self.submit(); self.environment.processing_seconds = 90; self.environment.start_worker()
        self.wait_for(lambda: self.row(identifier)["status"] == "processing", 25, "Worker never claimed the job")
        self.wait_for(lambda: self.environment.worker.poll() is not None, 42, "Watchdog did not stop the hung worker")
        self.assertNotEqual(self.environment.worker.returncode, 0)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers).status_code, 200)
        self.assertEqual(self.row(identifier)["status"], "processing")
        self.environment.processing_seconds = .05; self.environment.start_worker()
        self.assert_single_result(identifier, 2)

    def test_slow_healthy_model_renews_lease_and_cannot_be_claimed_twice(self):
        identifier = self.submit(); self.environment.processing_seconds = 36; self.environment.start_worker()
        self.wait_for(lambda: self.row(identifier)["status"] == "processing", 25, "Worker never claimed the job")
        original_expiry = self.row(identifier)["lease_expires_at"]
        self.wait_for(lambda: self.row(identifier)["lease_expires_at"] > original_expiry, 12, "Lease heartbeat did not renew")
        self.assertIsNone(queue.claim(self.factory))
        self.assert_single_result(identifier, 1)

    def test_temporary_database_errors_do_not_end_worker_or_lose_request(self):
        identifier = self.submit()
        original_claim = queue.claim
        stop = threading.Event(); errors = []; attempts = []
        def claim(factory):
            attempts.append(1)
            if len(attempts) <= 2:
                raise OperationalError(None, None, ConnectionError("Synthetic connection interruption"))
            return original_claim(factory)
        def processor(*args):
            result = synthetic_processor(*args); stop.set(); return result
        def run():
            try: run_worker(self.factory, processor=processor, prepare=lambda: None, stop=stop)
            except BaseException as error: errors.append(type(error).__name__)
        with mock.patch.object(queue, "claim", side_effect=claim):
            thread = threading.Thread(target=run, daemon=True); thread.start()
            try:
                self.wait_for(lambda: len(attempts) >= 1, 10, "Worker never attempted a claim")
                self.assertEqual(self.client.get("/api/auth/me", headers=self.headers).status_code, 200)
                self.assert_single_result(identifier, 1)
            finally:
                stop.set(); thread.join(timeout=10)
        self.assertFalse(thread.is_alive()); self.assertEqual(errors, [])
        self.assertGreaterEqual(len(attempts), 3)


if __name__ == "__main__":
    unittest.main()
