from __future__ import annotations

import math
from functools import lru_cache

from app.config import settings
from app.services.model_registry import record_model_state, track_model_load


class EmbeddingUnavailableError(RuntimeError):
    pass


@lru_cache(maxsize=1)
@track_model_load("embedding_model")
def _get_sentence_transformer():
    model_name = settings.RAG_EMBEDDING_MODEL
    if not model_name:
        return None
    from sentence_transformers import SentenceTransformer  # type: ignore

    # Failed loads raise, so lru_cache cannot permanently cache a failed None result.
    return SentenceTransformer(model_name, trust_remote_code=False)


def embed_text(text: str, *, require_semantic: bool = False) -> list[float]:
    """Return only semantic embeddings; callers explicitly handle unavailability.

    require_semantic remains accepted for compatibility with existing ingestion callers.
    """
    model = None
    try:
        model = _get_sentence_transformer()
        if model is None:
            raise EmbeddingUnavailableError("Semantic retrieval is disabled.")
        vector = [float(v) for v in model.encode(text, normalize_embeddings=True)]
        if not vector or not all(math.isfinite(value) for value in vector) or not any(vector):
            raise ValueError("Invalid semantic embedding.")
        record_model_state("embedding_model", "ready", loaded=True)
        return vector
    except Exception as exc:
        record_model_state("embedding_model", "unavailable" if settings.RAG_EMBEDDING_MODEL else "disabled", loaded=model is not None)
        raise EmbeddingUnavailableError("Semantic retrieval is unavailable; curated knowledge remains available.") from exc
