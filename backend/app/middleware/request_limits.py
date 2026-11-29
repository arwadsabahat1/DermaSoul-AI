from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.formparsers import MultiPartException

from app.config import settings
from app.services.request_limit_service import default_rate_limiter


class RequestLimitsMiddleware:
    """Cap request bodies while streaming, before multipart parsing or image decoding."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or not scope["path"].startswith("/api/")
                or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}):
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/")
        auth = path.startswith("/api/auth/") or path in {
            "/api/auth/login", "/api/auth/register", "/api/auth/change-password", "/api/auth/delete-account",
            "/api/auth/google/challenge", "/api/auth/google", "/api/auth/forgot-password", "/api/auth/reset-password",
        }
        analysis = path == "/api/diagnosis/analyze"
        review = path.startswith("/api/doctor-reviews/")
        followup_photo = review and path.endswith("/progress")
        # Retain upload allowances and enough space for a maximum-length Unicode article.
        # Every other mutation is bounded too, including routes without a request model.
        max_bytes = (settings.MAX_IMAGE_SIZE_MB * 1024 * 1024 + 128 * 1024 if analysis or followup_photo
                     else 16 * 1024 if auth else 64 * 1024 if review
                     else 512 * 1024 if path.startswith("/api/education") else 256 * 1024)
        headers = dict(scope.get("headers", []))
        try:
            if sum(name.lower() == b"content-length" for name, _ in scope.get("headers", [])) > 1:
                raise ValueError()
            length = int(headers[b"content-length"]) if b"content-length" in headers else None
            if length is not None and length < 0:
                raise ValueError()
        except ValueError:
            return await JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)(scope, receive, send)
        if length is not None and length > max_bytes:
            return await JSONResponse({"detail": "Request body is too large."}, status_code=413)(scope, receive, send)

        if scope["method"] == "POST" and (auth or analysis or review):
            limiter = getattr(scope["app"].state, "rate_limiter", default_rate_limiter)
            peer = scope.get("client")
            client_ip = str(peer[0]) if peer else "unknown"
            if path == "/api/auth/register":
                budget = ("register-ip", client_ip, settings.REGISTER_IP_REQUESTS_PER_HOUR, 3600)
            elif analysis:
                budget = ("analysis-ip", client_ip, settings.ANALYSIS_IP_REQUESTS_PER_HOUR, 3600)
            elif review:
                budget = ("doctor-review-ip", client_ip, 120, 900)
            else:
                budget = ("auth-ip", client_ip, settings.AUTH_IP_REQUESTS_PER_WINDOW, settings.AUTH_WINDOW_SECONDS)
            try:
                await run_in_threadpool(limiter.check, *budget)
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)(scope, receive, send)

        consumed = 0
        too_large = False
        async def limited_receive():
            nonlocal consumed, too_large
            message = await receive()
            if message["type"] == "http.request":
                consumed += len(message.get("body", b""))
                if consumed > max_bytes:
                    too_large = True
                    if headers.get(b"content-type", b"").lower().startswith(b"multipart/form-data"):
                        # The parser closes already-spooled files on MultiPartException.
                        raise MultiPartException("Request body is too large.")
                    raise HTTPException(413, "Request body is too large.")
            return message

        async def limited_send(message):
            if too_large and message["type"] == "http.response.start":
                message = {**message, "status": 413}
            await send(message)

        await self.app(scope, limited_receive, limited_send)
