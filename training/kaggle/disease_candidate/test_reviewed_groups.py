import copy
import unittest

import reviewed_groups
import train_candidate as baseline


class ReviewedGroupTests(unittest.TestCase):
    def manifest(self):
        rows = [{"path": f"{split}/class{i}/{j}.png", "label": label, "label_index": i,
                 "sha256": f"{i}-{split}-{j}", "split": split}
                for i, label in enumerate(baseline.LABELS)
                for split, count in [("train", 16), ("test", 4)] for j in range(count)]
        splits, quarantine = baseline.make_splits(rows)
        return {"samples": splits, "quarantine": quarantine, "seed": 42,
                "validation_fraction": .15, "labels": baseline.LABELS, "dataset_root": "unused"}

    def test_empty_review_preserves_original_manifest(self):
        original = self.manifest()
        self.assertEqual(original, reviewed_groups.apply_groups(original, []))

    def test_same_image_exemplar_kept_once_without_changing_source(self):
        original = self.manifest()
        before = copy.deepcopy(original)
        train = next(row for row in original["samples"]["train"] if row["label_index"] == 0)
        validation = next(row for row in original["samples"]["validation"] if row["label_index"] == 0)
        result = reviewed_groups.apply_groups(original, [[train["path"], validation["path"]]])
        included = [row for members in result["samples"].values() for row in members]
        self.assertEqual(sum(row["path"] in {train["path"], validation["path"]} for row in included), 1)
        self.assertTrue(result["split_changed_requires_fresh_control"])
        original_membership = {row["path"]: split for split, members in original["samples"].items() for row in members}
        for split, members in result["samples"].items():
            for row in members:
                self.assertEqual(original_membership[row["path"]], split)
        self.assertTrue(any(row["path"] == validation["path"] for row in result["samples"]["validation"]))
        self.assertFalse(any(row["path"] == train["path"] for row in result["samples"]["train"]))
        self.assertEqual(original, before)

    def test_conflicting_labels_and_test_overlap_are_quarantined(self):
        for second_split, second_label in [("validation", 1), ("test", 0)]:
            original = self.manifest()
            first = next(row for row in original["samples"]["train"] if row["label_index"] == 0)
            second = next(row for row in original["samples"][second_split] if row["label_index"] == second_label)
            result = reviewed_groups.apply_groups(original, [[first["path"], second["path"]]])
            included = {row["path"] for members in result["samples"].values() for row in members}
            self.assertFalse({first["path"], second["path"]} & included)
            self.assertEqual(len(result["quarantine"]), 2)

    def test_unreviewed_and_duplicate_paths_rejected(self):
        manifest = self.manifest()
        path = manifest["samples"]["train"][0]["path"]
        for groups in [[[path, "missing.png"]], [[path, path]]]:
            with self.assertRaises(ValueError):
                reviewed_groups.apply_groups(manifest, groups)


if __name__ == "__main__":
    unittest.main()
