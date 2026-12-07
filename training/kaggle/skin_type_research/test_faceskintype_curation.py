"""Leakage regression checks; no source decoding or model imports."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

from curate_faceskintype import RUN
from freeze_faceskintype import frozen_groups, split_groups, verify
import build_faceskintype_training as builder


class CurationTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((RUN / "frozen-manifest.json").read_text())
        self.draft = json.loads((RUN / "curation-draft-v2.json").read_text())

    def test_frozen_accounting_and_all_known_links(self):
        result = verify(self.manifest, self.draft)
        self.assertTrue(result["all_2813_source_paths_accounted_once"])
        self.assertEqual(result["known_cross_partition_links"], 0)
        self.assertEqual(result["counts"], {"train": 461, "validation": 99, "test": 99})

    def test_old_source_cannot_leak_to_evaluation(self):
        self.manifest["partitions"]["test"][0]["prior_dataset_linked"] = True
        with self.assertRaises(AssertionError):
            verify(self.manifest, self.draft)

    def test_unreviewed_or_changed_image_cannot_be_frozen(self):
        review = json.loads((RUN / "visual-review.json").read_text())
        review["all_representatives_reviewed"] = False
        with self.assertRaises(ValueError):
            frozen_groups(self.draft, review)
        review["all_representatives_reviewed"] = True
        review["exclusions"][0]["sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            frozen_groups(self.draft, review)

    def test_same_source_in_two_partitions_is_rejected(self):
        self.manifest["partitions"]["test"][0] = copy.deepcopy(self.manifest["partitions"]["train"][0])
        with self.assertRaises(AssertionError):
            verify(self.manifest, self.draft)

    def test_split_is_stable_and_never_reuses_prior_data_in_holdout(self):
        groups = [g for rows in self.manifest["partitions"].values() for g in rows]
        a, b = split_groups(groups), split_groups(groups)
        self.assertEqual(a, b)
        self.assertTrue(all(not g["prior_dataset_linked"] for s in ["validation", "test"] for g in a[s]))

    def test_builder_is_private_and_hash_bound_without_local_torch(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "job"
            plan = builder.build(folder)
            meta = json.loads((folder / "kernel-metadata.json").read_text())
            self.assertEqual(meta["title"].lower().replace(" ", "-"), meta["id"].split("/")[1])
            self.assertTrue(meta["is_private"] and meta["enable_gpu"])
            self.assertEqual(plan["counts"], {"train": 461, "validation": 99, "test": 99})
            self.assertFalse(plan["application_activation"])
        self.assertNotIn("torch", sys.modules)


if __name__ == "__main__":
    unittest.main()
