"""Lightweight input/metric/job tests. GPU engineering checks run on Kaggle."""
import ast
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import build_b1_baseline_job as builder
import train_b1_baseline as trainer


class MetricTests(unittest.TestCase):
    def test_confusion_matrix_and_macro_results(self):
        report = trainer.classification_metrics([0, 0, 1, 1, 2, 2], [0, 1, 1, 2, 2, 0])
        self.assertEqual(report["confusion_matrix_rows_actual_columns_predicted"], [[1, 1, 0], [0, 1, 1], [1, 0, 1]])
        for metric in ("accuracy", "macro_f1", "balanced_accuracy"):
            self.assertEqual(report[metric], .5)
        self.assertEqual(report["correct"], 3)

    def test_absent_class_is_not_silently_removed_from_macro(self):
        report = trainer.classification_metrics([0, 0], [0, 0])
        self.assertEqual(report["accuracy"], 1.)
        self.assertEqual(report["macro_f1"], 1 / 3)
        self.assertEqual(report["per_class"]["oily"]["support"], 0)
        for actual, guessed in (([], []), ([0], []), ([0], [3])):
            with self.assertRaises(ValueError):
                trainer.classification_metrics(actual, guessed)

    def test_uncertainty_and_small_sample_extremes(self):
        lower, upper = trainer.wilson_interval(48, 56)
        self.assertLess(lower, .85)
        self.assertGreater(upper, .85)
        self.assertGreater(upper - lower, .15)
        self.assertGreater(trainer.wilson_interval(0, 56)[1], 0)
        self.assertLess(trainer.wilson_interval(56, 56)[0], 1)
        with self.assertRaises(ValueError):
            trainer.wilson_interval(0, 0)


class InputTests(unittest.TestCase):
    def fixture(self, base):
        root = Path(base) / "images"
        root.mkdir()
        manifest = {"status": "FROZEN_RESEARCH_SPLIT", "labels": trainer.LABELS, "seed": 42, "partitions": {}}
        for split, size in (("train", 450), ("validation", 56), ("test", 56)):
            rows = []
            for n in range(size):
                name = f"{split}-{n}.jpg"
                (root / name).write_bytes(name.encode())
                row = {"path": name, "label": trainer.LABELS[n % 3], "label_index": n % 3, "sha256": trainer.digest(root / name)}
                rows.append({"group_id": name, "representative": row, "member_paths": [name]})
            manifest["partitions"][split] = rows
        return root, manifest, Path(base) / "manifest.json"

    def verify(self, root, manifest, path):
        path.write_text(json.dumps(manifest))
        return trainer.verify_inputs(manifest, root, trainer.digest(path), path)

    def test_verify_hashes_and_detect_source_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, manifest, path = self.fixture(temporary)
            report = self.verify(root, manifest, path)
            self.assertEqual(report["selected_images_hash_verified"], 562)
            self.assertFalse(report["test_predictions_performed"])
            (root / "train-0.jpg").write_bytes(b"changed source")
            with self.assertRaisesRegex(ValueError, "changed since audit"):
                self.verify(root, manifest, path)

    def test_path_escape_fails_before_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, manifest, path = self.fixture(temporary)
            manifest["partitions"]["train"][0]["representative"]["path"] = "../outside.jpg"
            with self.assertRaisesRegex(ValueError, "leaves the dataset"):
                self.verify(root, manifest, path)

    def test_duplicate_group_label_mapping_and_split_changes_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, manifest, path = self.fixture(temporary)
            changed = copy.deepcopy(manifest)
            changed["partitions"]["test"][0]["group_id"] = changed["partitions"]["train"][0]["group_id"]
            with self.assertRaisesRegex(ValueError, "Repeated"):
                self.verify(root, changed, path)
            changed = copy.deepcopy(manifest)
            changed["partitions"]["train"][0]["representative"]["label"] = "oily"
            with self.assertRaisesRegex(ValueError, "label mapping"):
                self.verify(root, changed, path)
            changed = copy.deepcopy(manifest)
            changed["partitions"]["test"].pop()
            with self.assertRaisesRegex(ValueError, "count changed"):
                self.verify(root, changed, path)

    def test_manifest_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, manifest, path = self.fixture(temporary)
            self.verify(root, manifest, path)
            sha = trainer.digest(path)
            path.write_text("{}")
            with self.assertRaisesRegex(ValueError, "Frozen split changed"):
                trainer.verify_inputs(manifest, root, sha, path)


class JobTests(unittest.TestCase):
    def test_recovery_title_matches_id_and_preserves_frozen_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "job"
            plan = builder.build(folder, run_id="arwadsabahat/dermasoul-b1-fp32-20261201")
            metadata = json.loads((folder / "kernel-metadata.json").read_text())
            self.assertEqual(metadata["title"].lower().replace(" ", "-"), metadata["id"].split("/")[1])
            self.assertFalse(plan["mixed_precision"])
            self.assertFalse(trainer.POLICY["mixed_precision"])
            self.assertEqual(plan["counts"], {"train": 450, "validation": 56, "test": 56})
            self.assertEqual(plan["frozen_manifest_sha256"], "c181cbe21aae984607dbb929bbd14494f85d28c10a2995604367bbac3111097f")
            self.assertFalse(plan["application_activation"])
        self.assertNotIn("torch", sys.modules)

    def test_other_account_or_invalid_run_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "job"
            for identifier in ("other/dermasoul-b1-example", "arwadsabahat/not-our-model", "arwadsabahat/dermasoul-b1-../escape"):
                with self.assertRaises(ValueError):
                    builder.build(folder, run_id=identifier)
                self.assertFalse(folder.exists())

    def test_private_gpu_job_embeds_only_reviewed_data_and_compatible_trainer(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "job"
            plan = builder.build(folder)
            source = (folder / "baseline_job.py").read_text()
            ast.parse(source)
            metadata = json.loads((folder / "kernel-metadata.json").read_text())
            self.assertTrue(metadata["is_private"])
            self.assertTrue(metadata["enable_gpu"])
            self.assertEqual(metadata["dataset_sources"], ["shakyadissanayake/oily-dry-and-normal-skin-types-dataset"])
            self.assertEqual(plan["counts"], {"train": 450, "validation": 56, "test": 56})
            self.assertFalse(plan["application_weights_uploaded"])
            self.assertFalse(plan["application_activation"])
            self.assertIn("never execute locally", source)
            self.assertNotIn("torch", sys.modules)


if __name__ == "__main__":
    unittest.main()
