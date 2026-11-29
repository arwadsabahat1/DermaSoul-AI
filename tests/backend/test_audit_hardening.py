"""Audit regressions: disposable storage, synthetic records and no real email."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import psutil
from fastapi import FastAPI, Request
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment, TEST_PASSWORD
from app.config import settings
from app.middleware.request_limits import RequestLimitsMiddleware
from app.models import User, Product, Dermatologist
from app.services import auth_service
from app.utils.security import verify_password
from session_helpers import SessionTestClient


class AuditHardeningTests(unittest.TestCase):
    def setUp(self):
        self.environment = IsolatedEnvironment(postgres_url=os.environ.get('DERMASOUL_TEST_POSTGRES'), users=0, include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.client = SessionTestClient(self.environment.app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.mail = mock.patch('app.services.email_verification_service.send_email_verification', return_value=True)
        self.mail.start(); self.addCleanup(self.mail.stop)

    def login(self, name="patient"):
        response = self.client.post('/api/auth/login', json={'email': name + '@example.org', 'password': TEST_PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)

    def test_all_api_mutation_methods_reject_oversized_bodies_before_authentication(self):
        for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            response = self.client.request(method, '/api/profile/me', content=b'{}', headers={'Content-Length': '2097166'})
            self.assertEqual(response.status_code, 413, method + response.text)
        self.login()
        self.assertEqual(self.client.put('/api/profile/me', json={'ignored': 'x' * (2 * 1024 * 1024)}).status_code, 413)
        revision = self.client.get('/api/profile/me').json()['revision']
        self.assertEqual(self.client.put('/api/profile/me', json={'full_name': 'Still works'}, headers={'If-Match': '"' + revision + '"'}).status_code, 200)
        self.login('admin')
        article = {'title': 'Unicode article', 'slug': 'unicode-limits', 'category': 'education',
                   'content': '\U0001f33f' * 25000, 'summary': '\U0001f33f' * 2000,
                   'warnings': '\U0001f33f' * 3000, 'precautions': '\U0001f33f' * 3000,
                   'when_to_seek_doctor': '\U0001f33f' * 3000, 'source_urls': '\U0001f33f' * 5000}
        encoded = json.dumps(article, ensure_ascii=True).encode()
        self.assertGreater(len(encoded), 256 * 1024)
        response = self.client.post('/api/education', content=encoded, headers={'Content-Type': 'application/json'})
        self.assertEqual(response.status_code, 201, response.text[:200])

    def test_registration_response_is_neutral_and_preserves_existing_privileges_and_password(self):
        with self.environment.sessions() as db:
            admin = db.get(User, 'admin'); before = (admin.hashed_password, admin.role, admin.token_version)
            db.get(User, 'other').is_active = False; db.commit()
        with mock.patch.object(settings, 'SMTP_ENABLED', True):
            replies = [self.client.post('/api/auth/register', json={'email': address, 'password': 'UnrelatedPassword123!'})
                       for address in ('admin@example.org', 'other@example.org', 'new@example.org')]
        self.assertEqual([r.status_code for r in replies], [200, 200, 200])
        self.assertTrue(all(r.json() == replies[0].json() for r in replies))
        self.assertEqual(set(replies[0].json()), {'message'})
        with self.environment.sessions() as db:
            admin = db.get(User, 'admin')
            self.assertEqual((admin.hashed_password, admin.role, admin.token_version), before)
            self.assertTrue(verify_password(TEST_PASSWORD, admin.hashed_password))
            self.assertFalse(db.get(User, 'other').is_active)

    def test_concurrent_registration_has_one_account_and_no_server_error(self):
        barrier = threading.Barrier(2, timeout=20)
        original = Session.flush
        def synchronized_flush(db, *args, **kwargs):
            if any(isinstance(row, User) and row.email == 'race@example.org' for row in db.new):
                barrier.wait()
            return original(db, *args, **kwargs)
        clients = [SessionTestClient(self.environment.app, raise_server_exceptions=False) for _ in range(2)]
        for client in clients: self.addCleanup(client.close)
        def register(index):
            return clients[index].post('/api/auth/register', json={'email': 'race@example.org', 'password': TEST_PASSWORD})
        with mock.patch.object(settings, 'SMTP_ENABLED', True), mock.patch.object(Session, 'flush', synchronized_flush):
            with ThreadPoolExecutor(max_workers=2) as executor:
                responses = list(executor.map(register, range(2)))
        self.assertEqual([r.status_code for r in responses], [200, 200], [r.text for r in responses])
        self.assertEqual(responses[0].json(), responses[1].json())
        with self.environment.sessions() as db:
            self.assertEqual(db.query(User).filter_by(email='race@example.org').count(), 1)

    def test_unknown_account_still_performs_password_verification(self):
        with mock.patch.object(auth_service, 'verify_password', wraps=verify_password) as verification:
            response = self.client.post('/api/auth/login', json={'email': 'missing@example.org', 'password': 'WrongPassword123!'})
        self.assertEqual(response.status_code, 401)
        verification.assert_called_once()
        self.assertTrue(verification.call_args.args[1].startswith('$bcrypt-sha256$'))

    def seed_catalog(self):
        with self.environment.sessions() as db:
            for index in range(130):
                db.add(Product(id=f'product-{index:03}', name=f'Catalog {index:03}', category='Moisturizer',
                               suitable_skin_types='Dry', ingredients='glycerin', avoid_if_allergic_to='Fragrance sensitivity'))
                db.add(Dermatologist(id=f'directory-{index:03}', full_name=f'Dr Directory {index:03}',
                                     notes='Admin-only credential note', is_active=index != 129,
                                     telemedicine_available=index == 128))
            db.commit()

    def test_pages_bound_queries_and_search_beyond_first_page(self):
        self.seed_catalog(); self.login()
        self.assertEqual(len(self.client.get('/api/products').json()), 100)
        first = self.client.get('/api/products', params={'paged': True, 'limit': 24}).json()
        second = self.client.get('/api/products', params={'paged': True, 'limit': 24, 'offset': 24}).json()
        self.assertEqual(first['total'], 130); self.assertEqual(len(first['items']), 24)
        self.assertFalse({r['id'] for r in first['items']} & {r['id'] for r in second['items']})
        found = self.client.get('/api/products', params={'paged': True, 'search': 'Catalog 129', 'category': 'Moisturizer', 'skin_type': 'Dry'}).json()
        self.assertEqual([r['id'] for r in found['items']], ['product-129'])
        self.assertEqual(self.client.get('/api/products', params={'limit': 10000}).status_code, 422)
        self.assertEqual(self.client.get('/api/products', params={'paged': True, 'search': '%'}).json()['total'], 0)

    def test_doctor_pages_preserve_private_notes_and_active_listing_boundary(self):
        self.seed_catalog(); self.login()
        result = self.client.get('/api/dermatologists', params={'paged': True, 'search': 'Directory', 'include_inactive': True}).json()
        self.assertEqual(result['total'], 129)
        self.assertTrue(all('notes' not in row for row in result['items']))
        remote = self.client.get('/api/dermatologists', params={'paged': True, 'telemedicine_only': True}).json()
        self.assertEqual([r['id'] for r in remote['items']], ['directory-128'])
        self.assertEqual(self.client.get('/api/dermatologists/admin', params={'paged': True}).status_code, 403)
        self.login('admin')
        private = self.client.get('/api/dermatologists/admin', params={'paged': True, 'search': 'Directory 129'}).json()
        self.assertEqual(private['items'][0]['notes'], 'Admin-only credential note')

    def test_label_check_covers_catalog_beyond_displayed_page_and_caps_results(self):
        self.seed_catalog(); self.login()
        response = self.client.post('/api/products/check-label', json={'label': 'Catalog 129', 'known_allergies': None})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['warnings'][0]['productName'], 'Catalog 129')
        result = self.client.post('/api/products/check-label', json={'label': 'Aqua', 'known_allergies': 'fragrance'}).json()
        self.assertEqual(result['total'], 130); self.assertEqual(len(result['warnings']), 50)


class StreamLimitTests(unittest.TestCase):
    def test_missing_or_false_content_length_still_stops_stream(self):
        for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            for length in (None, b'1'):
                app = FastAPI(); app.add_middleware(RequestLimitsMiddleware)
                @app.api_route('/api/stream', methods=[method])
                async def stream(request: Request):
                    await request.body()
                    return {'unreachable': True}
                messages = []; reads = []
                async def receive():
                    reads.append(1)
                    return {'type': 'http.request', 'body': b'x' * 65536, 'more_body': len(reads) < 20}
                async def send(message): messages.append(message)
                headers = [] if length is None else [(b'content-length', length)]
                scope = dict(type='http', asgi={'version': '3.0'}, http_version='1.1', method=method, scheme='http',
                             path='/api/stream', raw_path=b'/api/stream', root_path='', query_string=b'', headers=headers,
                             client=('127.0.0.1', 1), server=('test', 80))
                asyncio.run(app(scope, receive, send))
                self.assertEqual(next(m['status'] for m in messages if m['type'] == 'http.response.start'), 413)
                self.assertEqual(len(reads), 5)

    def test_interrupted_owner_does_not_leave_a_test_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / 'child.pid'
            tests_root = str(Path(__file__).resolve().parents[1])
            child_code = "import sys,time,os;sys.path.insert(0,sys.argv[1]);from support.process_owner import watch_owner;watch_owner(int(sys.argv[2]));open(sys.argv[3],'w').write(str(os.getpid()));time.sleep(60)"
            owner_code = "import subprocess,sys,os,time;subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2],str(os.getpid()),sys.argv[3]]);time.sleep(60)"
            owner = subprocess.Popen([sys.executable, '-c', owner_code, child_code, tests_root, str(pid_file)])
            child = None
            def alive(process):
                try:
                    return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
                except psutil.NoSuchProcess:
                    return False
            try:
                deadline = time.monotonic() + 20
                while not pid_file.exists() and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(pid_file.exists(), 'Child did not initialize')
                child = psutil.Process(int(pid_file.read_text())); self.assertTrue(child.is_running())
                owner.kill(); owner.wait(timeout=10)
                deadline = time.monotonic() + 5
                while alive(child) and time.monotonic() < deadline: time.sleep(.1)
                self.assertFalse(alive(child))
            finally:
                if owner.poll() is None: owner.kill(); owner.wait(timeout=10)
                if child and alive(child): child.kill()
