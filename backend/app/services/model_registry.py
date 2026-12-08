from __future__ import annotations

from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from threading import Lock

from app.config import settings

_states: dict[str, dict] = {}
_state_lock = Lock()


@dataclass
class ModelInfo:
    name: str
    version: str
    loaded: bool
    status: str = "not_loaded"
    ready: bool = False


def record_model_state(name: str, status: str, *, loaded: bool = False) -> None:
    with _state_lock:
        _states[name] = {"status": status, "loaded": loaded}


def track_model_load(name: str):
    """Record actual load attempts without loading anything during status reads."""
    def decorate(loader):
        @wraps(loader)
        def tracked(*args, **kwargs):
            record_model_state(name, "loading")
            try:
                resource = loader(*args, **kwargs)
            except Exception:
                record_model_state(name, "unavailable")
                raise
            record_model_state(name, "ready" if resource is not None else "disabled", loaded=resource is not None)
            return resource
        return tracked
    return decorate


def get_model_registry_snapshot() -> list[ModelInfo]:
    definitions = [
        ("disease_model", "efficientnet-b3", True),
        ("skin_type_model", "efficientnet-b1", True),
        ("skin_input_model", "tinyclip-skin-input-v1", True),
        ("nlp_entity_model", Path(settings.NLP_ENTITY_MODEL).name or "disabled", bool(settings.NLP_ENTITY_MODEL)),
        ("embedding_model", Path(settings.RAG_EMBEDDING_MODEL).name or "disabled", bool(settings.RAG_EMBEDDING_MODEL)),
    ]
    with _state_lock:
        states = {name: dict(value) for name, value in _states.items()}
    result = []
    for name, version, enabled in definitions:
        state = states.get(name, {"status": "not_loaded", "loaded": False}) if enabled else {"status": "disabled", "loaded": False}
        result.append(ModelInfo(name=name, version=version, loaded=state["loaded"],
                                status=state["status"], ready=state["status"] == "ready"))
    return result
