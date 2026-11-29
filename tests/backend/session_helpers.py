"""Test-only clients that follow the real CSRF/session protocol; no auth dependency bypass."""
from fastapi.testclient import TestClient
from app.models import User
from app.services.session_service import issue_session


class SessionTestClient(TestClient):
    def request(self, method, url, **kwargs):
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers = dict(kwargs.get("headers") or {})
            if not any(key.lower() == "x-csrf-token" for key in headers):
                response = super().request("GET", "/api/auth/csrf")
                headers["X-CSRF-Token"] = response.json()["csrf_token"]
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


def session_headers(factory, user_id):
    with factory() as db:
        _, secret = issue_session(db, db.get(User, user_id))
    return {"Authorization": "Bearer " + secret}
