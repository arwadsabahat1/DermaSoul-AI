from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator, model_validator
from typing import List
import os
from pathlib import Path
from urllib.parse import urlsplit

# Get the app directory
APP_DIR = Path(__file__).parent
BACKEND_ROOT = APP_DIR.parent


class Settings(BaseSettings):
    # Read backend/.env wherever the server is started from (not only from the backend folder).
    model_config = SettingsConfigDict(env_file=str(BACKEND_ROOT / ".env"), extra="ignore")

    APP_NAME: str = "DermaSoul AI"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"

    DATABASE_URL: str
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=20)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=20)
    DB_POOL_TIMEOUT_SECONDS: int = Field(default=30, ge=1, le=60)
    DB_STATEMENT_TIMEOUT_MS: int = Field(default=0, ge=0, le=300000)
    DB_LOCK_TIMEOUT_MS: int = Field(default=0, ge=0, le=60000)
    DB_IDLE_TRANSACTION_TIMEOUT_MS: int = Field(default=0, ge=0, le=3600000)

    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=5, le=1440)
    SESSION_IDLE_MINUTES: int = Field(default=30, ge=5, le=1440)
    SESSION_MAX_ACTIVE: int = Field(default=10, ge=1, le=50)

    # Frontend dev — Vite uses 5173 or the next free port (e.g. 5174) if 5173 is busy.
    BACKEND_CORS_ORIGINS: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174"
    )
    UPLOAD_DIR: str = "app/uploads"
    MAX_IMAGE_SIZE_MB: int = 10
    MAX_IMAGE_PIXELS: int = Field(default=20_000_000, ge=16_384)
    AUTH_IP_REQUESTS_PER_WINDOW: int = Field(default=60, ge=1)
    AUTH_ACCOUNT_REQUESTS_PER_WINDOW: int = Field(default=10, ge=1)
    AUTH_WINDOW_SECONDS: int = Field(default=900, ge=1)
    REGISTER_IP_REQUESTS_PER_HOUR: int = Field(default=10, ge=1)
    ANALYSIS_IP_REQUESTS_PER_HOUR: int = Field(default=30, ge=1)
    ANALYSIS_USER_REQUESTS_PER_WINDOW: int = Field(default=6, ge=1)
    ANALYSIS_WINDOW_SECONDS: int = Field(default=600, ge=1)
    ANALYSIS_MAX_CONCURRENT: int = Field(default=1, ge=1, le=8)
    ANALYSIS_CPU_THREADS: int = Field(default=2, ge=1, le=16)
    ANALYSIS_MAX_PENDING: int = Field(default=20, ge=1, le=200)
    ANALYSIS_MAX_PENDING_PER_USER: int = Field(default=2, ge=1, le=10)
    ANALYSIS_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=5)
    ANALYSIS_LEASE_SECONDS: int = Field(default=120, ge=30, le=600)
    ANALYSIS_TIMEOUT_SECONDS: int = Field(default=900, ge=30, le=3600)
    ANALYSIS_QUEUE_TTL_HOURS: int = Field(default=24, ge=1, le=72)
    MAX_REPORT_SIZE_MB: int = 15
    # Match uvicorn `--port`; keep in sync with frontend VITE_DEV_PROXY_TARGET (default proxy uses 8010).
    PUBLIC_BASE_URL: str = "http://127.0.0.1:8010"
    FRONTEND_BASE_URL: str = "http://localhost:5173"
    GOOGLE_CLIENT_ID: str = ""
    PASSWORD_RESET_EXPIRE_MINUTES: int = Field(default=30, ge=5, le=60)
    PASSWORD_RESET_REQUESTS_PER_HOUR: int = Field(default=3, ge=1)
    EMAIL_VERIFICATION_EXPIRE_HOURS: int = Field(default=24, ge=1, le=48)
    EMAIL_VERIFICATION_REQUESTS_PER_HOUR: int = Field(default=3, ge=1, le=10)

    SMTP_ENABLED: bool = False
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_FROM_EMAIL: str = "noreply@dermasoul.ai"
    REVIEW_EMAIL_WORKER_ENABLED: bool = True
    REVIEW_EMAIL_POLL_SECONDS: int = Field(default=30, ge=5, le=300)
    REVIEW_EMAIL_MAX_ATTEMPTS: int = Field(default=6, ge=1, le=10)

    DIAGNOSIS_MODEL_PATH: str = str(APP_DIR / "ml" / "ml_models" / "diagnosis_model_optimized.pth")
    SKIN_TYPE_MODEL_PATH: str = str(APP_DIR / "ml" / "ml_models" / "skin_type_model.pth")

    # AI stack runtime settings
    # Use a token-classification checkpoint by default to avoid random classifier head warnings.
    NLP_ENTITY_MODEL: str = str(APP_DIR / "ml" / "hf_models" / "biomedical-ner-all")
    NLP_ENTITY_MAX_LENGTH: int = 256
    # Persistent Hugging Face cache (models download here once; point to a mounted volume in prod).
    HF_CACHE_DIR: str = str(BACKEND_ROOT / ".hf-cache")
    # Local-first setup: keep model loading offline by default.
    NLP_HF_HUB_OFFLINE: bool = True
    # Load NER on startup so the first /diagnosis/analyze request is not a cold start.
    NLP_ENTITY_WARMUP_ON_START: bool = False
    RAG_EMBEDDING_MODEL: str = str(APP_DIR / "ml" / "hf_models" / "bge-base-en-v1.5")
    RAG_RERANKER_MODEL: str = str(APP_DIR / "ml" / "hf_models" / "bge-reranker-base")
    REDIS_URL: str = "redis://localhost:6379/0"

    @property
    def session_cookie_secure(self) -> bool:
        return self.ENVIRONMENT.lower() not in {"development", "local", "test", "testing"}

    @property
    def session_cookie_name(self) -> str:
        return "__Host-dermasoul_session" if self.session_cookie_secure else "dermasoul_session"

    @property
    def csrf_cookie_name(self) -> str:
        return "__Host-dermasoul_csrf" if self.session_cookie_secure else "dermasoul_csrf"

    @model_validator(mode="after")
    def validate_session_environment(self):
        if self.session_cookie_secure:
            if not self.FRONTEND_BASE_URL.startswith("https://"):
                raise ValueError("Production sessions require an HTTPS frontend origin.")
            if len(self.JWT_SECRET_KEY.encode()) < 32:
                raise ValueError("Production authentication requires a secret of at least 32 bytes.")
            if (self.JWT_SECRET_KEY.upper().startswith("REPLACE_")
                    or self.JWT_SECRET_KEY == "use-a-long-random-string-in-production"):
                raise ValueError("Replace example authentication secrets before production startup.")
            if not self.DATABASE_URL.startswith(("postgresql://", "postgresql+psycopg2://")):
                raise ValueError("Production requires PostgreSQL.")
            if self.DB_STATEMENT_TIMEOUT_MS == 0 or self.DB_LOCK_TIMEOUT_MS == 0:
                raise ValueError("Production requires database statement and lock deadlines.")
            for origin in self.cors_origins:
                parts = urlsplit(origin)
                if (parts.scheme != "https" or not parts.hostname or "*" in parts.hostname or parts.username or parts.password
                        or parts.query or parts.fragment or parts.path not in {"", "/"}):
                    raise ValueError("Production CORS origins must be explicit HTTPS origins.")
            if self.FRONTEND_BASE_URL not in self.cors_origins:
                raise ValueError("Production CORS must include FRONTEND_BASE_URL.")
            if self.SMTP_ENABLED and not self.SMTP_USE_TLS:
                raise ValueError("Production SMTP requires TLS.")
        return self

    @field_validator("FRONTEND_BASE_URL")
    @classmethod
    def validate_frontend_origin(cls, value: str) -> str:
        parts = urlsplit(value)
        if (parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.username or parts.password or parts.query or parts.fragment
                or parts.path not in {"", "/"}):
            raise ValueError("FRONTEND_BASE_URL must be an HTTP(S) origin without a path, credentials, query or fragment.")
        if parts.scheme != "https" and parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("FRONTEND_BASE_URL requires HTTPS outside localhost.")
        return value.rstrip("/")

    @property
    def cors_origins(self) -> List[str]:
        return [origin.strip() for origin in self.BACKEND_CORS_ORIGINS.split(",")]


def _configure_huggingface_env() -> None:
    """Apply cache + hub timeouts before any transformers/huggingface_hub use."""
    cache = Path(settings.HF_CACHE_DIR).expanduser().resolve()
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(cache))
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "60")
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "180")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    if settings.NLP_HF_HUB_OFFLINE:
        os.environ["HF_HUB_OFFLINE"] = "1"


def _resolve_backend_paths() -> None:
    """Make relative paths from .env (e.g. app/uploads) independent of the current working directory."""
    for name in ("UPLOAD_DIR", "DIAGNOSIS_MODEL_PATH", "SKIN_TYPE_MODEL_PATH", "HF_CACHE_DIR"):
        value = getattr(settings, name)
        if value and not Path(value).is_absolute():
            setattr(settings, name, str((BACKEND_ROOT / value).resolve()))
    # Local model folders are resolved too; a Hugging Face repo id (e.g. "d4data/biomedical-ner-all") is kept.
    for name in ("NLP_ENTITY_MODEL", "RAG_EMBEDDING_MODEL", "RAG_RERANKER_MODEL"):
        value = getattr(settings, name)
        if value and not Path(value).is_absolute() and (BACKEND_ROOT / value).exists():
            setattr(settings, name, str((BACKEND_ROOT / value).resolve()))


settings = Settings()
_resolve_backend_paths()
_configure_huggingface_env()
