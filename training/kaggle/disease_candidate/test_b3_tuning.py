from dataclasses import asdict
import ast
import json
from pathlib import Path
import sys
import tempfile
import unittest

import build_tuning_job
import train_tuned


class B3TuningTests(unittest.TestCase):
    def test_each_trial_changes_exactly_one_factor(self):
        control = asdict(train_tuned.Policy().validate())
        studies = train_tuned.trials()
        self.assertEqual(len(studies), 4)
        self.assertEqual(len({name for name, _ in studies}), 4)
        changed = []
        for name, policy in studies:
            candidate = asdict(policy.validate())
            differences = [key for key in control if control[key] != candidate[key]]
            self.assertEqual(len(differences), 1, name)
            changed.extend(differences)
        self.assertEqual(set(changed), set(control))

    def test_invalid_policies_fail_without_importing_torch(self):
        for field in ("finetune_lr", "weight_decay", "dropout"):
            for value in (float("nan"), float("inf"), -1, True, 10):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    train_tuned.Policy(**{field: value}).validate()
        with self.assertRaises(ValueError):
            train_tuned.Policy(training_crop=1).validate()
        self.assertNotIn("torch", sys.modules)

    def test_missing_or_mismatched_manifest_stops_before_runtime_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "manifest.json").write_text('{}')
            with self.assertRaises(ValueError):
                train_tuned.train({"labels": []}, output)
            (output / "candidate.pth").write_bytes(b"existing-do-not-replace")
            with self.assertRaises(FileExistsError):
                train_tuned.train({}, output)
            self.assertEqual((output / "candidate.pth").read_bytes(), b"existing-do-not-replace")
        self.assertNotIn("torch", sys.modules)

    def test_prepared_job_preserves_evaluation_and_is_private(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "job"
            source, plan = build_tuning_job.build(output)
            ast.parse(source)
            metadata = json.loads((output / "kernel-metadata.json").read_text())
            self.assertTrue(metadata["is_private"])
            self.assertEqual(metadata["dataset_sources"], ["aealemran/skin-disease-dataset-22-class"])
            self.assertEqual(plan["architecture"], "efficientnet_b3")
            self.assertEqual(plan["counts"], {"train": 11386, "validation": 2021, "test": 1415})
            self.assertEqual(plan["seed"], 42)
            self.assertFalse(plan["application_activation"])
            self.assertFalse(plan["test_evaluation"])
            self.assertEqual(plan["epochs"], 24)
            self.assertTrue(plan["requires_repeat_before_activation"])
            self.assertEqual(plan["checkpoint_selection"], "validation_macro_f1; identical to the verified control")
            # Compile embedded implementations too; preparation must never import Torch.
            assignments = {node.targets[0].id: node.value for node in ast.parse(source).body
                           if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
            for name, content in ast.literal_eval(assignments["SOURCES"]).items():
                compile(content, name, "exec")
        self.assertNotIn("torch", sys.modules)


if __name__ == "__main__":
    unittest.main()
