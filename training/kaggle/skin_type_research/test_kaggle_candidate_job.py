import ast
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

import build_kaggle_candidate_audit as builder


class CandidateJobTests(unittest.TestCase):
    def test_faceskintype_job_preserves_unsplit_data_and_excludes_acne_from_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "job"
            source, plan = builder.build(output, face_skin_type=True)
            ast.parse(source)
            metadata = json.loads((output / "kernel-metadata.json").read_text())
            self.assertEqual(plan["expected_images"], 2813)
            self.assertEqual(plan["inventory_options"]["class_aliases"]["berjerawat"], "acne")
            self.assertTrue(plan["inventory_options"]["allow_unsplit_class_folders"])
            self.assertFalse(metadata["enable_gpu"])
            self.assertTrue(metadata["is_private"])
            self.assertEqual(metadata["dataset_sources"], ["muttaqin1113/faceskintype"])
            self.assertEqual(metadata["id"].split("/")[1], metadata["title"].lower().replace(" ", "-"))
            self.assertNotIn("torch", sys.modules)

    def test_frozen_evidence_cpu_only_and_no_app_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "job"
            source, plan = builder.build(output)
            tree = ast.parse(source)
            literals = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
                        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                        and node.targets[0].id in {"SOURCES", "PLAN", "PAYLOAD"}}
            self.assertEqual(literals["PLAN"], plan)
            for name, text in literals["SOURCES"].items():
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), plan["source_hashes"][name])
            metadata = json.loads((output / "kernel-metadata.json").read_text())
            self.assertTrue(metadata["is_private"])
            self.assertFalse(metadata["enable_gpu"])
            self.assertFalse(metadata["enable_internet"])
            self.assertEqual(metadata["dataset_sources"], ["killa92/facial-skin-analysis-and-type-classification"])
            self.assertEqual(metadata["id"].split("/")[1], metadata["title"].lower().replace(" ", "-"))
            self.assertNotIn("torch", sys.modules)
            self.assertEqual(plan["expected_images"], 4093)
            with self.assertRaises(FileExistsError):
                builder.build(output)


if __name__ == "__main__":
    unittest.main()
