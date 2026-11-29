"""Child process restricted to an explicitly named disposable verification database."""
import os
import sys
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tests"))
from support.process_owner import watch_owner
watch_owner(int(os.environ["DERMASOUL_TEST_OWNER_PID"]))
from sqlalchemy.orm import sessionmaker
from app.config import settings
from support.isolated_environment import test_engine
from support.analysis_fixture import synthetic_result
from app.workers.analysis_worker import run, warm_models

root = Path(os.environ["DERMASOUL_TEST_ROOT"]).resolve()
if not root.name.startswith("dermasoul-verification-"):
    raise ValueError("Not a disposable test directory")
settings.UPLOAD_DIR = str(root / "uploads"); settings.SMTP_ENABLED = False
engine = test_engine(os.environ["DERMASOUL_TEST_DATABASE_URL"], os.environ.get("DERMASOUL_TEST_SCHEMA", ""))
factory = sessionmaker(bind=engine, autoflush=False)
def processor(db, user, payload, content):
    time.sleep(float(os.environ.get("DERMASOUL_TEST_PROCESSING_SECONDS", "2")))
    return synthetic_result(payload)
real = os.environ.get("DERMASOUL_TEST_REAL_MODELS") == "1"
run(factory, processor=None if real else processor, prepare=warm_models if real else lambda: None)
