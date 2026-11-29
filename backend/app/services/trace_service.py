from __future__ import annotations

import logging
import math
import re
import uuid
from typing import Any

logger = logging.getLogger("ai-trace")


def new_trace_id() -> str:
    return str(uuid.uuid4())


def log_trace_event(trace_id: str, event: str, payload: dict[str, Any] | None = None) -> None:
    if not re.fullmatch(r"[a-f0-9-]{36}", trace_id) or event != "rag_assessment_completed":
        return
    confidence = (payload or {}).get("retrieval_confidence")
    metrics = {"retrieval_confidence": confidence} if type(confidence) in (int, float) and math.isfinite(confidence) else {}
    logger.info("trace_id=%s event=%s metrics=%s", trace_id, event, metrics)
