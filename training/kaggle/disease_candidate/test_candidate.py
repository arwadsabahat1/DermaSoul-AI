"""Focused checks for leakage controls, metrics, and live-model compatibility."""

import ast
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

import train_candidate as candidate


class DataControlsTests(unittest.TestCase):
    def samples(self):
        result = []
        for i, label in enumerate(candidate.LABELS):
            for j in range(12):
                split = "train" if j < 10 else "test"
                result.append({"path": f"{split}/class{i}/{j}.jpg", "split": split,
                               "label": label, "label_index": i, "sha256": f"{i:02}-{j:02}"})
        return result

    def test_deduplication_conflicts_and_holdout_isolation(self):
        samples = self.samples()
        duplicate = {**samples[0], "path": "train/class0/duplicate.jpg"}
        overlap = {**samples[1], "split": "test", "path": "test/class0/leak.jpg"}
        conflict = {**samples[2], "label": candidate.LABELS[1], "label_index": 1,
                    "path": "train/class1/disputed.jpg"}
        result, quarantine = candidate.make_splits(samples + [duplicate, overlap, conflict])
        included = [r for rows in result.values() for r in rows]
        self.assertEqual(sum(r["sha256"] == samples[0]["sha256"] for r in included), 1)
        self.assertFalse(any(r["sha256"] in {samples[1]["sha256"], samples[2]["sha256"]} for r in included))
        self.assertEqual(len(included) + len(quarantine), len(samples) + 3)
        for a, b in [("train", "validation"), ("train", "test"), ("validation", "test")]:
            self.assertFalse({r["sha256"] for r in result[a]} & {r["sha256"] for r in result[b]})
        for rows in result.values():
            self.assertEqual({r["label"] for r in rows}, set(candidate.LABELS))
        reasons = {r["reason"] for r in quarantine}
        self.assertEqual(reasons, {"same_label_exact_duplicate", "original_train_test_overlap", "conflicting_labels"})

    def test_split_is_stable_when_source_order_changes(self):
        original = candidate.make_splits(self.samples(), seed=42)
        reordered = candidate.make_splits(list(reversed(self.samples())), seed=42)
        self.assertEqual(original, reordered)
        self.assertNotEqual(original[0]["validation"], candidate.make_splits(self.samples(), seed=43)[0]["validation"])

    def test_invalid_labels_paths_and_insufficient_classes_fail(self):
        for replacement in [{"label_index": 21}, {"path": "../outside.jpg"}, {"split": "other"}]:
            samples = self.samples()
            samples[0] = {**samples[0], **replacement}
            with self.assertRaises(ValueError):
                candidate.make_splits(samples)
        with self.assertRaises(ValueError):
            candidate.make_splits([])

    def test_metrics_against_hand_calculation(self):
        actual, predicted = [0, 0, 1, 1], [0, 1, 1, 1]
        result = candidate.metrics(actual, predicted)
        self.assertEqual(result["accuracy"], 0.75)
        self.assertAlmostEqual(result["per_class"][0]["precision"], 1.0)
        self.assertAlmostEqual(result["per_class"][0]["recall"], 0.5)
        self.assertAlmostEqual(result["macro_f1"], (2 / 3 + 0.8) / 22)
        self.assertAlmostEqual(result["weighted_f1"], (2 / 3 + 0.8) / 2)
        with self.assertRaises(ValueError):
            candidate.metrics([], [])

    def test_dataset_detection_rejects_ambiguity(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            for name in ["a", "b"]:
                (base / name / "train").mkdir(parents=True)
                (base / name / "test").mkdir()
            with self.assertRaises(ValueError):
                candidate.find_dataset(base)
            self.assertEqual(candidate.find_dataset(base / "a"), (base / "a").resolve())

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Image audit requires Pillow")
    def test_audit_quarantines_corrupt_files_without_modifying_source(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            data = base / "dataset"
            for i, folder in enumerate(candidate.FOLDER_LABELS):
                for split, count in [("train", 4), ("test", 1)]:
                    directory = data / split / folder
                    directory.mkdir(parents=True)
                    for j in range(count):
                        # Distinct file contents across every class/split.
                        colour = (i * 10, j * 30, 250 if split == "test" else 10)
                        Image.new("RGB", (8, 8), colour).save(directory / f"{j}.png")
            corrupt = data / "train" / "acne" / "corrupt.jpg"
            corrupt.write_bytes(b"This is not an image")
            snapshot = {p.relative_to(data).as_posix(): candidate.digest(p) for p in data.rglob("*") if p.is_file()}
            with contextlib.redirect_stdout(io.StringIO()):
                manifest = candidate.audit(data, base / "output")
            self.assertEqual(sum(len(rows) for rows in manifest["samples"].values()), 110)
            self.assertEqual(len(manifest["quarantine"]), 1)
            self.assertEqual(manifest["quarantine"][0]["reason"], "unreadable_image")
            with self.assertRaises(FileExistsError):
                candidate.audit(data, base / "output")
            with self.assertRaises(ValueError):
                candidate.audit(data, data / "output")
            self.assertEqual(snapshot, {p.relative_to(data).as_posix(): candidate.digest(p) for p in data.rglob("*") if p.is_file()})


class CompatibilityTests(unittest.TestCase):
    def test_labels_and_eval_transform_match_application_source(self):
        root = Path(__file__).resolve().parents[3]
        label_tree = ast.parse((root / "backend/app/ml/class_labels.py").read_text())
        labels = next(ast.literal_eval(n.value) for n in label_tree.body if isinstance(n, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == "DISEASE_CLASS_LABELS" for t in n.targets))
        self.assertEqual(candidate.LABELS, labels)
        if importlib.util.find_spec("torchvision"):
            source = (root / "backend/app/ml/preprocessing.py").read_text()
            namespace = {}
            exec(compile(source, "app_preprocessing", "exec"), namespace)
            self.assertEqual(repr(candidate.transforms_for_app()), repr(namespace["disease_transform"]))

    @unittest.skipUnless(importlib.util.find_spec("torchvision"), "Model smoke check requires application torch")
    def test_candidate_format_loads_strictly_and_predicts_22_classes(self):
        import torch
        from torchvision.models import efficientnet_b3
        torch.set_num_threads(2)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "candidate.pth"
            model = candidate.make_model()
            torch.save(model.state_dict(), path)
            del model
            app_architecture = efficientnet_b3(weights=None, num_classes=22)
            app_architecture.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=True)
            app_architecture.eval()
            with torch.inference_mode():
                output = app_architecture(torch.zeros(1, 3, 300, 300))
            self.assertEqual(tuple(output.shape), (1, 22))
            self.assertTrue(torch.isfinite(output).all())

    def test_notebook_embeds_exact_source_without_saved_execution(self):
        root = Path(__file__).resolve().parent
        notebook = json.loads((root / "DermaSoul_Disease_Candidate.ipynb").read_text(encoding="utf-8"))
        for cell in notebook["cells"]:
            if cell["cell_type"] != "code":
                continue
            source = "".join(cell["source"])
            tree = ast.parse(source)
            self.assertEqual(cell["outputs"], [])
            self.assertIsNone(cell["execution_count"])
            for item in tree.body:
                if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TRAINER_SOURCE" for t in item.targets):
                    self.assertEqual(ast.literal_eval(item.value), (root / "train_candidate.py").read_text(encoding="utf-8"))
                    return
        self.fail("Notebook did not embed its trainer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
