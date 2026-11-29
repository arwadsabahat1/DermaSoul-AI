from __future__ import annotations

import logging
import math
from typing import Any

from sqlalchemy.orm import Session

from app.models.rag_document import RAGDocument
from app.services.rag_embedding_service import EmbeddingUnavailableError, embed_text

logger = logging.getLogger(__name__)

LIMITED_KNOWLEDGE_MESSAGE = (
    "This result uses curated knowledge only because additional knowledge matching is unavailable."
)
PARTIAL_KNOWLEDGE_MESSAGE = (
    "Some knowledge matches were unavailable. This result uses the available matches and curated guidance."
)


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    length = len(a)
    dot = sum(a[i] * b[i] for i in range(length))
    na = math.sqrt(sum(a[i] * a[i] for i in range(length))) or 1.0
    nb = math.sqrt(sum(b[i] * b[i] for i in range(length))) or 1.0
    return dot / (na * nb)


def retrieve_semantic_context(
    db: Session,
    query_text: str,
    *,
    top_k: int = 12,
    metadata_filter: dict[str, Any] | None = None,
    source_type: str | None = None,
    status_out: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    def status(mode, state, message=None):
        if status_out is not None:
            status_out.update(mode=mode, status=state, message=message)

    try:
        query_embedding = embed_text(query_text)
    except EmbeddingUnavailableError:
        logger.warning("Semantic retrieval unavailable; using curated knowledge only.")
        status("structured_only", "unavailable", LIMITED_KNOWLEDGE_MESSAGE)
        return []
    query = db.query(RAGDocument)
    if source_type:
        query = query.filter(RAGDocument.source_type == source_type)
    rows = query.all()

    results: list[dict[str, Any]] = []
    skipped_dimension_mismatch = 0
    skipped_invalid = 0
    for row in rows:
        if len(row.embedding_json or []) != len(query_embedding):
            # Index built with a different embedding model; comparing would be meaningless.
            skipped_dimension_mismatch += 1
            continue
        if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in row.embedding_json) or not any(row.embedding_json):
            skipped_invalid += 1
            continue
        metadata = row.metadata_json or {}
        if metadata_filter:
            blocked = False
            for key, value in metadata_filter.items():
                if value is None:
                    continue
                if str(metadata.get(key, "")).lower() != str(value).lower():
                    blocked = True
                    break
            if blocked:
                continue
        score = _cosine(query_embedding, row.embedding_json or [])
        results.append(
            {
                "id": row.id,
                "source_type": row.source_type,
                "source_id": row.source_id,
                "title": row.title,
                "content": row.content,
                "metadata": metadata,
                "retrieval_score": round(float(score), 6),
            }
        )

    if skipped_dimension_mismatch:
        logger.warning(
            "Skipped %d RAG documents with mismatched embedding size; reindex via /api/admin/ai/reindex-rag.",
            skipped_dimension_mismatch,
        )

    results.sort(key=lambda item: item["retrieval_score"], reverse=True)
    if results:
        partial = bool(skipped_dimension_mismatch or skipped_invalid)
        status("semantic", "partial" if partial else "available", PARTIAL_KNOWLEDGE_MESSAGE if partial else None)
    else:
        state = "index_empty" if not rows else "index_incompatible" if skipped_dimension_mismatch or skipped_invalid else "no_matches"
        status("structured_only", state, LIMITED_KNOWLEDGE_MESSAGE)
    return results[:top_k]
