import ast
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import build_mixup_job as builder


class ExperimentJobTests(unittest.TestCase):
    def audit(self):
        return {"complete": True, "identical_decoded_pixel_pairs": [],
                "strict_perceptual_candidates": [{"a": "train/a.jpg", "b": "train/b.jpg"}]}

    def test_incomplete_unreviewed_and_uncertain_pairs_block_training(self):
        with self.assertRaises(ValueError):
            builder.validate_review({**self.audit(), "complete": False}, {"decisions": []})
        for review in [{"decisions": []}, {"decisions": [{"a": "train/a.jpg", "b": "train/b.jpg", "decision": "uncertain"}]}]:
            with self.assertRaises(ValueError):
                builder.validate_review(self.audit(), review)
        groups = builder.validate_review(self.audit(), {"decisions": [
            {"a": "train/a.jpg", "b": "train/b.jpg", "decision": "same_image"}]})
        self.assertEqual(groups, [["train/a.jpg", "train/b.jpg"]])

    def test_prepared_job_is_private_records_policy_and_does_not_evaluate_test(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = {"complete": True, "identical_decoded_pixel_pairs": [], "strict_perceptual_candidates": []}
            path = root / "audit.json"
            path.write_text(json.dumps(audit))
            review = root / "review.json"
            review.write_text(json.dumps({"audit_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "decisions": []}))
            source, plan = builder.build(root / "job", path, review)
            ast.parse(source)
            metadata = json.loads((root / "job/kernel-metadata.json").read_text())
            self.assertTrue(metadata["is_private"])
            self.assertTrue(metadata["enable_gpu"])
            self.assertFalse(plan["test_evaluation"])
            self.assertFalse(plan["application_activation"])
            self.assertFalse(plan["fresh_control_required"])
            self.assertIn("preflight()", source)
            self.assertNotIn("'--mode', 'evaluate-test'", source)
            self.assertIn("package(trial + '_files_preserved')", source)


if __name__ == "__main__":
    unittest.main()
