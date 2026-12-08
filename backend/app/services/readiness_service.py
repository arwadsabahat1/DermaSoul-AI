from dataclasses import asdict
from threading import Lock

from sqlalchemy import text

from app.database import engine
from app.services.model_registry import get_model_registry_snapshot

_probe_lock = Lock()


def probe_queue_readiness():
    """The web process stays light; required models are loaded in the analysis worker."""
    from app.database import SessionLocal
    from app.services.analysis_queue_service import worker_health
    try:
        with SessionLocal() as db:
            health = worker_health(db)
        ready = health["available"]
        return {"status": "ready" if ready else "unavailable", "ready": ready,
                "database": "available", "scope": "web_and_analysis_workers", "analysis_queue": health}, 200 if ready else 503
    except Exception:
        return {"status": "unavailable", "ready": False, "database": "unavailable", "scope": "web_and_analysis_workers"}, 503


def probe_readiness() -> tuple[dict, int]:
    """Warm lazy resources on an explicit readiness request; optional NLP/RAG can degrade."""
    from app.ml.disease_model import disease_model
    from app.ml.skin_type_model import skin_type_model
    from app.services.nlp_entities_service import _get_ner_pipeline
    from app.services.rag_embedding_service import _get_sentence_transformer
    from app.services.image_suitability_service import load_skin_input_model

    with _probe_lock:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:
            return {"status": "unavailable", "ready": False, "database": "unavailable", "scope": "process"}, 503
        for loader in (load_skin_input_model, disease_model.load_model, skin_type_model.load_model, _get_ner_pipeline, _get_sentence_transformer):
            try:
                loader()
            except Exception:
                # Each tracked loader records its real failure; no fabricated loaded flag.
                pass
        models = get_model_registry_snapshot()
        ready = all(model.ready for model in models if model.name in {"disease_model", "skin_type_model", "skin_input_model"})
        fully_ready = all(model.ready for model in models)
        return {
            "status": "ready" if fully_ready else "degraded" if ready else "unavailable",
            "ready": ready,
            "database": "available",
            "scope": "process",
            "models": [asdict(model) for model in models],
        }, 200 if ready else 503
