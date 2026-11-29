"""Account access regression tests: isolated storage, signed test identities, no external email."""

import secrets
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest import mock
from types import SimpleNamespace
import requests

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from session_helpers import SessionTestClient as TestClient, session_headers
from app.models.auth_session import AuthSession
from app.services.session_service import digest
import jwt
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.middleware.request_limits import RequestLimitsMiddleware
from app.models import AuthChallenge, Profile, User
from app.routers.auth_router import router
from app.services import account_access_service as access
from app.services.request_limit_service import DatabaseRateLimiter
from app.utils.security import create_access_token, hash_password, verify_password


@compiles(JSONB, "sqlite")
def sqlite_jsonb_for_account_tests(_type, _compiler, **_kwargs):
    return "JSON"


class AccountAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.private_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption())
        cls.public_key = {**jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True),
                          "kid": "review-key", "use": "sig"}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + str(Path(self.temp.name) / "test.sqlite"),
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, autoflush=False)
        self.app = FastAPI()
        self.app.state.rate_limiter = DatabaseRateLimiter(self.sessions)
        self.app.add_middleware(RequestLimitsMiddleware)
        self.app.include_router(router)

        def isolated_db():
            with self.sessions() as db:
                yield db

        self.app.dependency_overrides[get_db] = isolated_db
        self.client = TestClient(self.app)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.client.close)
        for field, value in (("GOOGLE_CLIENT_ID", "123-review.apps.googleusercontent.com"), ("SMTP_ENABLED", True)):
            patch = mock.patch.object(settings, field, value)
            patch.start()
            self.addCleanup(patch.stop)
        email_patch = mock.patch.object(access, "send_password_reset_email", return_value=True)
        self.email = email_patch.start()
        self.addCleanup(email_patch.stop)
        key_patch = mock.patch.object(access, "_get_google_signing_keys", return_value=[self.public_key])
        key_patch.start()
        self.addCleanup(key_patch.stop)

    def account(self, email="owner@gmail.com", *, active=True, role="user", subject=None):
        with self.sessions() as db:
            user = User(email=email, hashed_password=hash_password("OldPassword123!"), is_active=active,
                        role=role, google_subject=subject)
            db.add(user)
            db.flush()
            db.add(Profile(user_id=user.id, full_name="Existing profile"))
            db.commit()
            return user.id

    def request_reset(self, email="owner@gmail.com", **kwargs):
        response = self.client.post("/api/auth/forgot-password", json={"email": email}, **kwargs)
        self.assertEqual(response.status_code, 200, response.text)
        link = self.email.call_args.args[1]
        return parse_qs(urlsplit(link).fragment)["token"][0]

    def complete_reset(self, token, password="NewPassword123!"):
        return self.client.post("/api/auth/reset-password", json={"token": token, "new_password": password})

    def google_challenge(self):
        verifier = secrets.token_urlsafe(32)
        response = self.client.post("/api/auth/google/challenge", json={"binding_hash": access.token_digest(verifier)})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["nonce"], verifier

    def credential(self, challenge_nonce, **overrides):
        claims = {"iss": "https://accounts.google.com", "aud": settings.GOOGLE_CLIENT_ID,
                  "sub": "google-subject-1", "email": "owner@gmail.com", "email_verified": True,
                  "iat": int(time.time()), "exp": int(time.time()) + 300, "nonce": challenge_nonce,
                  "name": "Google profile", **overrides}
        return jwt.encode(claims, self.private_key, algorithm="RS256", headers={"kid": "review-key"})

    def google_login(self, challenge_nonce, verifier, credential=None, existing_password=None, **overrides):
        return self.client.post("/api/auth/google", json={
            "credential": credential or self.credential(challenge_nonce, **overrides), "nonce": challenge_nonce, "verifier": verifier,
            "existing_password": existing_password,
        })

    def test_options_expose_only_public_availability_and_are_not_cached(self):
        result = self.client.get("/api/auth/options")
        self.assertEqual(result.json(), {"google_client_id": settings.GOOGLE_CLIENT_ID, "password_reset_enabled": True})
        self.assertEqual(result.headers["cache-control"], "no-store")

    def test_reset_request_does_not_disclose_unknown_or_disabled_accounts(self):
        self.account()
        self.account("disabled@gmail.com", active=False)
        replies = [self.client.post("/api/auth/forgot-password", json={"email": email})
                   for email in ("owner@gmail.com", "unknown@gmail.com", "disabled@gmail.com")]
        self.assertTrue(all(reply.status_code == 200 for reply in replies))
        self.assertTrue(all(reply.json() == replies[0].json() for reply in replies))
        self.assertEqual(self.email.call_count, 1)

    def test_reset_stores_only_hashed_token_and_keeps_password_until_completion(self):
        user_id = self.account()
        token = self.request_reset(headers={"host": "attacker.example"})
        self.assertTrue(self.email.call_args.args[1].startswith(settings.FRONTEND_BASE_URL + "/reset-password#token="))
        with self.sessions() as db:
            challenge = db.query(AuthChallenge).one()
            self.assertEqual(challenge.token_hash, access.token_digest(token))
            self.assertNotEqual(challenge.token_hash, token)
            self.assertEqual(challenge.user_id, user_id)
            self.assertEqual(challenge.token_version, 0)
            self.assertTrue(verify_password("OldPassword123!", db.get(User, user_id).hashed_password))

    def test_reset_changes_password_and_revokes_current_and_legacy_sessions(self):
        user_id = self.account()
        tokens = [session_headers(self.sessions, user_id)["Authorization"][7:], create_access_token(user_id), jwt.encode({"sub": user_id, "exp": 4_000_000_000},
                                                         settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)]
        response = self.complete_reset(self.request_reset())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("access_token", response.json())
        for token in tokens:
            self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": "Bearer " + token}).status_code, 401)
        for password, status in (("OldPassword123!", 401), ("NewPassword123!", 200)):
            login = self.client.post("/api/auth/login", json={"email": "owner@gmail.com", "password": password})
            self.assertEqual(login.status_code, status, login.text)

    def test_reset_token_is_single_use_and_failure_does_not_change_password(self):
        user_id = self.account()
        token = self.request_reset()
        self.assertEqual(self.complete_reset(token).status_code, 200)
        self.assertEqual(self.complete_reset(token, "AttackerPassword123!").status_code, 400)
        with self.sessions() as db:
            self.assertTrue(verify_password("NewPassword123!", db.get(User, user_id).hashed_password))
            self.assertEqual(db.get(User, user_id).token_version, 1)

    def test_expired_unknown_and_disabled_reset_tokens_are_rejected(self):
        user_id = self.account()
        token = self.request_reset()
        with self.sessions() as db:
            db.query(AuthChallenge).one().expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
        self.assertEqual(self.complete_reset(token).status_code, 400)
        self.assertEqual(self.complete_reset(secrets.token_urlsafe(32)).status_code, 400)
        token = self.request_reset()
        with self.sessions() as db:
            db.get(User, user_id).is_active = False
            db.commit()
        self.assertEqual(self.complete_reset(token).status_code, 400)

    def test_resend_and_normal_password_change_invalidate_previous_reset_links(self):
        user_id = self.account()
        old = self.request_reset()
        current = self.request_reset()
        self.assertEqual(self.complete_reset(old).status_code, 400)
        token = session_headers(self.sessions, user_id)["Authorization"][7:]
        change = self.client.post("/api/auth/change-password", headers={"Authorization": "Bearer " + token},
                                  json={"current_password": "OldPassword123!", "new_password": "ChangedPassword123!"})
        self.assertEqual(change.status_code, 200, change.text)
        self.assertEqual(self.complete_reset(current).status_code, 400)

    def test_reset_account_limits_apply_equally_to_unknown_accounts(self):
        for _ in range(settings.PASSWORD_RESET_REQUESTS_PER_HOUR):
            self.assertEqual(self.client.post("/api/auth/forgot-password", json={"email": "unknown@gmail.com"}).status_code, 200)
        rejected = self.client.post("/api/auth/forgot-password", json={"email": "unknown@gmail.com"})
        self.assertEqual(rejected.status_code, 429)
        self.assertIn("Retry-After", rejected.headers)

    def test_missing_configuration_returns_honest_service_unavailable(self):
        with mock.patch.object(settings, "SMTP_ENABLED", False), mock.patch.object(settings, "GOOGLE_CLIENT_ID", ""):
            for email in ("owner@gmail.com", "unknown@gmail.com"):
                self.assertEqual(self.client.post("/api/auth/forgot-password", json={"email": email}).status_code, 503)
            challenge = self.client.post("/api/auth/google/challenge", json={"binding_hash": "a" * 64})
            self.assertEqual(challenge.status_code, 503)
            self.assertEqual(self.client.get("/api/auth/options").json(), {"google_client_id": None, "password_reset_enabled": False})
            self.email.assert_not_called()

    def test_google_creates_one_normal_user_and_profile_with_verified_identity(self):
        nonce, verifier = self.google_challenge()
        response = self.google_login(nonce, verifier, role="admin")
        self.assertEqual(response.status_code, 200, response.text)
        me = self.client.get("/api/auth/me", headers={"Authorization": "Bearer " + response.cookies[settings.session_cookie_name]})
        self.assertEqual(me.json()["role"], "user")
        with self.sessions() as db:
            user = db.query(User).one()
            self.assertEqual(user.google_subject, "google-subject-1")
            self.assertEqual(db.query(Profile).one().full_name, "Google profile")
        nonce, verifier = self.google_challenge()
        self.assertEqual(self.google_login(nonce, verifier).status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.query(User).count(), 1)
            self.assertEqual(db.query(Profile).count(), 1)

    def test_google_links_existing_account_without_changing_role_password_or_profile(self):
        user_id = self.account(role="admin")
        with self.sessions() as db:
            old_hash = db.get(User, user_id).hashed_password
        nonce, verifier = self.google_challenge()
        required = self.google_login(nonce, verifier)
        self.assertEqual(required.status_code, 409)
        self.assertEqual(required.json()["detail"]["code"], "google_password_required")
        self.assertEqual(self.google_login(nonce, verifier, existing_password="WrongPassword123!").status_code, 401)
        response = self.google_login(nonce, verifier, existing_password="OldPassword123!")
        self.assertEqual(response.status_code, 200, response.text)
        with self.sessions() as db:
            user = db.get(User, user_id)
            self.assertEqual(user.role, "admin")
            self.assertEqual(user.hashed_password, old_hash)
            self.assertEqual(db.query(Profile).one().full_name, "Existing profile")
            self.assertEqual(db.query(User).count(), 1)

    def test_google_subject_is_stable_and_does_not_silently_change_stored_email(self):
        user_id = self.account(subject="google-subject-1")
        nonce, verifier = self.google_challenge()
        self.assertEqual(self.google_login(nonce, verifier, email="renamed@gmail.com").status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.get(User, user_id).email, "owner@gmail.com")

    def test_google_disabled_and_conflicting_accounts_cannot_sign_in(self):
        self.account(active=False)
        nonce, verifier = self.google_challenge()
        self.assertEqual(self.google_login(nonce, verifier).status_code, 403)
        self.account("conflict@gmail.com", subject="different-google-subject")
        nonce, verifier = self.google_challenge()
        self.assertEqual(self.google_login(nonce, verifier, email="conflict@gmail.com").status_code, 401)

    def test_google_nonce_is_browser_bound_expiring_and_single_use(self):
        nonce, verifier = self.google_challenge()
        credential = self.credential(nonce)
        self.assertEqual(self.google_login(nonce, secrets.token_urlsafe(32), credential).status_code, 401)
        self.assertEqual(self.google_login(nonce, verifier, credential).status_code, 200)
        self.assertEqual(self.google_login(nonce, verifier, credential).status_code, 401)
        nonce, verifier = self.google_challenge()
        with self.sessions() as db:
            db.get(AuthChallenge, access.token_digest(nonce)).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
        self.assertEqual(self.google_login(nonce, verifier).status_code, 401)

    def test_google_validates_audience_issuer_expiry_issued_at_nonce_and_email(self):
        nonce, verifier = self.google_challenge()
        for override in ({"aud": "other-client"}, {"iss": "https://attacker.example"}, {"exp": int(time.time()) - 1},
                         {"iat": int(time.time()) + 3600}, {"nonce": "wrong-nonce"}, {"nonce": "\u00e9"},
                         {"email_verified": False}, {"email_verified": "true"}, {"email": "not-an-email"},
                         {"email": "third-party@example.org"}, {"azp": "other-client"}, {"sub": ""}):
            with self.subTest(override=override):
                response = self.google_login(nonce, verifier, **override)
                self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(self.google_login(nonce, verifier, email="member@example.org", hd="example.org").status_code, 200)

    def test_google_rejects_unsigned_forged_or_missing_required_claims(self):
        nonce, verifier = self.google_challenge()
        forged = jwt.encode({"sub": "attacker"}, "attacker-secret", algorithm="HS256", headers={"kid": "review-key"})
        for token in ("not-a-jwt", forged):
            self.assertEqual(self.google_login(nonce, verifier, token).status_code, 401)
        claims = jwt.decode(self.credential(nonce), options={"verify_signature": False})
        for field in ("exp", "iat", "aud", "iss", "sub"):
            missing = {key: value for key, value in claims.items() if key != field}
            signed = jwt.encode(missing, self.private_key, algorithm="RS256", headers={"kid": "review-key"})
            self.assertEqual(self.google_login(nonce, verifier, signed).status_code, 401)
        signature = self.credential(nonce).split(".")
        signature[2] = ("A" if signature[2][0] != "A" else "B") + signature[2][1:]
        self.assertEqual(self.google_login(nonce, verifier, ".".join(signature)).status_code, 401)

    def test_google_issued_at_is_finite_numeric_and_allows_only_small_clock_skew(self):
        nonce, verifier = self.google_challenge()
        for issued_at in (True, "123", float("nan"), float("inf"), time.time() + 60):
            with self.subTest(issued_at=issued_at):
                self.assertEqual(self.google_login(nonce, verifier, iat=issued_at).status_code, 401)
        self.assertEqual(self.google_login(nonce, verifier, iat=int(time.time()) + 20).status_code, 200)

    def test_google_malformed_public_key_fails_closed_without_server_error(self):
        nonce, verifier = self.google_challenge()
        malformed = {name: value for name, value in self.public_key.items() if name != "e"}
        with mock.patch.object(access, "_get_google_signing_keys", return_value=[malformed]):
            self.assertEqual(self.google_login(nonce, verifier).status_code, 401)

    def test_google_rejects_untrusted_browser_origin_before_creating_a_challenge(self):
        response = self.client.post("/api/auth/google/challenge", json={"binding_hash": "a" * 64},
                                    headers={"Origin": "https://attacker.example"})
        self.assertEqual(response.status_code, 403)
        with self.sessions() as db:
            self.assertEqual(db.query(AuthChallenge).count(), 0)

    def test_new_auth_routes_keep_streaming_size_limits(self):
        for path in ("/google", "/google/challenge", "/forgot-password", "/reset-password"):
            response = self.client.post("/api/auth" + path, content=b"x" * (16 * 1024 + 1),
                                        headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 413)

    def test_google_only_user_can_set_password_by_email_and_old_google_session_is_revoked(self):
        nonce, verifier = self.google_challenge()
        google = self.google_login(nonce, verifier)
        self.assertEqual(google.status_code, 200)
        self.assertEqual(self.complete_reset(self.request_reset()).status_code, 200)
        me = self.client.get("/api/auth/me", headers={"Authorization": "Bearer " + google.cookies[settings.session_cookie_name]})
        self.assertEqual(me.status_code, 401)
        nonce, verifier = self.google_challenge()
        fresh = self.google_login(nonce, verifier)
        self.assertEqual(fresh.status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.query(AuthSession).filter_by(secret_hash=digest(fresh.cookies[settings.session_cookie_name])).one().token_version, 1)


class GoogleSigningKeyTests(unittest.TestCase):
    def test_fixed_google_endpoint_caches_keys_and_refreshes_after_cache_expiry(self):
        clock = [100.0]
        response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"keys": [{"kid": "first"}]},
                                   headers={"Cache-Control": "public, max-age=60, must-revalidate"})
        with mock.patch.object(access, "_google_keys", []), mock.patch.object(access, "_google_keys_expires_at", 0), \
                mock.patch.object(access.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(access.requests, "get", return_value=response) as fetch:
            self.assertEqual(access._get_google_signing_keys(), [{"kid": "first"}])
            self.assertEqual(access._get_google_signing_keys(), [{"kid": "first"}])
            fetch.assert_called_once_with("https://www.googleapis.com/oauth2/v3/certs", timeout=10)
            clock[0] += 61
            access._get_google_signing_keys()
            self.assertEqual(fetch.call_count, 2)

    def test_google_key_outage_is_explicit_and_does_not_bypass_verification(self):
        with mock.patch.object(access, "_google_keys", []), mock.patch.object(access, "_google_keys_expires_at", 0), \
                mock.patch.object(access.requests, "get", side_effect=requests.Timeout("Injected outage")):
            with self.assertRaises(Exception) as caught:
                access._get_google_signing_keys()
            self.assertEqual(caught.exception.status_code, 503)

    def test_google_key_response_must_contain_a_nonempty_key_list(self):
        response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"keys": []}, headers={})
        with mock.patch.object(access, "_google_keys", []), mock.patch.object(access, "_google_keys_expires_at", 0), \
                mock.patch.object(access.requests, "get", return_value=response):
            with self.assertRaises(Exception) as caught:
                access._get_google_signing_keys()
            self.assertEqual(caught.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
