"""Small data-only checks; no model imports or source image loading."""
import copy
import unittest

from prepare_clean_dataset import group_rows
from freeze_clean_split import stratified_split, validate_partitions


def row(path, label, sha, decoded, family):
    return {"path": path, "label": label, "sha256": sha,
            "decoded_rgb_sha256": decoded, "filename_family": family}


class GroupingTests(unittest.TestCase):
    def test_transitive_groups_and_conflicting_prefix_variants(self):
        rows = [row("a", "dry", "1", "d1", "dry_source_jpg"),
                row("b", "dry", "2", "d2", "dry_source_jpg"),
                row("c", "normal", "3", "d3", "normal_source_jpg"),
                row("d", "oily", "4", "d4", "oily_other_jpg"),
                row("e", "oily", "5", "d4", "oily_separate_jpg")]
        before = copy.deepcopy(rows)
        groups = group_rows(rows, [])
        self.assertEqual(sorted(sorted(m["path"] for m in g["members"]) for g in groups),
                         [["a", "b", "c"], ["d", "e"]])
        self.assertEqual(rows, before)
        self.assertEqual(groups, group_rows(list(reversed(rows)), []))

    def test_visual_edge_merges_whole_groups(self):
        rows = [row("a", "dry", "1", "d1", "dry_a"),
                row("b", "normal", "2", "d2", "normal_b"),
                row("c", "normal", "2", "d2", "normal_b")]
        groups = group_rows(rows, [{"a": "a", "b": "b", "same_image": True}])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["members"]), 3)

    def test_reject_unconfirmed_or_unknown_pairs_and_duplicate_paths(self):
        rows = [row("a", "dry", "1", "d1", "dry_a")]
        for decision in ({"a": "a", "b": "a", "same_image": False},
                         {"a": "a", "b": "missing", "same_image": True}):
            with self.assertRaises(ValueError):
                group_rows(rows, [decision])
        with self.assertRaises(ValueError):
            group_rows(rows + rows, [])


class SplitTests(unittest.TestCase):
    def candidates(self):
        candidates = []
        for label in ("dry", "normal", "oily"):
            for n in range(30):
                key = f"{label}-{n}"
                source = row(key, label, key, key, key)
                candidates.append({"group_id": key, "representative": source, "member_paths": [key]})
        return candidates

    def test_split_is_reproducible_order_independent_and_stratified(self):
        candidates = self.candidates()
        split = stratified_split(candidates)
        self.assertEqual(split, stratified_split(list(reversed(candidates))))
        self.assertEqual([len(split[n]) for n in ("train", "validation", "test")], [72, 9, 9])
        all_ids = [c["group_id"] for rows in split.values() for c in rows]
        self.assertEqual(len(all_ids), len(set(all_ids)))
        draft = {"source_image_count": 90, "review_candidates": candidates, "quarantined_groups": []}
        validate_partitions(split, draft, [c["representative"] for c in candidates])

    def test_hash_leakage_and_mutated_label_rejected(self):
        candidates = self.candidates()
        source = [c["representative"] for c in candidates]
        draft = {"source_image_count": 90, "review_candidates": candidates, "quarantined_groups": []}
        split = stratified_split(candidates)
        split["test"][0]["representative"]["sha256"] = split["train"][0]["representative"]["sha256"]
        with self.assertRaisesRegex(ValueError, "leakage"):
            validate_partitions(split, draft, source)
        candidates = self.candidates()
        split = copy.deepcopy(stratified_split(candidates))
        split["test"][0]["representative"]["label"] = "wrong"
        with self.assertRaisesRegex(ValueError, "changed"):
            validate_partitions(split, {**draft, "review_candidates": candidates},
                                [c["representative"] for c in candidates])

    def test_tiny_classes_cannot_freeze(self):
        with self.assertRaises(ValueError):
            stratified_split(self.candidates()[:2])


if __name__ == "__main__":
    unittest.main()
