"""Real PostgreSQL lock/transaction checks in uniquely named disposable schemas."""
import io
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from PIL import Image
from sqlalchemy import text
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment
from support.analysis_fixture import photo_bytes, synthetic_processor
from app.models.analysis_job import AnalysisJob
from app.models import Consultation
from app.scripts.migrate_analysis_queue import migrate
from app.services import analysis_queue_service as queue


@unittest.skipUnless(os.environ.get("DERMASOUL_TEST_POSTGRES"), "Set DERMASOUL_TEST_POSTGRES to enable disposable PostgreSQL integration checks")
class PostgresAnalysisQueueTests(unittest.TestCase):
    def setUp(self):
        self.environment = IsolatedEnvironment(postgres_url=os.environ["DERMASOUL_TEST_POSTGRES"], users=0, include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.factory = self.environment.sessions
        self.content = photo_bytes()

    def enqueue(self, key="same-submission-000000", user="patient"):
        with self.factory() as db:
            return queue.enqueue(db, user, key, {"symptoms": "Synthetic test rash"}, self.content, Image.open(io.BytesIO(self.content))).id

    def test_parallel_idempotent_submissions_create_exactly_one_job(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            identifiers = list(pool.map(lambda _: self.enqueue(), range(8)))
        self.assertEqual(len(set(identifiers)), 1)
        with self.factory() as db: self.assertEqual(db.query(AnalysisJob).count(), 1)

    def test_claim_limit_and_completion_fence_hold_on_postgresql(self):
        self.enqueue(); self.enqueue(user="other")
        with ThreadPoolExecutor(max_workers=8) as pool:
            identities = [value for value in pool.map(lambda _: queue.claim(self.factory), range(8)) if value]
        self.assertEqual(len(identities), 1)
        old = identities[0]
        with self.factory() as db:
            db.get(AnalysisJob, old[0]).lease_expires_at = queue.now() - timedelta(seconds=1); db.commit()
        fresh = queue.claim(self.factory)
        self.assertNotEqual(fresh[1], old[1])
        self.assertFalse(queue.execute(self.factory, *old, processor=synthetic_processor))
        self.assertTrue(queue.execute(self.factory, *fresh, processor=synthetic_processor))
        self.assertFalse(queue.execute(self.factory, *fresh, processor=synthetic_processor))
        with self.factory() as db:
            self.assertEqual(db.query(Consultation).count(), 2)  # seed plus exactly one completed analysis

    def test_repeatable_additive_migration_preserves_existing_records(self):
        with self.environment.engine.begin() as connection:
            before = connection.execute(text("SELECT row_to_json(t)::text FROM users t ORDER BY id")).scalars().all()
            AnalysisJob.__table__.drop(connection)
            migrate(connection); migrate(connection)
            after = connection.execute(text("SELECT row_to_json(t)::text FROM users t ORDER BY id")).scalars().all()
        self.assertEqual(before, after)
