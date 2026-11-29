import logging
import asyncio
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from dataclasses import asdict

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import Base, engine
from app.models import User, Profile, Consultation, Product, EducationArticle, Dermatologist
from app.routers.auth_router import router as auth_router
from app.routers.profile_router import router as profile_router
from app.routers.diagnosis_router import router as diagnosis_router
from app.routers.consultation_router import router as consultation_router
from app.routers.product_router import router as product_router
from app.routers.education_router import router as education_router
from app.routers.admin_router import router as admin_router
from app.routers.dermatologist_router import router as dermatologist_router
from app.routers.doctor_review_router import router as doctor_review_router
from app.routers.review_workflow_router import router as review_workflow_router
from app.services.review_notification_service import notification_worker
from app.services.image_storage_service import ensure_upload_directory
from app.middleware.request_limits import RequestLimitsMiddleware
from app.middleware.csrf import CSRFMiddleware
from app.middleware.private_responses import PrivateResponsesMiddleware
from app.services.privacy_logging import PrivacyFormatter
from app.services.model_registry import get_model_registry_snapshot
from app.services.readiness_service import probe_queue_readiness
from app.services.schema_readiness_service import require_runtime_schema


LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "dermasoul.log"
logger = logging.getLogger("dermasoul")


def configure_error_logging() -> None:
    """Write unexpected server errors (with tracebacks) to backend/logs/dermasoul.log."""
    # Starlette re-raises handled server errors for Uvicorn to log as well.
    # Protect those console handlers, including handlers inherited from parent loggers.
    for name in ("", "uvicorn", "uvicorn.error"):
        for console in logging.getLogger(name).handlers:
            console.setFormatter(PrivacyFormatter("%(levelname)s %(name)s: %(message)s"))
    logger.propagate = False
    if logger.handlers:
        return
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(PrivacyFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


configure_error_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.require_service_role("api")
    require_runtime_schema(engine, Base.metadata)
    ensure_upload_directory()
    if settings.NLP_ENTITY_WARMUP_ON_START and settings.NLP_ENTITY_MODEL:
        from app.services.nlp_entities_service import warmup_entity_ner_pipeline

        warmup_entity_ner_pipeline()
    stop = asyncio.Event()
    worker = asyncio.create_task(notification_worker(stop)) if settings.REVIEW_EMAIL_WORKER_ENABLED else None
    try:
        yield
    finally:
        stop.set()
        if worker:
            await worker


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "REST API for skin-image analysis, saved consultations with PDF export, "
        "education articles, curated products, dermatologist referrals, and admin dashboards."
    ),
    lifespan=lifespan,
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # Validation and HTTP errors keep FastAPI's own handlers; only unexpected failures reach here.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected server error occurred. Please try again."},
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


app.add_middleware(RequestLimitsMiddleware)
app.add_middleware(CSRFMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(PrivateResponsesMiddleware)


app.include_router(auth_router)
app.include_router(profile_router)
app.include_router(diagnosis_router)
app.include_router(consultation_router)
app.include_router(product_router)
app.include_router(education_router)
app.include_router(admin_router)
app.include_router(dermatologist_router)
app.include_router(doctor_review_router)
app.include_router(review_workflow_router)


@app.get("/")
def root():
    return {
        "message": "DermaSoul AI backend is running",
        "version": settings.APP_VERSION
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "check": "liveness",
        "scope": "process",
        "models": [asdict(model) for model in get_model_registry_snapshot()],
    }


@app.get("/ready")
def readiness_check():
    payload, status_code = probe_queue_readiness()
    return JSONResponse(payload, status_code=status_code)
