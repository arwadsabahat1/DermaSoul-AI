"""Aggregate timing for disposable load fixtures. Never record SQL values or request bodies."""
import re
import threading
import time
from collections import defaultdict
from contextvars import ContextVar

from sqlalchemy import event


_request = ContextVar("load_profile_request", default=None)


class LoadProfile:
    def __init__(self, engine):
        self.lock = threading.Lock()
        self.endpoints = defaultdict(lambda: {"requests": 0, "total_ms": 0, "sql_ms": 0, "sql_calls": 0})
        self.queries = defaultdict(lambda: {"calls": 0, "total_ms": 0, "max_ms": 0})

        @event.listens_for(engine, "before_cursor_execute")
        def before(_connection, _cursor, _statement, _parameters, context, _many):
            context.load_profile_start = time.perf_counter()

        @event.listens_for(engine, "after_cursor_execute")
        def after(_connection, _cursor, statement, _parameters, context, _many):
            current = _request.get()
            if current is None:
                return
            elapsed = (time.perf_counter() - context.load_profile_start) * 1000
            operation = statement.lstrip().split(None, 1)[0].upper()
            if operation not in {"SELECT", "INSERT", "UPDATE", "DELETE"}:
                operation = "OTHER"
            table = next((name for name in ("request_rate_limits", "auth_sessions", "analysis_jobs",
                          "analysis_workers", "consultations", "users")
                          if re.search(r"\b" + name + r"\b", statement)), "other")
            if "pg_advisory_xact_lock" in statement:
                table = "queue_admission_lock"
            with self.lock:
                current["sql_ms"] += elapsed
                current["sql_calls"] += 1
                row = self.queries[current["path"] + " / " + operation + " / " + table]
                row["calls"] += 1
                row["total_ms"] += elapsed
                row["max_ms"] = max(row["max_ms"], elapsed)

    def middleware(self):
        profile = self

        class Timings:
            def __init__(self, app):
                self.app = app

            async def __call__(self, scope, receive, send):
                if scope["type"] != "http" or scope["path"].startswith("/test/"):
                    return await self.app(scope, receive, send)
                path = re.sub(r"/jobs/[A-Za-z0-9-]+", "/jobs/{id}", scope["path"])
                current = {"path": path, "sql_ms": 0, "sql_calls": 0}
                token = _request.set(current)
                start = time.perf_counter()
                try:
                    await self.app(scope, receive, send)
                finally:
                    with profile.lock:
                        row = profile.endpoints[path]
                        row["requests"] += 1
                        row["total_ms"] += (time.perf_counter() - start) * 1000
                        row["sql_ms"] += current["sql_ms"]
                        row["sql_calls"] += current["sql_calls"]
                    _request.reset(token)

        return Timings

    def snapshot(self):
        with self.lock:
            return {"endpoints": {key: dict(value) for key, value in self.endpoints.items()},
                    "queries": {key: dict(value) for key, value in self.queries.items()}}
