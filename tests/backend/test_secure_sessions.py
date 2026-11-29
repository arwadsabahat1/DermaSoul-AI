"""Real cookie/CSRF protocol against isolated storage, with no dependency/auth bypass."""
import unittest
from datetime import timedelta
from unittest import mock
from fastapi.testclient import TestClient
from app.config import settings
from app.middleware.csrf import CSRFMiddleware
from app.models import User
from app.models.auth_session import AuthSession
from app.services.session_service import digest, now
from app.utils.security import create_access_token
import test_account_access as previous


class SecureSessionTests(unittest.TestCase):
    setUpClass = classmethod(previous.AccountAccessTests.setUpClass.__func__)
    account = previous.AccountAccessTests.account

    def setUp(self):
        previous.AccountAccessTests.setUp(self)
        self.app.add_middleware(CSRFMiddleware)
        self.client = self.new_client()
        self.user_id = self.account()

    def new_client(self, **kwargs):
        client = TestClient(self.app, **kwargs)
        self.addCleanup(client.close)
        return client

    def post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        csrf = client.get("/api/auth/csrf").json()["csrf_token"]
        return client.post("/api/auth" + path, json=data, headers={"X-CSRF-Token": csrf}, **kwargs)

    def login(self, client=None, **kwargs):
        return self.post("/login", {"email": "owner@gmail.com", "password": "OldPassword123!"}, client, **kwargs)

    def test_sign_in_needs_bound_csrf_and_returns_only_httponly_cookie(self):
        data = {"email": "owner@gmail.com", "password": "OldPassword123!"}
        self.assertEqual(self.client.post("/api/auth/login", json=data).status_code, 403)
        csrf = self.client.get("/api/auth/csrf").json()["csrf_token"]
        forged = self.new_client()
        self.assertEqual(forged.post("/api/auth/login", json=data, headers={"X-CSRF-Token": csrf}).status_code, 403)
        self.assertEqual(self.client.post("/api/auth/login", json=data, headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"}).status_code, 403)
        result = self.login()
        self.assertEqual(result.status_code, 200, result.text)
        secret = result.cookies[settings.session_cookie_name]
        self.assertNotIn(secret, result.text)
        self.assertNotIn("access_token", result.json())
        cookie = next(value for value in result.headers.get_list("set-cookie") if value.startswith(settings.session_cookie_name + "="))
        self.assertIn("HttpOnly", cookie); self.assertIn("SameSite=lax", cookie); self.assertIn("Path=/", cookie)
        with self.sessions() as db:
            row = db.query(AuthSession).one()
            self.assertEqual(row.secret_hash, digest(secret)); self.assertNotEqual(row.secret_hash, secret)
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200); self.assertIn("no-store", me.headers["cache-control"])

    def test_cookie_mutations_reject_missing_invalid_and_cross_origin_csrf(self):
        self.login()
        self.assertEqual(self.client.post("/api/auth/sessions/revoke-others").status_code, 403)
        self.assertEqual(self.client.post("/api/auth/sessions/revoke-others", headers={"X-CSRF-Token": "wrong"}).status_code, 403)
        self.assertEqual(self.client.post("/api/auth/sessions/revoke-others", headers={"X-CSRF-Token": "x" * 4096}).status_code, 403)
        token = self.client.get("/api/auth/csrf").json()["csrf_token"]
        self.assertEqual(self.client.post("/api/auth/sessions/revoke-others", headers={"X-CSRF-Token": token, "Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.post("/sessions/revoke-others").status_code, 200)

    def test_logout_revokes_replayed_cookie_without_ending_another_device(self):
        first = self.login()
        other = self.new_client(); self.login(other)
        secret = first.cookies[settings.session_cookie_name]
        self.assertEqual(self.post("/logout").status_code, 200)
        replay = self.new_client(); replay.cookies.set(settings.session_cookie_name, secret)
        self.assertEqual(replay.get("/api/auth/me").status_code, 401)
        self.assertEqual(other.get("/api/auth/me").status_code, 200)
        self.assertIsNone(self.client.cookies.get(settings.session_cookie_name))

    def test_sessions_are_owned_and_individually_revocable(self):
        self.login()
        other = self.new_client(); self.login(other)
        rows = self.client.get("/api/auth/sessions").json()
        self.assertEqual(len(rows), 2); self.assertEqual(sum(row["current"] for row in rows), 1)
        target = next(row["id"] for row in rows if not row["current"])
        token = self.client.get("/api/auth/csrf").json()["csrf_token"]
        self.assertEqual(self.client.delete("/api/auth/sessions/" + target, headers={"X-CSRF-Token": token}).status_code, 200)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        for private in ("secret_hash", "token_version", "owner@gmail.com", "user_agent"):
            self.assertNotIn(private, str(rows))
        self.account("second@gmail.com")
        stranger = self.new_client()
        self.post("/login", {"email": "second@gmail.com", "password": "OldPassword123!"}, stranger)
        token = stranger.get("/api/auth/csrf").json()["csrf_token"]
        self.assertEqual(stranger.delete("/api/auth/sessions/" + rows[0]["id"], headers={"X-CSRF-Token": token}).status_code, 404)

    def test_revoke_all_other_devices_preserves_current_session(self):
        self.login(); others = [self.new_client(), self.new_client()]
        for client in others: self.login(client)
        self.assertEqual(self.post("/sessions/revoke-others").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertTrue(all(client.get("/api/auth/me").status_code == 401 for client in others))

    def test_rotation_rejects_old_cookie_and_old_csrf(self):
        old = self.login().cookies[settings.session_cookie_name]
        old_csrf = self.client.get("/api/auth/csrf").json()["csrf_token"]
        fresh = self.login().cookies[settings.session_cookie_name]
        self.assertNotEqual(old, fresh)
        replay = self.new_client(); replay.cookies.set(settings.session_cookie_name, old)
        self.assertEqual(replay.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/logout", headers={"X-CSRF-Token": old_csrf}).status_code, 403)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

    def test_expiry_idle_timeout_and_disabled_accounts(self):
        for field in ("expires_at", "last_seen_at"):
            self.login()
            with self.sessions() as db:
                row = db.query(AuthSession).filter_by(secret_hash=digest(self.client.cookies[settings.session_cookie_name])).one()
                setattr(row, field, now() - timedelta(days=1)); db.commit()
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.login()
        with self.sessions() as db:
            db.get(User, self.user_id).is_active = False; db.commit()
        self.assertEqual(self.client.get("/api/auth/me").status_code, 403)

    def test_stateless_bearer_is_rejected_even_with_an_authenticated_cookie(self):
        self.login()
        for value in (create_access_token(self.user_id), "garbage"):
            self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": "Bearer " + value}).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

    def test_password_change_revokes_every_device(self):
        self.login(); other = self.new_client(); self.login(other)
        changed = self.post("/change-password", {"current_password": "OldPassword123!", "new_password": "ChangedPassword123!"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)

    def test_per_user_session_cap_evicts_oldest_device(self):
        clients = [self.new_client() for _ in range(3)]
        with mock.patch.object(settings, "SESSION_MAX_ACTIVE", 2):
            for client in clients: self.login(client)
        self.assertEqual(clients[0].get("/api/auth/me").status_code, 401)
        self.assertTrue(all(client.get("/api/auth/me").status_code == 200 for client in clients[1:]))

    def test_production_cookie_flags_and_local_configuration(self):
        with mock.patch.object(settings, "ENVIRONMENT", "production"), mock.patch.object(settings, "FRONTEND_BASE_URL", "https://app.example"):
            secure = self.new_client(base_url="https://testserver")
            result = self.login(secure)
            self.assertEqual(result.status_code, 200, result.text)
            cookie = next(value for value in result.headers.get_list("set-cookie") if value.startswith("__Host-dermasoul_session="))
            self.assertIn("Secure", cookie); self.assertIn("HttpOnly", cookie); self.assertNotIn("Domain=", cookie)
            self.assertEqual(secure.get("/api/auth/me").status_code, 200)


if __name__ == "__main__": unittest.main()
