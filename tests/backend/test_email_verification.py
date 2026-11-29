"""Verification regression tests use disposable storage and mocked mail delivery."""
import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from app.middleware.csrf import CSRFMiddleware
from app.models import AuthChallenge, User
from app.models.auth_session import AuthSession
from app.services import email_verification_service as verification
from app.services.session_service import issue_session
from app.utils.security import verify_password
import test_account_access as previous


class EmailVerificationTests(unittest.TestCase):
    setUpClass = classmethod(previous.AccountAccessTests.setUpClass.__func__)
    account = previous.AccountAccessTests.account
    google_challenge = previous.AccountAccessTests.google_challenge
    credential = previous.AccountAccessTests.credential
    google_login = previous.AccountAccessTests.google_login

    def setUp(self):
        previous.AccountAccessTests.setUp(self)
        patch = mock.patch.object(verification, "send_email_verification", return_value=True)
        self.mail = patch.start()
        self.addCleanup(patch.stop)

    def register(self, email="new@example.org"):
        return self.client.post("/api/auth/register", json={"email": email, "password": "NewPassword123!"})

    def token(self):
        return parse_qs(urlsplit(self.mail.call_args.args[1]).fragment)["token"][0]

    def confirm(self, token):
        return self.client.post("/api/auth/verify-email", json={"token": token})

    def request(self, email):
        return self.client.post("/api/auth/request-email-verification", json={"email": email})

    def test_registration_requires_verification_and_does_not_issue_a_session(self):
        result = self.register()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(set(result.json()), {"message"})
        with self.sessions() as db:
            user = db.query(User).filter_by(email="new@example.org").one()
            self.assertFalse(user.email_verified)
            self.assertTrue(user.email_verification_required)
        response = self.client.post("/api/auth/login", json={"email": "new@example.org", "password": "NewPassword123!"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"]["code"], "email_verification_required")
        with self.sessions() as db:
            self.assertEqual(db.query(AuthSession).count(), 0)

    def test_token_is_hashed_fixed_origin_and_is_not_returned(self):
        response = self.register()
        token = self.token()
        self.assertNotIn(token, response.text)
        self.assertTrue(self.mail.call_args.args[1].startswith(previous.settings.FRONTEND_BASE_URL + "/verify-email#token="))
        with self.sessions() as db:
            row = db.query(AuthChallenge).one()
            self.assertEqual(row.purpose, "email_verification")
            self.assertEqual(row.token_hash, hashlib.sha256(token.encode()).hexdigest())
            self.assertNotEqual(row.token_hash, token)

    def test_confirmation_is_single_use_and_allows_password_login(self):
        self.register()
        token = self.token()
        self.assertEqual(self.confirm(token).status_code, 200)
        self.assertEqual(self.confirm(token).status_code, 400)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        login = self.client.post("/api/auth/login", json={"email": "new@example.org", "password": "NewPassword123!"})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertTrue(self.client.get("/api/auth/me").json()["email_verified"])

    def test_legacy_admin_and_patient_keep_access_without_false_verification(self):
        for email, role in [("admin@example.org", "admin"), ("legacy@example.org", "user")]:
            self.account(email, role=role)
            login = self.client.post("/api/auth/login", json={"email": email, "password": "OldPassword123!"})
            self.assertEqual(login.status_code, 200)
            user = self.client.get("/api/auth/me").json()
            self.assertEqual(user["role"], role)
            self.assertFalse(user["email_verification_required"])
            self.assertFalse(user["email_verified"])

    def test_existing_verification_preserves_password_role_and_current_session(self):
        user_id = self.account(role="admin")
        self.client.post("/api/auth/login", json={"email": "owner@gmail.com", "password": "OldPassword123!"})
        self.assertEqual(self.request("owner@gmail.com").status_code, 200)
        self.assertEqual(self.confirm(self.token()).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        with self.sessions() as db:
            user = db.get(User, user_id)
            self.assertTrue(user.email_verified)
            self.assertEqual(user.role, "admin")
            self.assertEqual(user.token_version, 0)
            self.assertTrue(verify_password("OldPassword123!", user.hashed_password))

    def test_request_does_not_disclose_unknown_disabled_or_verified_accounts(self):
        self.account()
        self.account("disabled@example.org", active=False)
        verified_id = self.account("verified@example.org")
        with self.sessions() as db:
            db.get(User, verified_id).email_verified_at = datetime.now(timezone.utc)
            db.commit()
        replies = [self.request(email) for email in ["owner@gmail.com", "unknown@example.org", "disabled@example.org", "verified@example.org"]]
        self.assertTrue(all(r.status_code == 200 for r in replies))
        self.assertTrue(all(r.json() == replies[0].json() for r in replies))
        self.assertEqual(self.mail.call_count, 1)

    def test_resend_cooldown_and_replacement(self):
        self.register()
        original = self.token()
        self.request("new@example.org")
        self.assertEqual(self.mail.call_count, 1)
        with self.sessions() as db:
            db.query(AuthChallenge).one().created_at = datetime.now(timezone.utc) - timedelta(minutes=2)
            db.commit()
        self.request("new@example.org")
        replacement = self.token()
        self.assertNotEqual(original, replacement)
        self.assertEqual(self.confirm(original).status_code, 400)
        self.assertEqual(self.confirm(replacement).status_code, 200)

    def test_resend_has_an_account_rate_limit(self):
        responses = [self.request("unknown@example.org") for _ in range(4)]
        self.assertEqual([r.status_code for r in responses], [200, 200, 200, 429])

    def test_expired_changed_password_disabled_and_unknown_tokens_fail(self):
        for field in ["expires_at", "token_version", "is_active"]:
            email = field + "@example.org"
            self.register(email)
            token = self.token()
            with self.sessions() as db:
                challenge = db.query(AuthChallenge).filter_by(token_hash=hashlib.sha256(token.encode()).hexdigest()).one()
                if field == "expires_at":
                    challenge.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                else:
                    setattr(db.get(User, challenge.user_id), field, 1 if field == "token_version" else False)
                db.commit()
            self.assertEqual(self.confirm(token).status_code, 400)
        self.assertEqual(self.confirm("a" * 43).status_code, 400)

    def test_other_purpose_tokens_cannot_verify_email(self):
        user_id = self.account()
        with self.sessions() as db:
            db.add(AuthChallenge(token_hash=hashlib.sha256(b"x" * 43).hexdigest(), purpose="password_reset", user_id=user_id,
                token_version=0, expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
            db.commit()
        self.assertEqual(self.confirm("x" * 43).status_code, 400)

    def test_smtp_disabled_does_not_create_an_unusable_new_account(self):
        with mock.patch.object(previous.settings, "SMTP_ENABLED", False):
            self.assertEqual(self.register().status_code, 503)
            self.assertEqual(self.request("new@example.org").status_code, 503)
        with self.sessions() as db:
            self.assertEqual(db.query(User).count(), 0)

    def test_manually_issued_pending_session_cannot_bypass_verification(self):
        self.register()
        with self.sessions() as db:
            user_id = db.query(User.id).filter_by(email="new@example.org").scalar()
        with self.sessions() as db:
            _, secret = issue_session(db, db.get(User, user_id))
        response = self.client.get("/api/auth/me", headers={"Authorization": "Bearer " + secret})
        self.assertEqual(response.status_code, 403)

    def test_signed_google_identity_marks_new_account_verified(self):
        nonce, verifier = self.google_challenge()
        result = self.google_login(nonce, verifier)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(self.client.get("/api/auth/me").json()["email_verified"])

    def test_linking_google_still_requires_existing_password_and_preserves_admin_role(self):
        user_id = self.account(role="admin")
        nonce, verifier = self.google_challenge()
        self.assertEqual(self.google_login(nonce, verifier).status_code, 409)
        self.assertEqual(self.google_login(nonce, verifier, existing_password="OldPassword123!").status_code, 200)
        with self.sessions() as db:
            user = db.get(User, user_id)
            self.assertTrue(user.email_verified)
            self.assertEqual(user.role, "admin")

    def test_google_email_change_does_not_verify_a_different_stored_address(self):
        user_id = self.account(email="stored@gmail.com", subject="google-subject-1")
        nonce, verifier = self.google_challenge()
        self.assertEqual(self.google_login(nonce, verifier, email="changed@gmail.com").status_code, 200)
        with self.sessions() as db:
            self.assertFalse(db.get(User, user_id).email_verified)

    def test_verification_endpoints_require_bound_csrf(self):
        self.app.add_middleware(CSRFMiddleware)
        with TestClient(self.app) as raw:
            for path, data in [("/api/auth/request-email-verification", {"email": "owner@gmail.com"}),
                               ("/api/auth/verify-email", {"token": "x" * 43})]:
                self.assertEqual(raw.post(path, json=data).status_code, 403)
