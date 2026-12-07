"""Small synthetic checks; never load Torch, app settings or real patient records."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import diagnose_candidate as diagnostic
import review_training as review
import train_candidate as trainer


class ReviewTests(unittest.TestCase):
    def test_real_recorded_logs_reconcile_without_executing_notebook(self):
        notebook = Path(__file__).parents[1] / "review-20261128/latest-training-to-85-perc.ipynb"
        result = review.analyse(notebook, Path(trainer.__file__))
        self.assertTrue(result["embedded_trainer_matches_local"])
        self.assertEqual(len(result["epochs"]), 24)
        self.assertEqual(result["correct"], 1485)
        self.assertEqual(result["incorrect"], 546)
        self.assertEqual(result["additional_correct_needed"], 242)
        self.assertFalse(result["per_class_results_available"])
        self.assertIn("Evidence gaps", review.render(result))

    def test_notebook_source_is_not_executed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "unsafe.ipynb"
            path.write_text(json.dumps({"cells": [{"source": ["TRAINER_SOURCE = print('must not execute')"], "outputs": []}]}))
            with self.assertRaises(ValueError):
                review.notebook_evidence(path)

    def test_paths_reject_traversal_absolute_and_backslash(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for path in ["../escape.jpg", "/outside.jpg", "C:/outside.jpg", "a\\b.jpg", "a//b.jpg", "./a.jpg", ""]:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    diagnostic.safe_image(root, path)
            self.assertEqual(diagnostic.safe_image(root, "train/acne/a.jpg"), (root / "train/acne/a.jpg").resolve())

    def fixture(self):
        rows = [{"label_index": i} for i in range(22)]
        manifest = {"samples": {"validation": rows}}
        report = trainer.metrics(list(range(22)), list(range(22)))
        return manifest, report

    def test_class_report_recomputed_and_corruption_rejected(self):
        manifest, report = self.fixture()
        self.assertEqual(diagnostic.validate_report(report, manifest)["accuracy"], 1)
        for mutate in [lambda r: r.update(accuracy=0.9), lambda r: r.update(accuracy=float("nan")),
                       lambda r: r["confusion_matrix"][0].__setitem__(0, 2),
                       lambda r: r["confusion_matrix"][0].__setitem__(0, -1),
                       lambda r: r["confusion_matrix"].pop()]:
            broken = copy.deepcopy(report)
            mutate(broken)
            with self.assertRaises(ValueError):
                diagnostic.validate_report(broken, manifest)

    def test_error_rankings_use_matrix_counts(self):
        report = trainer.metrics([0, 0, 1, 1], [1, 1, 1, 1])
        result = diagnostic.summarise(report)
        self.assertEqual(result["largest_confusions"][0], {"actual": "Acne", "predicted": "Actinic Keratosis", "count": 2})
        self.assertEqual(result["classes_by_error_count"][0]["errors"], 2)

    def test_report_only_cli_preserves_source_and_refuses_output_reuse(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            experiment, out = base / "experiment", base / "diagnosis"
            experiment.mkdir()
            rows = [{"path": f"{split}/{i}.png", "sha256": f"{split}-{i}",
                     "label_index": i, "label": label}
                    for split in ["train", "validation", "test"] for i, label in enumerate(trainer.LABELS)]
            manifest = {"labels": trainer.LABELS, "dataset_root": str(base / "images"), "seed": 42,
                        "samples": {split: [r for r in rows if r["path"].startswith(split + "/")]
                                    for split in ["train", "validation", "test"]}}
            trainer.write_json(experiment / "manifest.json", manifest)
            report = trainer.metrics(list(range(22)), list(range(22)))
            trainer.write_json(experiment / "best-validation.json", {"epoch": 1, **report})
            trainer.write_json(experiment / "candidate-metadata.json", {
                "architecture": "efficientnet_b3", "preprocessing": {
                    "resize": [300, 300], "mean": trainer.MEAN, "std": trainer.STD},
                "labels": trainer.LABELS, "validation": report, "best_epoch": 1,
                "manifest_sha256": trainer.digest(experiment / "manifest.json")})
            before = {path.name: path.read_bytes() for path in experiment.iterdir()}
            args = ["diagnose_candidate.py", "--experiment", str(experiment), "--output", str(out)]
            with patch("sys.argv", args):
                diagnostic.main()
            result = json.loads((out / "diagnosis.json").read_text())
            self.assertFalse(result["test_inference_performed"])
            self.assertFalse(result["independent_inference_reproduced"])
            self.assertTrue(result["class_report_verified_against_matrix"])
            self.assertEqual(len((out / "class-performance.csv").read_text().splitlines()), 23)
            self.assertEqual(before, {path.name: path.read_bytes() for path in experiment.iterdir()})
            with patch("sys.argv", args), self.assertRaises(FileExistsError):
                diagnostic.main()

    def test_perceptual_bands_retain_four_bit_candidates(self):
        value = 0x123456789ABCDEF0
        modified = value ^ (1 << 1) ^ (1 << 14) ^ (1 << 30) ^ (1 << 50)
        self.assertEqual((value ^ modified).bit_count(), 4)
        self.assertTrue(set(diagnostic.bands(value)) & set(diagnostic.bands(modified)))

    def test_decoded_duplicate_audit_read_only_bounded_and_hash_checked(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = Image.new("RGB", (16, 16), "red")
            paths = [root / "first.png", root / "second.bmp", root / "third.png"]
            for path in paths:
                image.save(path)
            self.assertNotEqual(trainer.digest(paths[0]), trainer.digest(paths[1]))
            rows = [{"path": path.name, "sha256": trainer.digest(path)} for path in paths]
            manifest = {"samples": {"train": [rows[0]], "validation": rows[1:], "test": []}}
            before = [path.read_bytes() for path in paths]
            result = diagnostic.duplicate_audit(manifest, root)
            self.assertTrue(result["complete"])
            self.assertEqual(len(result["pairs"]), 2)
            self.assertEqual(result["pairs"][0]["kind"], "identical_decoded_pixels")
            self.assertEqual(before, [path.read_bytes() for path in paths])
            limited = diagnostic.duplicate_audit(manifest, root, max_pairs=1)
            self.assertFalse(limited["complete"])
            rows[0]["sha256"] = "changed"
            with self.assertRaises(ValueError):
                diagnostic.duplicate_audit(manifest, root)


if __name__ == "__main__":
    unittest.main()
