"""P2 degraded-mode, model-status, and checkpoint regression checks."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import torch
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

from app.services import model_registry, rag_embedding_service, rag_retrieval_service, readiness_service
from app.services.rag_service import generate_structured_rag_assessment


class SemanticFallbackTests(unittest.TestCase):
    def setUp(self):
        self.states = mock.patch.dict(model_registry._states, {}, clear=True)
        self.states.start()
        self.addCleanup(self.states.stop)

    def test_embedding_failure_never_returns_a_hash_vector(self):
        for failure in (None, RuntimeError("model unavailable")):
            with self.subTest(failure=failure), mock.patch.object(
                rag_embedding_service, "_get_sentence_transformer",
                **({"return_value": None} if failure is None else {"side_effect": failure}),
            ):
                with self.assertRaises(rag_embedding_service.EmbeddingUnavailableError):
                    rag_embedding_service.embed_text("itchy rash")

    def test_success_returns_only_the_real_model_vector_and_records_readiness(self):
        encoder = mock.Mock()
        encoder.encode.return_value = np.array([0.3, 0.4])
        with mock.patch.object(rag_embedding_service, "_get_sentence_transformer", return_value=encoder):
            self.assertEqual(rag_embedding_service.embed_text("rash"), [0.3, 0.4])
        item = next(item for item in model_registry.get_model_registry_snapshot() if item.name == "embedding_model")
        self.assertTrue(item.loaded)
        self.assertTrue(item.ready)

    def test_inference_failure_and_invalid_vectors_are_explicit(self):
        for vector in ([float("nan"), 1.0], [0.0, 0.0], []):
            encoder = mock.Mock()
            encoder.encode.return_value = vector
            with self.subTest(vector=vector), mock.patch.object(rag_embedding_service, "_get_sentence_transformer", return_value=encoder):
                with self.assertRaises(rag_embedding_service.EmbeddingUnavailableError):
                    rag_embedding_service.embed_text("rash")
        self.assertFalse(next(item for item in model_registry.get_model_registry_snapshot() if item.name == "embedding_model").ready)

    def test_unavailable_embeddings_skip_semantic_database_scoring(self):
        db, status = mock.Mock(), {}
        with mock.patch.object(rag_retrieval_service, "embed_text", side_effect=rag_embedding_service.EmbeddingUnavailableError()):
            self.assertEqual(rag_retrieval_service.retrieve_semantic_context(db, "rash", status_out=status), [])
        db.query.assert_not_called()
        self.assertEqual((status["mode"], status["status"]), ("structured_only", "unavailable"))

    def test_incompatible_or_empty_index_has_no_fabricated_scores(self):
        for rows, expected in (([], "index_empty"), ([SimpleNamespace(embedding_json=[0.5])], "index_incompatible")):
            status, db = {}, mock.Mock()
            db.query.return_value.all.return_value = rows
            with mock.patch.object(rag_retrieval_service, "embed_text", return_value=[0.3, 0.4]):
                self.assertEqual(rag_retrieval_service.retrieve_semantic_context(db, "rash", status_out=status), [])
            self.assertEqual(status["status"], expected)
            self.assertEqual(status["mode"], "structured_only")

    def test_partial_index_returns_real_matches_and_explicit_partial_status(self):
        good = SimpleNamespace(id="good", source_type="condition_knowledge", source_id="eczema", title="Eczema",
                               content="Itchy skin", metadata_json={}, embedding_json=[0.3, 0.4])
        db, status = mock.Mock(), {}
        db.query.return_value.all.return_value = [good, SimpleNamespace(embedding_json=[0.5])]
        with mock.patch.object(rag_retrieval_service, "embed_text", return_value=[0.3, 0.4]):
            hits = rag_retrieval_service.retrieve_semantic_context(db, "rash", status_out=status)
        self.assertEqual([hit["id"] for hit in hits], ["good"])
        self.assertEqual(hits[0]["retrieval_score"], 1.0)
        self.assertEqual((status["mode"], status["status"]), ("semantic", "partial"))

    def test_curated_assessment_survives_failure_and_has_zero_semantic_confidence(self):
        with mock.patch.object(rag_retrieval_service, "embed_text", side_effect=rag_embedding_service.EmbeddingUnavailableError()):
            result = generate_structured_rag_assessment(
                predicted_disease="Eczema", disease_confidence=0.9, disease_confidence_level="High",
                predicted_skin_type="dry", skin_type_confidence=0.8, skin_type_confidence_level="High",
                extracted_symptoms=["itching"], red_flags=[], risk_level="Moderate", doctor_warning="Seek care if worse.",
                db=mock.Mock(),
            )
        self.assertEqual(result["retrieval_trace"], [])
        self.assertEqual(result["retrieval_confidence"], 0)
        self.assertEqual(result["retrieval_status"]["mode"], "structured_only")
        self.assertTrue(result["condition_explanation"])
        self.assertTrue(result["knowledge_sources"])


class ModelStatusTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(model_registry._states, {}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_reading_registry_does_not_claim_or_trigger_loading(self):
        models = model_registry.get_model_registry_snapshot()
        self.assertTrue(all(not model.loaded and not model.ready for model in models))
        self.assertTrue(all(model.status == "not_loaded" for model in models))

    def test_loader_records_loading_success_and_failure_without_swallowing_errors(self):
        @model_registry.track_model_load("disease_model")
        def success():
            model = model_registry.get_model_registry_snapshot()[0]
            self.assertEqual(model.status, "loading")
            self.assertFalse(model.loaded)
            return object()
        success()
        self.assertTrue(model_registry.get_model_registry_snapshot()[0].loaded)
        @model_registry.track_model_load("disease_model")
        def failure():
            raise FileNotFoundError("missing")
        with self.assertRaises(FileNotFoundError):
            failure()
        model = model_registry.get_model_registry_snapshot()[0]
        self.assertEqual(model.status, "unavailable")
        self.assertFalse(model.loaded)
        self.assertFalse(model.ready)

    def test_readiness_distinguishes_required_and_optional_failures(self):
        def load(name, failed):
            model_registry.record_model_state(name, "unavailable" if name == failed else "ready", loaded=name != failed)
            if name == failed:
                raise RuntimeError("test load failure")
        for failed, expected_code, expected_status in (
            (None, 200, "ready"), ("embedding_model", 200, "degraded"), ("disease_model", 503, "unavailable"),
            ("skin_input_model", 503, "unavailable"),
        ):
            with self.subTest(failed=failed), mock.patch.object(readiness_service, "engine"), \
                    mock.patch("app.ml.disease_model.disease_model.load_model", side_effect=lambda: load("disease_model", failed)), \
                    mock.patch("app.ml.skin_type_model.skin_type_model.load_model", side_effect=lambda: load("skin_type_model", failed)), \
                    mock.patch("app.services.image_suitability_service.load_skin_input_model", side_effect=lambda: load("skin_input_model", failed)), \
                    mock.patch("app.services.nlp_entities_service._get_ner_pipeline", side_effect=lambda: load("nlp_entity_model", failed)), \
                    mock.patch.object(rag_embedding_service, "_get_sentence_transformer", side_effect=lambda: load("embedding_model", failed)):
                payload, code = readiness_service.probe_readiness()
            self.assertEqual((code, payload["status"]), (expected_code, expected_status))
            self.assertEqual(payload["ready"], expected_code == 200)

    def test_database_failure_is_not_reported_ready(self):
        with mock.patch.object(readiness_service, "engine") as engine:
            engine.connect.side_effect = RuntimeError("database unavailable")
            payload, code = readiness_service.probe_readiness()
        self.assertEqual(code, 503)
        self.assertFalse(payload["ready"])


class NotebookCheckpointTests(unittest.TestCase):
    def test_evaluation_uses_saved_checkpoint_when_final_epoch_weights_differ(self):
        notebook = json.loads((Path(__file__).resolve().parents[2] / "dermatology_kaggle_training_notebook.ipynb").read_text(encoding="utf-8"))
        cell = next(cell for cell in notebook["cells"] if cell.get("id") == "8eb50bb1")
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = str(Path(directory) / "best.pth")
            model = torch.nn.Linear(1, 2, bias=False)
            best_weights = torch.tensor([[1.0], [-1.0]])
            with torch.no_grad():
                model.weight.copy_(best_weights)
            torch.save(model.state_dict(), checkpoint)
            with torch.no_grad():
                model.weight.copy_(-best_weights)
            namespace = dict(model=model, torch=torch, np=np, DEVICE="cpu", MODEL_SAVE_PATH=checkpoint,
                             val_loader=[(torch.tensor([[1.0], [-1.0]]), torch.tensor([0, 1]))],
                             PROJECT_LABELS=["first", "second"], accuracy_score=accuracy_score,
                             f1_score=f1_score, confusion_matrix=confusion_matrix)
            with contextlib.redirect_stdout(io.StringIO()):
                exec(compile("".join(cell["source"]), "notebook evaluation", "exec"), namespace)
            self.assertEqual(namespace["final_acc"], 1.0)
            self.assertTrue(torch.equal(model.weight, best_weights))


if __name__ == "__main__":
    unittest.main()
