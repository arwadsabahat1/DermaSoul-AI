"""Private API responses must not be retained by browsers or shared caches."""
from starlette.datastructures import MutableHeaders


class PrivateResponsesMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not (scope["path"].startswith("/api/") or scope["path"] in {"/health", "/ready"}):
            return await self.app(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "private, no-store"
                headers["X-Content-Type-Options"] = "nosniff"
                headers.add_vary_header("Cookie, Authorization")
            await send(message)

        await self.app(scope, receive, private_send)
