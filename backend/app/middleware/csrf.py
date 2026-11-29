from fastapi import HTTPException, Request
from starlette.responses import JSONResponse
from app.services.session_service import require_csrf


class CSRFMiddleware:
    """Reject forged browser mutations before multipart bodies are parsed."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            request = Request(scope)
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                # Explicit bearer credentials are authenticated as server sessions by the route;
                # supplying an invalid header never falls back to cookie authentication.
                if not request.headers.get("authorization") or scope["path"].startswith("/api/auth/"):
                    try:
                        require_csrf(request)
                    except HTTPException as exc:
                        return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
        return await self.app(scope, receive, send)
