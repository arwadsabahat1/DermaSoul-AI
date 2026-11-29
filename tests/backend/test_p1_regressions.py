"""P1 behavior checks using isolated SQLite storage, never the configured live database."""

import asyncio
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from session_helpers import SessionTestClient as TestClient
import jwt
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.middleware.request_limits import RequestLimitsMiddleware
from app.models import User, RAGDocument
from app.models.request_rate_limit import RequestRateLimit
from app.routers import auth_router, dermatologist_router
from app.routers.diagnosis_router import analyze_skin_image
from app.services import rag_embedding_service, rag_ingestion_service
from app.services.image_validation_service import open_and_validate_image
from app.services.rag_service import build_otc_support_guidance
from app.services.request_limit_service import DatabaseRateLimiter
from app.utils.security import create_access_token, hash_password, password_context, verify_password


@compiles(JSONB, "sqlite")
def sqlite_jsonb_for_tests(_type, _compiler, **_kwargs):
    return "JSON"


class IsolatedDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + str(Path(self.temp.name) / "test.sqlite"),
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, autoflush=False)
        self.app = FastAPI()
        self.app.state.rate_limiter = DatabaseRateLimiter(self.sessions)
        self.app.include_router(auth_router.router)
        self.app.include_router(dermatologist_router.router)
        def isolated_db():
            with self.sessions() as db:
                yield db
        self.app.dependency_overrides[get_db] = isolated_db
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.engine.dispose)

    def register(self, password="ExistingPassword123!", email="p1@example.org"):
        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch("app.services.email_verification_service.send_email_verification", return_value=True) as mail:
            response = self.client.post("/api/auth/register", json={"email": email, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        token = parse_qs(urlsplit(mail.call_args.args[1]).fragment)["token"][0]
        confirmed = self.client.post("/api/auth/verify-email", json={"token": token})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        with self.sessions() as db:
            user = db.query(User).filter_by(email=email.lower()).one()
            return {"id": user.id, "email": user.email}

    def login(self, password="ExistingPassword123!", email="p1@example.org"):
        return self.client.post("/api/auth/login", json={"email": email, "password": password})

    def headers(self, token):
        return {"Authorization": "Bearer " + token}

    def test_long_password_suffixes_and_unicode_are_distinct(self):
        for index, prefix in enumerate(("a" * 72, "\U0001f512" * 20)):
            with self.subTest(prefix=index):
                email = f"long{index}@example.org"
                self.register(prefix + "X", email)
                self.assertEqual(self.login(prefix + "X", email).status_code, 200)
                self.assertEqual(self.login(prefix + "Y", email).status_code, 401)

    def test_legacy_bcrypt_password_remains_usable_and_upgrades_on_login(self):
        account = self.register()
        with self.sessions() as db:
            user = db.get(User, account["id"])
            user.hashed_password = password_context.hash("ExistingPassword123!", scheme="bcrypt")
            db.commit()
        self.assertEqual(self.login().status_code, 200)
        with self.sessions() as db:
            self.assertTrue(db.get(User, account["id"]).hashed_password.startswith("$bcrypt-sha256$"))

    def test_password_change_revokes_every_old_session_including_legacy_tokens(self):
        account = self.register()
        first = self.login().cookies[settings.session_cookie_name]
        self.client.cookies.clear()  # A second browser/device, rather than rotation in the first browser.
        tokens = [first, self.login().cookies[settings.session_cookie_name]]
        legacy = jwt.encode({"sub": account["id"], "exp": 4_000_000_000}, settings.JWT_SECRET_KEY,
                            algorithm=settings.JWT_ALGORITHM)
        tokens.append(legacy)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers(legacy)).status_code, 401)
        changed = self.client.post("/api/auth/change-password", headers=self.headers(tokens[0]), json={
            "current_password": "ExistingPassword123!", "new_password": "NewPassword123!",
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        for token in tokens:
            self.assertEqual(self.client.get("/api/auth/me", headers=self.headers(token)).status_code, 401)
        self.assertEqual(self.login().status_code, 401)
        fresh = self.login("NewPassword123!")
        self.assertEqual(fresh.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers(fresh.cookies[settings.session_cookie_name])).status_code, 200)

    def test_failed_password_change_does_not_revoke_a_session(self):
        self.register()
        headers = self.headers(self.login().cookies[settings.session_cookie_name])
        self.assertEqual(self.client.post("/api/auth/change-password", headers=headers, json={
            "current_password": "WrongPassword", "new_password": "NewPassword123!",
        }).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers).status_code, 200)

    def test_dermatologist_urls_create_update_and_clear_without_losing_private_notes(self):
        account = self.register()
        with self.sessions() as db:
            db.get(User, account["id"]).role = "admin"
            db.commit()
        headers = self.headers(self.login().cookies[settings.session_cookie_name])
        response = self.client.post("/api/dermatologists", headers=headers, json={
            "full_name": "Dr P1 Review", "profile_image_url": "https://example.org/photo.jpg",
            "booking_url": "https://example.org/book", "notes": "Private note",
        })
        self.assertEqual(response.status_code, 201, response.text)
        doctor = response.json()
        updated = self.client.put("/api/dermatologists/" + doctor["id"], headers=headers,
                                  json={"profile_image_url": "https://example.org/new.jpg", "booking_url": None})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["profile_image_url"], "https://example.org/new.jpg")
        self.assertIsNone(updated.json()["booking_url"])
        self.assertEqual(updated.json()["notes"], "Private note")
        self.assertNotIn("notes", self.client.get("/api/dermatologists", headers=headers).json()[0])

    def old_document(self):
        with self.sessions() as db:
            db.add(RAGDocument(source_type="test", title="Existing knowledge", content="Keep this",
                               embedding_json=[0.1, 0.2]))
            db.commit()

    def assert_old_index(self):
        with self.sessions() as db:
            rows = db.query(RAGDocument).all()
            self.assertEqual([(row.title, row.content) for row in rows], [("Existing knowledge", "Keep this")])

    def test_embedding_failure_preserves_old_rag_index(self):
        self.old_document()
        with self.sessions() as db, mock.patch.object(rag_ingestion_service, "embed_text", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                rag_ingestion_service.reindex_rag_documents(db)
        self.assert_old_index()

    def test_commit_failure_after_delete_rolls_back_old_rag_index(self):
        self.old_document()
        with self.sessions() as db, mock.patch.object(rag_ingestion_service, "embed_text", return_value=[0.1, 0.2]), \
                mock.patch.object(db, "commit", side_effect=RuntimeError("commit failed")):
            with self.assertRaises(RuntimeError):
                rag_ingestion_service.reindex_rag_documents(db)
        self.assert_old_index()

    def test_missing_or_empty_knowledge_source_preserves_old_rag_index(self):
        self.old_document()
        for file_path in (Path(self.temp.name) / "missing.json", Path(self.temp.name) / "empty.json"):
            if file_path.name == "empty.json":
                file_path.write_text("[]")
            with self.sessions() as db, mock.patch.object(rag_ingestion_service, "_knowledge_paths", return_value=[("test", file_path)]):
                with self.assertRaises((FileNotFoundError, ValueError)):
                    rag_ingestion_service.reindex_rag_documents(db)
            self.assert_old_index()

    def test_successful_reindex_replaces_old_rows_once(self):
        self.old_document()
        with self.sessions() as db, mock.patch.object(rag_ingestion_service, "embed_text", return_value=[0.1, 0.2]):
            count = rag_ingestion_service.reindex_rag_documents(db)["inserted_chunks"]
        with self.sessions() as db:
            self.assertGreater(count, 1)
            self.assertEqual(db.query(RAGDocument).count(), count)
            self.assertIsNone(db.query(RAGDocument).filter_by(title="Existing knowledge").first())

    def test_separate_limiter_instances_share_budgets_and_expire(self):
        now = [1000]
        first = DatabaseRateLimiter(self.sessions, clock=lambda: now[0])
        second = DatabaseRateLimiter(self.sessions, clock=lambda: now[0])
        first.check("test", "private@example.org", 2, 60)
        second.check("test", "private@example.org", 2, 60)
        with self.assertRaises(HTTPException) as result:
            first.check("test", "private@example.org", 2, 60)
        self.assertEqual(result.exception.status_code, 429)
        self.assertGreater(int(result.exception.headers["Retry-After"]), 0)
        second.check("test", "another@example.org", 2, 60)
        now[0] += 60
        first.check("test", "private@example.org", 2, 60)
        with self.sessions() as db:
            self.assertNotIn("private@example.org", [row.key_hash for row in db.query(RequestRateLimit)])

    def test_concurrent_requests_cannot_overrun_the_shared_limit(self):
        limiter = DatabaseRateLimiter(self.sessions, clock=lambda: 1000)
        def check(_):
            try:
                limiter.check("concurrent", "same-client", 3, 60)
                return 200
            except HTTPException as exc:
                return exc.status_code
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(check, range(10)))
        self.assertEqual(results.count(200), 3)
        self.assertEqual(results.count(429), 7)

    def test_login_account_throttling_is_enforced(self):
        self.register()
        with mock.patch.object(settings, "AUTH_ACCOUNT_REQUESTS_PER_WINDOW", 2):
            self.assertEqual(self.login("wrong").status_code, 401)
            self.assertEqual(self.login("wrong").status_code, 401)
            limited = self.login()
            self.assertEqual(limited.status_code, 429)
            self.assertIn("retry-after", limited.headers)

    def test_streaming_body_limits_and_cors_apply_before_processing(self):
        self.app.add_middleware(RequestLimitsMiddleware)
        self.app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"])
        headers = {"Origin": "http://localhost:5173", "Content-Type": "application/json"}
        for body in (b"x" * 17000, iter([b"x" * 9000, b"x" * 9000])):
            response = self.client.post("/api/auth/login", content=body, headers=headers)
            self.assertEqual(response.status_code, 413, response.text)
            self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")

    def test_ip_throttling_has_retry_header_and_preserves_public_gets(self):
        self.app.add_middleware(RequestLimitsMiddleware)
        with mock.patch.object(settings, "AUTH_IP_REQUESTS_PER_WINDOW", 1):
            self.assertEqual(self.login("wrong").status_code, 401)
            self.assertEqual(self.login("wrong").status_code, 429)
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)


class ResourceAndGuidanceTests(unittest.TestCase):
    def test_reindex_refuses_non_semantic_fallback_vectors(self):
        with mock.patch.object(rag_embedding_service, "_get_sentence_transformer", return_value=None):
            with self.assertRaises(RuntimeError):
                rag_embedding_service.embed_text("test", require_semantic=True)

    def test_high_risk_and_allergy_guidance_do_not_repeat_unfiltered_actives(self):
        entry = {"otc_support_guidance": ["Use benzoyl peroxide or salicylic acid."]}
        for context in ({"risk_level": "High"}, {"red_flags": ["open_wound"]},
                        {"known_allergies_text": "benzoyl peroxide, salicylic acid"}):
            text = " ".join(build_otc_support_guidance(entry, **context)).lower()
            self.assertNotIn("benzoyl peroxide", text)
            self.assertNotIn("salicylic acid", text)
        self.assertEqual(build_otc_support_guidance(entry, risk_level="Low to Moderate"), entry["otc_support_guidance"])

    def test_pixel_limit_is_checked_before_image_verification_or_rgb_decode(self):
        header = mock.Mock(size=(6000, 6000))
        with mock.patch("app.services.image_validation_service.Image.open", return_value=header):
            with self.assertRaises(HTTPException) as result:
                open_and_validate_image(b"header")
        self.assertEqual(result.exception.status_code, 400)
        header.verify.assert_not_called()
        header.convert.assert_not_called()

    def test_valid_image_still_decodes_normally(self):
        buffer = io.BytesIO()
        Image.new("RGB", (128, 128)).save(buffer, format="JPEG")
        self.assertEqual(open_and_validate_image(buffer.getvalue()).size, (128, 128))

    def test_streaming_multipart_limit_closes_partially_spooled_files(self):
        app = FastAPI()
        app.state.rate_limiter = mock.Mock()
        app.add_middleware(RequestLimitsMiddleware)
        @app.post("/api/diagnosis/analyze")
        async def upload(request: Request):
            await request.form()
            return {"unexpected": True}

        chunks = iter([
            b'--test\r\nContent-Disposition: form-data; name="image"; filename="test.jpg"\r\nContent-Type: image/jpeg\r\n\r\n' + b'x' * 700_000,
            b'x' * 700_000 + b'\r\n--test--\r\n',
        ])
        messages, spooled = [], []
        original_spool = tempfile.SpooledTemporaryFile
        def spool(**kwargs):
            file = original_spool(**kwargs)
            spooled.append(file)
            return file
        async def receive():
            return {"type": "http.request", "body": next(chunks), "more_body": True}
        async def send(message):
            messages.append(message)
        scope = dict(type="http", asgi={"version": "3.0"}, http_version="1.1", method="POST", scheme="http",
                     path="/api/diagnosis/analyze", raw_path=b"/api/diagnosis/analyze", root_path="", query_string=b"",
                     headers=[(b"content-type", b"multipart/form-data; boundary=test")],
                     client=("127.0.0.1", 1234), server=("test", 80))
        with mock.patch.object(settings, "MAX_IMAGE_SIZE_MB", 1), \
                mock.patch("starlette.formparsers.SpooledTemporaryFile", side_effect=spool):
            asyncio.run(app(scope, receive, send))
        self.assertEqual(next(m["status"] for m in messages if m["type"] == "http.response.start"), 413)
        self.assertTrue(spooled)
        self.assertTrue(all(file.closed for file in spooled))

    def test_oversized_upload_is_read_only_to_limit_plus_one(self):
        stream = io.BytesIO(b"x" * (2 * 1024 * 1024))
        upload = UploadFile(file=stream, filename="test.jpg", headers={"content-type": "image/jpeg"})
        request = mock.Mock()
        request.app.state.rate_limiter = mock.Mock()
        with mock.patch.object(settings, "MAX_IMAGE_SIZE_MB", 1):
            with self.assertRaises(HTTPException):
                analyze_skin_image(request=request, image=upload, symptoms="itchy rash",
                                   current_user=SimpleNamespace(id="test"), db=None)
        self.assertEqual(stream.tell(), 1024 * 1024 + 1)


if __name__ == "__main__":
    unittest.main()
