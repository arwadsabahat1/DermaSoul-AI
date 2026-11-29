import io
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from unittest import mock
from fastapi import FastAPI, HTTPException
from PIL import Image
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.analysis_fixture import photo_bytes, synthetic_processor
from session_helpers import SessionTestClient, session_headers
from app.config import settings
from app.database import Base, get_db
from app.models import User, Consultation
from app.models.analysis_job import AnalysisJob
from app.middleware.csrf import CSRFMiddleware
from app.routers import auth_router, diagnosis_router, consultation_router
from app.services import analysis_queue_service as queue
from app.services.request_limit_service import DatabaseRateLimiter
from app.services.session_service import now
from app.utils.security import hash_password


@compiles(JSONB, "sqlite")
def sqlite_json(_type, _compiler, **_kwargs):
    return "JSON"


class AnalysisQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = hash_password("QueueTest123!")
        cls.content = photo_bytes()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.engine = create_engine("sqlite:///" + str(Path(self.temp.name) / "queue.sqlite"), connect_args={"check_same_thread": False, "timeout": 20})
        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, autoflush=False)
        for name, value in (("UPLOAD_DIR", self.temp.name), ("SMTP_ENABLED", False), ("ANALYSIS_USER_REQUESTS_PER_WINDOW", 100)):
            patch = mock.patch.object(settings, name, value); patch.start(); self.addCleanup(patch.stop)
        with self.factory() as db:
            for name in ("owner", "other", "admin"):
                db.add(User(id=name, email=name + "@example.org", hashed_password=self.password, role="admin" if name == "admin" else "user", is_active=True))
            db.commit()
        self.app = FastAPI(); self.app.add_middleware(CSRFMiddleware)
        self.app.state.rate_limiter = DatabaseRateLimiter(self.factory)
        def isolated_db():
            with self.factory() as db: yield db
        self.app.dependency_overrides[get_db] = isolated_db
        for router in (auth_router.router, diagnosis_router.router, consultation_router.router): self.app.include_router(router)
        self.client = SessionTestClient(self.app); self.addCleanup(self.client.close)
        self.headers = {name: session_headers(self.factory, name) for name in ("owner", "other", "admin")}

    def submit(self, actor="owner", key=None, symptoms="Synthetic itchy rash", content=None):
        return self.client.post("/api/diagnosis/analyze", files={"image": ("sample.png", content or self.content, "image/png")},
            data={"symptoms": symptoms}, headers={**self.headers[actor], "Idempotency-Key": key or uuid.uuid4().hex})

    def complete(self, identity=None):
        identity = identity or queue.claim(self.factory)
        self.assertIsNotNone(identity)
        self.assertTrue(queue.execute(self.factory, *identity, processor=synthetic_processor))
        return identity

    def test_enqueue_does_not_run_models_and_repeated_request_returns_same_job(self):
        key = uuid.uuid4().hex
        with mock.patch.object(diagnosis_router, "run_image_diagnosis", side_effect=AssertionError("HTTP must not run a model")):
            first, second = self.submit(key=key), self.submit(key=key)
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(self.submit(key=key, symptoms="Different symptoms").status_code, 409)
        with self.factory() as db:
            self.assertEqual(db.query(AnalysisJob).count(), 1); self.assertEqual(db.query(Consultation).count(), 0)

    def test_job_result_privacy_and_completed_assessment_survive_retries(self):
        identifier = self.submit().json()["id"]
        for actor in ("other", "admin"):
            for suffix in ("", "/result"):
                self.assertEqual(self.client.get("/api/diagnosis/jobs/" + identifier + suffix, headers=self.headers[actor]).status_code, 404)
        self.assertEqual(self.client.get("/api/diagnosis/jobs/" + identifier + "/result", headers=self.headers["owner"]).status_code, 409)
        identity = self.complete()
        self.assertFalse(queue.execute(self.factory, *identity, processor=synthetic_processor))
        self.assertIsNone(queue.claim(self.factory))
        result = self.client.get("/api/diagnosis/jobs/" + identifier + "/result", headers=self.headers["owner"])
        self.assertEqual(result.status_code, 200, result.text)
        with self.factory() as db:
            self.assertEqual(db.query(Consultation).count(), 1)
            row = db.get(AnalysisJob, identifier); self.assertIsNone(row.image_bytes); self.assertEqual(row.payload, {})
        summary = self.client.get("/api/diagnosis/jobs", headers=self.headers["owner"])
        self.assertNotIn("Synthetic itchy rash", summary.text)

    def test_parallel_claims_obey_global_concurrency_cap(self):
        self.submit(); self.submit(actor="other")
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(lambda _: queue.claim(self.factory), range(4)))
        identities = [item for item in claims if item]
        self.assertEqual(len(identities), 1)
        self.complete(identities[0]); self.assertIsNotNone(queue.claim(self.factory))

    def test_expired_lease_is_recovered_and_stale_worker_cannot_save(self):
        identifier = self.submit().json()["id"]
        old = queue.claim(self.factory)
        with self.factory() as db:
            db.get(AnalysisJob, identifier).lease_expires_at = now() - timedelta(seconds=1); db.commit()
        fresh = queue.claim(self.factory)
        self.assertNotEqual(old[1], fresh[1])
        self.assertFalse(queue.execute(self.factory, *old, processor=synthetic_processor))
        self.complete(fresh)
        with self.factory() as db: self.assertEqual(db.query(Consultation).count(), 1)

    def test_transient_failure_retries_but_validation_failure_does_not(self):
        identifier = self.submit().json()["id"]; identity = queue.claim(self.factory)
        queue.fail(self.factory, *identity, TimeoutError("PRIVATE patient details"))
        self.assertIsNone(queue.claim(self.factory))
        with self.factory() as db:
            row = db.get(AnalysisJob, identifier); self.assertEqual(row.status, "queued"); self.assertIsNotNone(row.image_bytes)
            self.assertNotIn("PRIVATE", row.error_message); row.available_at = now(); db.commit()
        identity = queue.claim(self.factory); queue.fail(self.factory, *identity, HTTPException(400, "Please upload a clearer photo."))
        with self.factory() as db:
            row = db.get(AnalysisJob, identifier); self.assertEqual(row.status, "failed"); self.assertIsNone(row.image_bytes)

    def test_account_deletion_and_disable_do_not_publish_a_result(self):
        identifier = self.submit().json()["id"]; identity = queue.claim(self.factory)
        with self.factory() as db: db.get(User, "owner").is_active = False; db.commit()
        with self.assertRaises(HTTPException): queue.execute(self.factory, *identity, processor=synthetic_processor)
        with self.factory() as db:
            db.delete(db.get(User, "owner")); db.commit()
            self.assertIsNone(db.get(AnalysisJob, identifier)); self.assertEqual(db.query(Consultation).count(), 0)

    def test_queue_backpressure_and_invalid_inputs_do_not_create_orphan_files(self):
        self.assertEqual(self.submit(content=b"not a picture").status_code, 400)
        self.assertEqual(self.submit(key="bad").status_code, 400)
        with mock.patch.object(settings, "ANALYSIS_MAX_PENDING_PER_USER", 1):
            self.assertEqual(self.submit().status_code, 202); self.assertEqual(self.submit().status_code, 429)
        with mock.patch.object(settings, "ANALYSIS_MAX_PENDING", 1): self.assertEqual(self.submit(actor="other").status_code, 429)
        self.assertFalse(list(Path(self.temp.name).glob("*.png")))

    def test_queue_photos_drop_metadata_without_changing_pixels(self):
        from PIL.PngImagePlugin import PngInfo
        source = Image.open(io.BytesIO(self.content)); info = PngInfo(); info.add_text("location", "PRIVATE GPS")
        buffer = io.BytesIO(); source.save(buffer, format="PNG", pnginfo=info)
        identifier = self.submit(content=buffer.getvalue()).json()["id"]
        with self.factory() as db:
            stored = db.get(AnalysisJob, identifier).image_bytes
            self.assertNotIn(b"PRIVATE", stored)
            with Image.open(io.BytesIO(stored)) as image: self.assertEqual(image.tobytes(), source.tobytes())

    def test_deleting_an_assessment_also_removes_temporary_result_copy(self):
        identifier = self.submit().json()["id"]; self.complete()
        with self.factory() as db: consultation_id = db.get(AnalysisJob, identifier).consultation_id
        self.assertEqual(self.client.delete("/api/consultations/" + consultation_id, headers=self.headers["owner"]).status_code, 200)
        self.assertEqual(self.client.get("/api/diagnosis/jobs/" + identifier + "/result", headers=self.headers["owner"]).status_code, 410)
        with self.factory() as db: self.assertIsNone(db.get(AnalysisJob, identifier).result)

    def test_exhausted_crashed_jobs_and_old_waiting_inputs_are_purged(self):
        identifier = self.submit().json()["id"]; queue.claim(self.factory)
        with self.factory() as db:
            job = db.get(AnalysisJob, identifier); job.attempts = settings.ANALYSIS_MAX_ATTEMPTS
            job.lease_expires_at = now() - timedelta(seconds=1); db.commit()
        self.assertIsNone(queue.claim(self.factory))
        with self.factory() as db:
            row = db.get(AnalysisJob, identifier); self.assertEqual(row.status, "failed"); self.assertIsNone(row.image_bytes)
        old = self.submit().json()["id"]
        with self.factory() as db: db.get(AnalysisJob, old).created_at = now() - timedelta(days=2); db.commit()
        orphan = Path(self.temp.name) / ("analysis-" + identifier + ".png")
        legacy = Path(self.temp.name) / "older-upload.png"
        orphan.write_bytes(self.content); legacy.write_bytes(self.content)
        queue.cleanup(self.factory)
        with self.factory() as db: self.assertEqual(db.get(AnalysisJob, old).status, "failed")
        self.assertFalse(orphan.exists()); self.assertTrue(legacy.exists())

    def test_failed_completion_rolls_back_assessment_and_removes_uncommitted_photo(self):
        self.submit(); identity = queue.claim(self.factory)
        original = queue.save_consultation_result
        def fail_after_insert(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("Simulated transaction failure")
        with mock.patch.object(queue, "save_consultation_result", side_effect=fail_after_insert):
            with self.assertRaises(RuntimeError): queue.execute(self.factory, *identity, processor=synthetic_processor)
        with self.factory() as db: self.assertEqual(db.query(Consultation).count(), 0)
        self.assertFalse(list(Path(self.temp.name).glob("*.png")))

    def test_smtp_failure_cannot_retry_an_already_completed_assessment(self):
        from support.analysis_fixture import synthetic_result
        self.submit(); identity = queue.claim(self.factory)
        def high_risk(db, user, payload, content):
            result = synthetic_result(payload); result["risk_level"] = "High"; return result
        with mock.patch("app.services.notification_service.send_high_risk_alert_email", side_effect=RuntimeError("SMTP unavailable")) as mail:
            self.assertTrue(queue.execute(self.factory, *identity, processor=high_risk))
        mail.assert_called_once()
        self.assertIsNone(queue.claim(self.factory))
        with self.factory() as db: self.assertEqual(db.query(Consultation).count(), 1)

    def test_lossless_queue_copy_can_exceed_original_upload_size_without_being_truncated(self):
        import random
        source = Image.frombytes("RGB", (1024, 1024), random.Random(3).randbytes(1024 * 1024 * 3))
        buffer = io.BytesIO(); source.save(buffer, format="JPEG", quality=40)
        self.assertLess(len(buffer.getvalue()), 1024 * 1024)
        with mock.patch.object(settings, "MAX_IMAGE_SIZE_MB", 1):
            identifier = self.submit(content=buffer.getvalue()).json()["id"]
            with self.factory() as db: self.assertGreater(len(db.get(AnalysisJob, identifier).image_bytes), 1024 * 1024)
            identity = queue.claim(self.factory)
            with mock.patch.object(diagnosis_router, "validate_image_not_blurry", return_value=50), \
                    mock.patch.object(diagnosis_router, "validate_visible_skin", return_value={}), \
                    mock.patch.object(diagnosis_router, "run_image_diagnosis", side_effect=RuntimeError("Reached model inference")):
                with self.assertRaisesRegex(RuntimeError, "Reached model inference"):
                    queue.execute(self.factory, *identity)
