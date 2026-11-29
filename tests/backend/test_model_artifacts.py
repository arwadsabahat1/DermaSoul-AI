"""Exercise provenance with synthetic checkpoint bytes; never import Torch."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from datetime import timedelta

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from app.database import Base
from app.models import User, Consultation, ConsultationModelArtifact
from app.services.model_artifact_service import load_verified_checkpoint
from app.services.report_service import save_consultation_result
from app.scripts.migrate_model_artifacts import migrate
from app.models.analysis_job import AnalysisJob
from app.services import analysis_queue_service as queue
from app.services.session_service import now


@compiles(JSONB, "sqlite")
def sqlite_json(_type, _compiler, **_kwargs):
    return "JSON"


class CheckpointIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "candidate.pth"
        self.content = b"synthetic-model-checkpoint" * 100
        self.path.write_bytes(self.content)

    def test_reader_gets_original_bytes_and_fingerprint_has_no_path(self):
        checkpoint, identity = load_verified_checkpoint(self.path, lambda stream: stream.read())
        self.assertEqual(checkpoint, self.content)
        self.assertEqual(identity, {"sha256": hashlib.sha256(self.content).hexdigest(), "size_bytes": len(self.content)})

    def test_fingerprint_does_not_follow_replaced_path(self):
        def reader(stream):
            replacement = self.path.with_suffix(".new")
            replacement.write_bytes(b"next-release")
            try:
                os.replace(replacement, self.path)
            except PermissionError:
                # Windows can refuse replacement of an open file. This is safe,
                # and the separate in-place-change case still exercises fencing.
                pass
            return stream.read()
        value, identity = load_verified_checkpoint(self.path, reader)
        self.assertEqual(value, self.content)
        self.assertEqual(identity["sha256"], hashlib.sha256(self.content).hexdigest())

    def test_in_place_change_cannot_produce_a_successful_identity(self):
        def reader(stream):
            value = stream.read()
            self.path.write_bytes(b"modified-checkpoint")
            return value
        with self.assertRaises(ValueError):
            load_verified_checkpoint(self.path, reader)

    def test_failed_deserialization_is_not_reported_as_loaded(self):
        def reader(stream):
            raise ValueError("synthetic unreadable checkpoint")
        with self.assertRaisesRegex(ValueError, "synthetic unreadable"):
            load_verified_checkpoint(self.path, reader)

    def test_empty_checkpoint_is_refused_before_reader(self):
        self.path.write_bytes(b"")
        with self.assertRaises(ValueError):
            load_verified_checkpoint(self.path, lambda stream: self.fail("reader must not run"))


class ProvenancePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        with self.sessions() as db:
            db.add(User(id="synthetic", email="synthetic@example.org", hashed_password="unused", role="user", is_active=True))
            db.commit()
        self.result = dict(symptoms="Synthetic rash", predicted_disease="Eczema", disease_confidence=.7,
            disease_confidence_level="Moderate", predicted_skin_type="Dry", skin_type_confidence=.8,
            skin_type_confidence_level="High", risk_level="Moderate", doctor_warning="Synthetic guidance")
        self.identities = {name: {"sha256": digest * 64, "size_bytes": 24, "architecture": architecture}
            for name, digest, architecture in (("disease_model", "a", "efficientnet-b3"), ("skin_type_model", "b", "efficientnet-b1"))}

    def test_assessment_retains_exact_identities_independently_of_queue(self):
        with self.sessions() as db:
            row = save_consultation_result(db, "synthetic", self.result | {"model_artifacts": self.identities})
            identifier = row.id
        with self.sessions() as db:
            identities = {row.model_name: row.identity for row in db.query(ConsultationModelArtifact).filter_by(consultation_id=identifier)}
            self.assertEqual(identities, self.identities)
            self.assertEqual(db.get(Consultation, identifier).predicted_disease, "Eczema")

    def test_legacy_or_synthetic_result_never_gets_invented_provenance(self):
        with self.sessions() as db:
            save_consultation_result(db, "synthetic", self.result)
            self.assertEqual(db.query(ConsultationModelArtifact).count(), 0)

    def test_failed_completion_rolls_back_both_records(self):
        with self.sessions() as db:
            save_consultation_result(db, "synthetic", self.result | {"model_artifacts": self.identities}, commit=False)
            db.flush()
            db.rollback()
        with self.sessions() as db:
            self.assertEqual(db.query(Consultation).count(), 0)
            self.assertEqual(db.query(ConsultationModelArtifact).count(), 0)

    def test_deleting_assessment_removes_its_provenance(self):
        with self.sessions() as db:
            row = save_consultation_result(db, "synthetic", self.result | {"model_artifacts": self.identities})
            db.delete(row)
            db.commit()
            self.assertEqual(db.query(ConsultationModelArtifact).count(), 0)

    def test_additive_migration_is_repeatable_and_preserves_legacy_assessment(self):
        with self.sessions() as db:
            row = save_consultation_result(db, "synthetic", self.result)
            identifier = row.id
        ConsultationModelArtifact.__table__.drop(self.engine)
        for _ in range(2):
            with self.engine.begin() as connection:
                migrate(connection)
        with self.sessions() as db:
            self.assertEqual(db.get(Consultation, identifier).symptoms, "Synthetic rash")
            self.assertEqual(db.query(ConsultationModelArtifact).count(), 0)

    def test_queue_completion_and_expired_job_cleanup_keep_provenance(self):
        # Exercise the production completion transaction and response validation,
        # with only the expensive inference function replaced by synthetic output.
        from test_analysis_queue import AnalysisQueueTests
        from support.analysis_fixture import synthetic_processor
        AnalysisQueueTests.setUpClass()
        fixture = AnalysisQueueTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        identifier = fixture.submit().json()["id"]
        def processor(*args):
            return synthetic_processor(*args) | {"model_artifacts": self.identities}
        self.assertTrue(queue.execute(fixture.factory, *queue.claim(fixture.factory), processor=processor))
        with fixture.factory() as db:
            job = db.get(AnalysisJob, identifier)
            assessment = job.consultation_id
            self.assertEqual(job.result["model_artifacts"], self.identities)
            job.finished_at = now() - timedelta(days=31)
            db.commit()
        queue.cleanup(fixture.factory)
        with fixture.factory() as db:
            self.assertIsNone(db.get(AnalysisJob, identifier))
            self.assertIsNotNone(db.get(Consultation, assessment))
            self.assertEqual({row.model_name: row.identity for row in db.query(ConsultationModelArtifact)
                .filter_by(consultation_id=assessment)}, self.identities)
