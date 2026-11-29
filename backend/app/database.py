from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.config import settings


def engine_options(configuration):
    if configuration.DATABASE_URL.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {"connect_args": {"connect_timeout": 15, "options": (
        f"-c statement_timeout={configuration.DB_STATEMENT_TIMEOUT_MS} "
        f"-c lock_timeout={configuration.DB_LOCK_TIMEOUT_MS} "
        f"-c idle_in_transaction_session_timeout={configuration.DB_IDLE_TRANSACTION_TIMEOUT_MS}")},
        "pool_size": configuration.DB_POOL_SIZE, "max_overflow": configuration.DB_MAX_OVERFLOW,
        "pool_timeout": configuration.DB_POOL_TIMEOUT_SECONDS}

engine = create_engine(
    settings.DATABASE_URL,
    **engine_options(settings),
    pool_pre_ping=True,
    hide_parameters=True,
)


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
