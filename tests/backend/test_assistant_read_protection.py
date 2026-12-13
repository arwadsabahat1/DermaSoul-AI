"""Input/abuse regressions on disposable SQLite and optional real PostgreSQL."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError

import test_doctor_reviews as previous
from session_helpers import session_headers
from app.config import settings
from app.middleware.private_responses import PrivateResponsesMiddleware
from app.models.request_rate_limit import RequestRateLimit
from app.models.doctor_review import DoctorReview
from app.services.request_limit_service import DatabaseRateLimiter


class ProtectionChecks:
    def prepare(self):
        self.client = TestClient(PrivateResponsesMiddleware(self.app), raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self._secrets = {}
        self.clock = 120.0
        self.limiter = DatabaseRateLimiter(self.sessions, clock=lambda: self.clock)
        self.app.state.rate_limiter = self.limiter
        patcher = mock.patch.multiple(settings, ASSISTANT_READ_REQUESTS_PER_WINDOW=60,
                                      ASSISTANT_READ_WINDOW_SECONDS=60)
        patcher.start(); self.addCleanup(patcher.stop)
        self.paths = [
            '/api/consultations/assistant-selection',
            f'/api/consultations/{self.assessment_id}/assistant-context',
            '/api/doctor-reviews/assistant-selection',
            f'/api/doctor-reviews/cases/{self.case_id}/assistant-context',
        ]

    def auth(self, actor='patient', fresh=False):
        if fresh or actor not in self._secrets:
            self._secrets[actor] = session_headers(self.sessions, actor)
        return self._secrets[actor]

    def read(self, path, actor='patient', **kwargs):
        return self.client.get(path, headers=self.auth(actor), **kwargs)

    def test_malformed_ids_are_rejected_before_record_queries(self):
        record_queries = []
        def track(_c, _cursor, sql, _params, _context, _many):
            if sql.lstrip().upper().startswith('SELECT') and ('FROM consultations' in sql or 'FROM doctor_reviews' in sql):
                record_queries.append(sql)
        event.listen(self.engine, 'before_cursor_execute', track)
        try:
            for identifier in ('\x00', 'a'*81, "' OR 1=1--", 'eczéma', 'case_with_underscore', 'case\n'):
                for prefix in ('/api/consultations/', '/api/doctor-reviews/cases/'):
                    response = self.read(prefix+quote(identifier, safe='')+'/assistant-context')
                    self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(record_queries, [])
        finally:
            event.remove(self.engine, 'before_cursor_execute', track)

    def test_offsets_are_bounded_and_normal_pagination_remains_available(self):
        for path in (self.paths[0], self.paths[2]):
            for offset in ('-1', 'NaN', '1e30', '9'*35, '10001'):
                response=self.read(path, params={'offset':offset})
                self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(self.read(path, params={'offset':10000}).status_code, 200)
            self.assertEqual(self.read(path, params={'offset':10}).status_code, 200)

    def test_budget_is_shared_across_routes_and_sessions_then_recovers(self):
        with mock.patch.object(settings, 'ASSISTANT_READ_REQUESTS_PER_WINDOW', 2):
            for path in self.paths[:2]:
                self.assertEqual(self.read(path).status_code, 200)
            for path in self.paths:
                response=self.read(path)
                self.assertEqual(response.status_code, 429, response.text)
                self.assertEqual(response.headers['retry-after'], '60')
                self.assertIn('no-store', response.headers['cache-control'])
            # A new session/header/query string cannot acquire a fresh account budget.
            self.auth(fresh=True)
            response=self.read(self.paths[0]+'?user_id=other&role=admin')
            self.assertEqual(response.status_code, 429)
            with self.sessions() as db:
                row=db.query(RequestRateLimit).filter_by(scope='assistant-read-user').one()
                self.assertEqual(row.request_count, 2)
                self.assertNotEqual(row.key_hash, 'patient')
            self.clock=180.0
            self.assertEqual(self.read(self.paths[2]).status_code, 200)

    def test_other_accounts_and_existing_nonchat_routes_are_not_blocked(self):
        with mock.patch.object(settings, 'ASSISTANT_READ_REQUESTS_PER_WINDOW', 1):
            self.assertEqual(self.read(self.paths[0]).status_code, 200)
            self.assertEqual(self.read(self.paths[1]).status_code, 429)
            self.assertEqual(self.read(self.paths[0], 'other').status_code, 200)
            self.assertEqual(self.read(self.paths[3], 'admin').status_code, 404)
            self.assertEqual(self.read('/api/consultations').status_code, 200)
            self.assertEqual(self.read('/api/auth/me').status_code, 200)
            self.assertIn(self.client.get(self.paths[0]).status_code, (401,403))

    def test_limiter_failure_fails_closed_and_rolls_back(self):
        with mock.patch('app.services.request_limit_service.delete', side_effect=SQLAlchemyError('synthetic failure')):
            response=self.read(self.paths[0])
        self.assertEqual(response.status_code, 503, response.text)
        self.assertNotIn('synthetic', response.text)
        with self.sessions() as db:
            self.assertEqual(db.query(RequestRateLimit).filter_by(scope='assistant-read-user').count(), 0)
        self.assertEqual(self.read(self.paths[0]).status_code, 200)

    def test_read_budget_does_not_checkout_a_second_database_connection(self):
        headers=self.auth() # Issue the test session before measuring the request.
        active=0; peak=0
        def checkout(*_):
            nonlocal active, peak
            active+=1; peak=max(active, peak)
        def checkin(*_):
            nonlocal active
            active-=1
        event.listen(self.engine, 'checkout', checkout)
        event.listen(self.engine, 'checkin', checkin)
        try:
            for path in self.paths:
                self.assertEqual(self.client.get(path, headers=headers).status_code, 200)
            self.assertEqual(peak, 1)
            self.assertEqual(active, 0)
        finally:
            event.remove(self.engine, 'checkout', checkout)
            event.remove(self.engine, 'checkin', checkin)

    def test_cookie_reads_and_existing_limiter_entry_point_share_durable_budgets(self):
        secret=self.auth()['Authorization'].removeprefix('Bearer ')
        with mock.patch.object(settings, 'ASSISTANT_READ_REQUESTS_PER_WINDOW', 1):
            headers={'Cookie':f'{settings.session_cookie_name}={secret}'}
            self.assertEqual(self.client.get(self.paths[0], headers=headers).status_code, 200)
            self.assertEqual(self.client.get(self.paths[2], headers=headers).status_code, 429)
        # Existing auth/analysis callers continue using check() with its own session.
        from fastapi import HTTPException
        first=DatabaseRateLimiter(self.sessions, clock=lambda:120.0)
        second=DatabaseRateLimiter(self.sessions, clock=lambda:120.0)
        first.check('existing-protection', 'synthetic-key', 1, 60)
        with self.assertRaises(HTTPException) as caught:
            second.check('existing-protection', 'synthetic-key', 1, 60)
        self.assertEqual(caught.exception.status_code, 429)


class AssistantReadProtectionTests(ProtectionChecks, unittest.TestCase):
    setUpClass = classmethod(previous.DoctorReviewTests.setUpClass.__func__)
    consultation = previous.DoctorReviewTests.consultation
    approve = previous.DoctorReviewTests.approve
    create = previous.DoctorReviewTests.create
    headers = previous.DoctorReviewTests.headers

    def setUp(self):
        previous.DoctorReviewTests.setUp(self)
        self.assertEqual(self.approve().status_code, 200)
        created=self.create()
        self.assertEqual(created.status_code, 201, created.text)
        self.case_id=created.json()['id']; self.assessment_id='case1'
        self.prepare()


@unittest.skipUnless(os.environ.get('DERMASOUL_TEST_POSTGRES'), 'Disposable PostgreSQL test URL not configured')
class AssistantReadPostgresTests(ProtectionChecks, unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from support.isolated_environment import IsolatedEnvironment
        environment=IsolatedEnvironment(postgres_url=os.environ['DERMASOUL_TEST_POSTGRES'], users=1, include_analysis_routes=False)
        self.addCleanup(environment.close)
        self.engine=environment.engine; self.sessions=environment.sessions; self.app=environment.app
        self.assessment_id='saved-assessment'; self.case_id='protection-case'
        with self.sessions() as db:
            db.add(DoctorReview(id=self.case_id, consultation_id=self.assessment_id, patient_id='patient',
                dermatologist_id='doctor-profile', doctor_user_id='doctor', doctor_name='Synthetic doctor',
                patient_name='Synthetic patient', status='accepted'))
            db.commit()
        self.prepare()

    def test_concurrent_budget_is_atomic(self):
        from concurrent.futures import ThreadPoolExecutor
        headers=self.auth()
        with mock.patch.object(settings, 'ASSISTANT_READ_REQUESTS_PER_WINDOW', 3):
            with TestClient(PrivateResponsesMiddleware(self.app), raise_server_exceptions=False) as client:
                def read(index):
                    return client.get(self.paths[0 if index % 2 else 2], headers=headers).status_code
                with ThreadPoolExecutor(max_workers=4) as executor:
                    statuses=list(executor.map(read, range(8)))
            self.assertEqual(statuses.count(200), 3, statuses)
            self.assertEqual(statuses.count(429), 5, statuses)
            with self.sessions() as db:
                self.assertEqual(db.query(RequestRateLimit).filter_by(scope='assistant-read-user').one().request_count, 3)


if __name__=='__main__':unittest.main()
