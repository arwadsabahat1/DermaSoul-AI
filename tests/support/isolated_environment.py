"""Disposable application database, photos and separately running analysis worker."""
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, event, text, delete
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.models import User, Profile, Consultation, Dermatologist
from app.models.analysis_job import AnalysisWorker
from app.models.doctor_review import DoctorAccess
from app.middleware.csrf import CSRFMiddleware
from app.middleware.request_limits import RequestLimitsMiddleware
from app.middleware.private_responses import PrivateResponsesMiddleware
from app.services.request_limit_service import DatabaseRateLimiter
from app.utils.security import hash_password
from support.analysis_fixture import photo_bytes

TEST_PASSWORD = "IsolatedTest123!"


@compiles(JSONB, "sqlite")
def sqlite_json(_type, _compiler, **_kwargs):
    return "JSON"


def test_engine(database_url, schema=""):
    if schema:
        if not re.fullmatch(r"dermasoul_verification_[a-f0-9]{24}", schema):
            raise ValueError("Refusing a non-test schema")
        engine = create_engine(database_url, connect_args={"options": "-csearch_path=" + schema, "connect_timeout": 15},
                               pool_pre_ping=True, pool_size=5, max_overflow=10, pool_timeout=30, hide_parameters=True)
        with engine.connect() as connection:
            if connection.scalar(text("SELECT current_schema()")) != schema:
                raise ValueError("Test schema isolation failed")
    else:
        filename = Path(database_url.removeprefix("sqlite:///")).resolve()
        if not filename.parent.name.startswith("dermasoul-verification-"):
            raise ValueError("Refusing a non-test SQLite database")
        engine = create_engine(database_url, connect_args={"check_same_thread": False, "timeout": 30}, hide_parameters=True)
        @event.listens_for(engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine


class IsolatedEnvironment:
    def __init__(self, postgres_url=None, users=5, real_models=False, processing_seconds=2, include_analysis_routes=True):
        self.temp = tempfile.TemporaryDirectory(prefix="dermasoul-verification-")
        self.root = Path(self.temp.name)
        self.worker = None; self.schema = ""; self.admin_engine = None
        self.real_models = real_models; self.processing_seconds = processing_seconds
        self.run_id = os.environ.get("DERMASOUL_VERIFICATION_RUN_ID", uuid.uuid4().hex)
        self.previous = {name: getattr(settings, name) for name in (
            "UPLOAD_DIR", "SMTP_ENABLED", "REVIEW_EMAIL_WORKER_ENABLED", "GOOGLE_CLIENT_ID", "FRONTEND_BASE_URL",
            "AUTH_IP_REQUESTS_PER_WINDOW", "ANALYSIS_IP_REQUESTS_PER_HOUR")}
        self.database_url = postgres_url or "sqlite:///" + str(self.root / "verification.sqlite")
        if postgres_url:
            if not postgres_url.startswith(("postgresql://", "postgresql+psycopg2://")):
                raise ValueError("PostgreSQL required")
            self.schema = "dermasoul_verification_" + uuid.uuid4().hex[:24]
            self.admin_engine = create_engine(postgres_url, hide_parameters=True)
            with self.admin_engine.begin() as connection: connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = test_engine(self.database_url, self.schema)
        self.sessions = sessionmaker(bind=self.engine, autoflush=False)
        self.pool_current = 0; self.pool_peak = 0
        @event.listens_for(self.engine, "checkout")
        def checkout(*_):
            self.pool_current += 1; self.pool_peak = max(self.pool_peak, self.pool_current)
        @event.listens_for(self.engine, "checkin")
        def checkin(*_): self.pool_current -= 1
        Base.metadata.create_all(self.engine)
        uploads = self.root / "uploads"; uploads.mkdir(); (uploads / "sample.png").write_bytes(photo_bytes())
        settings.UPLOAD_DIR = str(uploads); settings.SMTP_ENABLED = False
        settings.REVIEW_EMAIL_WORKER_ENABLED = False; settings.GOOGLE_CLIENT_ID = ""
        settings.FRONTEND_BASE_URL = "http://127.0.0.1:5175"
        # All simulated clients share loopback. Account limits and CSRF stay enabled.
        settings.AUTH_IP_REQUESTS_PER_WINDOW = 10000; settings.ANALYSIS_IP_REQUESTS_PER_HOUR = 10000
        password = hash_password(TEST_PASSWORD)
        with self.sessions() as db:
            for name in ["patient", "doctor", "other", "admin"] + [f"load{i}" for i in range(users)]:
                db.add(User(id=name, email=name + "@example.org", hashed_password=password,
                            role="admin" if name == "admin" else "user", is_active=True))
            db.flush()
            db.add(Profile(user_id="patient", full_name="Synthetic Test Patient"))
            db.add(Dermatologist(id="doctor-profile", full_name="Dr Synthetic Test", city="Test city", is_active=True))
            db.flush()
            db.add(DoctorAccess(id="doctor-access", user_id="doctor", dermatologist_id="doctor-profile", approved_by="admin", credential_reference="Isolated test", is_active=True))
            db.add(Consultation(id="saved-assessment", user_id="patient", image_filename="sample.png", symptoms="Synthetic itchy rash",
                predicted_disease="Eczema", disease_confidence=.7, disease_confidence_level="Moderate", predicted_skin_type="Dry",
                skin_type_confidence=.8, skin_type_confidence_level="High", risk_level="Moderate", doctor_warning="Synthetic test guidance."))
            db.commit()
        self.app = FastAPI()
        self.app.state.rate_limiter = DatabaseRateLimiter(self.sessions)
        self.app.add_middleware(RequestLimitsMiddleware); self.app.add_middleware(CSRFMiddleware)
        self.app.add_middleware(CORSMiddleware, allow_origins=[settings.FRONTEND_BASE_URL], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
        self.app.add_middleware(PrivateResponsesMiddleware)
        def isolated_db():
            with self.sessions() as db: yield db
        self.app.dependency_overrides[get_db] = isolated_db
        from app.routers import auth_router, profile_router, consultation_router, doctor_review_router, review_workflow_router, admin_router, dermatologist_router, product_router, education_router
        routers = [auth_router.router, profile_router.router, consultation_router.router, doctor_review_router.router, review_workflow_router.router, admin_router.router, dermatologist_router.router, product_router.router, education_router.router]
        # Database/account concurrency tests do not need to import the inference
        # stack. Full browser and analysis tests retain the default real routers.
        if include_analysis_routes:
            from app.routers import diagnosis_router
            routers.insert(2, diagnosis_router.router)
        for router in routers:
            self.app.include_router(router)
        from app.services import review_notification_service
        self.previous_notifications = review_notification_service.SessionLocal
        review_notification_service.SessionLocal = self.sessions

        @self.app.get("/test/health")
        def health():
            from app.services.analysis_queue_service import worker_health
            from app.models.analysis_job import AnalysisJob
            with self.sessions() as db:
                queue_health = worker_health(db)
                running = db.query(AnalysisJob).filter_by(status="processing").count()
            return {"isolated": True, "run_id": self.run_id, "worker_available": queue_health["available"], "processing_jobs": running,
                    "backend_pid": os.getpid(), "worker_pid": self.worker.pid if self.worker and self.worker.poll() is None else None,
                    "database": "postgresql" if self.schema else "sqlite", "real_models": self.real_models, "pool_peak": self.pool_peak,
                    "test_root": str(self.root), "schema": self.schema,
                    "web_pool_limit": 15}
        @self.app.post("/test/worker/{action}")
        def control(action: str, x_verification_key: str = Header("")):
            if x_verification_key != "isolated-browser-controls": raise HTTPException(403)
            if action == "start": self.start_worker()
            elif action == "stop": self.stop_worker()
            else: raise HTTPException(404)
            return {"ok": True}

    def start_worker(self):
        if self.worker and self.worker.poll() is None: return
        environment = os.environ.copy()
        environment.update(DERMASOUL_TEST_DATABASE_URL=self.database_url, DERMASOUL_TEST_SCHEMA=self.schema,
            DERMASOUL_TEST_OWNER_PID=str(os.getpid()),
            DERMASOUL_TEST_ROOT=str(self.root), DERMASOUL_TEST_REAL_MODELS=str(int(self.real_models)),
            DERMASOUL_TEST_PROCESSING_SECONDS=str(self.processing_seconds), SMTP_ENABLED="false", REVIEW_EMAIL_WORKER_ENABLED="false")
        script = Path(__file__).with_name("worker_fixture.py")
        self.worker = subprocess.Popen([sys.executable, "-B", str(script)], cwd=Path(__file__).resolve().parents[2] / "backend", env=environment)

    def stop_worker(self):
        if self.worker and self.worker.poll() is None:
            self.worker.terminate()
            try: self.worker.wait(timeout=10)
            except subprocess.TimeoutExpired: self.worker.kill(); self.worker.wait(timeout=5)
        with self.sessions() as db: db.execute(delete(AnalysisWorker)); db.commit()

    def close(self):
        self.stop_worker(); self.engine.dispose()
        from app.services import review_notification_service
        review_notification_service.SessionLocal = self.previous_notifications
        for name, value in self.previous.items(): setattr(settings, name, value)
        if self.admin_engine:
            with self.admin_engine.begin() as connection: connection.execute(text(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'))
            self.admin_engine.dispose()
        self.temp.cleanup()
