"""Run with: python -m app.workers.analysis_worker (one process initially)."""
import logging
import os
import signal
import threading
import time
import uuid
from dataclasses import asdict
from sqlalchemy import delete

from app.config import settings
from app.database import SessionLocal
from app.models.analysis_job import AnalysisWorker
from app.services import analysis_queue_service as queue
from app.services.model_registry import get_model_registry_snapshot
from app.services.privacy_logging import PrivacyFormatter

logger = logging.getLogger("dermasoul.analysis_worker")


def warm_models():
    import torch
    torch.set_num_threads(settings.ANALYSIS_CPU_THREADS)
    from app.ml.disease_model import disease_model
    from app.ml.skin_type_model import skin_type_model
    from app.services.image_suitability_service import load_skin_input_model
    load_skin_input_model()
    disease_model.load_model(); skin_type_model.load_model()
    if not all(model.ready for model in get_model_registry_snapshot() if model.name in {"disease_model", "skin_type_model", "skin_input_model"}):
        raise RuntimeError("Required analysis models are unavailable")


def run(factory=SessionLocal, processor=None, prepare=warm_models, stop=None):
    settings.require_service_role("worker")
    stop = stop or threading.Event()
    worker_id = str(uuid.uuid4())
    state = {"job": None, "started": 0.0, "last_renewal": time.monotonic(), "ready": False}
    state_lock = threading.Lock()
    keeper_stop = threading.Event()
    queue.heartbeat(factory, worker_id, False, [])

    def keep_alive():
        while not keeper_stop.wait(5):
            with state_lock:
                job = state["job"]; started = state["started"]; ready = state["ready"]
                last_renewal = state["last_renewal"]
            if job and time.monotonic() - started > settings.ANALYSIS_TIMEOUT_SECONDS:
                logger.error("Analysis worker exceeded its time limit; its lease will recover after restart.")
                os._exit(1)  # Only this dedicated process exits, never the HTTP server.
            try:
                if job and not queue.renew(factory, *job):
                    from app.models.analysis_job import AnalysisJob
                    with factory() as db:
                        row = db.get(AnalysisJob, job[0])
                        # Completion/failure may race this heartbeat by a few milliseconds.
                        lost = row is None or row.status == "processing"
                    if lost:
                        logger.error("Analysis worker lost its job lease; stopping this worker.")
                        os._exit(1)
                queue.heartbeat(factory, worker_id, ready, [asdict(model) for model in get_model_registry_snapshot()])
                with state_lock:
                    state["last_renewal"] = time.monotonic()
            except Exception:
                if job and time.monotonic() - last_renewal > settings.ANALYSIS_LEASE_SECONDS / 2:
                    logger.error("Analysis worker cannot safely renew its lease; stopping this worker.")
                    os._exit(1)

    keeper = threading.Thread(target=keep_alive, daemon=True); keeper.start()
    try:
        prepare()
        state["ready"] = True
        queue.heartbeat(factory, worker_id, True, [asdict(model) for model in get_model_registry_snapshot()])
        logger.info("Analysis worker is ready.")
        maintenance_at = 0.0
        while not stop.is_set():
            try:
                if time.monotonic() >= maintenance_at:
                    queue.cleanup(factory); maintenance_at = time.monotonic() + 60
                identity = queue.claim(factory)
                if not identity:
                    stop.wait(1); continue
                with state_lock:
                    state.update(job=identity, started=time.monotonic(), last_renewal=time.monotonic())
                try:
                    queue.execute(factory, *identity, processor=processor)
                except Exception as error:
                    logger.warning("An analysis attempt did not complete (%s).", type(error).__name__)
                    queue.fail(factory, *identity, error)
                finally:
                    with state_lock:
                        state["job"] = None
            except Exception as error:
                logger.warning("Analysis worker could not check the queue (%s); retrying.", type(error).__name__)
                stop.wait(5)
    finally:
        stop.set(); keeper_stop.set(); keeper.join(timeout=6)
        with factory() as db:
            db.execute(delete(AnalysisWorker).where(AnalysisWorker.id == worker_id)); db.commit()


if __name__ == "__main__":
    handler = logging.StreamHandler()
    handler.setFormatter(PrivacyFormatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler); logger.setLevel(logging.INFO); logger.propagate = False
    stopping = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stopping.set())
    run(stop=stopping)
