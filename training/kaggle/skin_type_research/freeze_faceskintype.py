"""Freeze a new B1 exploratory experiment after complete hash-bound review."""
from collections import Counter, defaultdict
import hashlib
import json
import random

from curate_faceskintype import LABELS, RUN, Union, save, sha


def frozen_groups(draft, review):
    groups = draft["groups"]
    if not review["all_representatives_reviewed"] or review["reviewed_representatives"] != len(groups):
        raise ValueError("Complete representative review is required")
    union = Union([g["review_number"] for g in groups])
    for ids in review["conservative_visual_related_groups"]:
        for n in ids[1:]:
            union.join(ids[0], n)
    excluded = {r["review_number"]: r for r in review["exclusions"]}
    for n, decision in excluded.items():
        assert groups[n]["representative"]["sha256"] == decision["sha256"]
    merged = defaultdict(list)
    for g in groups:
        merged[union.find(g["review_number"])].append(g)
    keep, quarantine = [], []
    for component in merged.values():
        all_labels = set(label for g in component for label in g["source_labels"])
        allowed = [g for g in component if g["review_number"] not in excluded]
        ids = sorted(g["review_number"] for g in component)
        members = [r for g in component for r in g["members"]]
        base = {"group_id": hashlib.sha256("\n".join(sorted(g["group_id"] for g in component)).encode()).hexdigest(),
                "member_paths": sorted(r["path"] for r in members), "members": members,
                "review_numbers": ids, "prior_paths": sorted({p for g in component for p in g["prior_paths"]}),
                "prior_dataset_linked": any(g["prior_dataset_linked"] for g in component)}
        if len(all_labels) != 1 or not allowed:
            quarantine.append({**base, "reason": "conflicting_source_labels" if len(all_labels) != 1 else "no_visually_accepted_representative",
                               "source_labels": sorted(all_labels)})
            continue
        selected = min(allowed, key=lambda g: g["review_number"])
        row = {**selected["representative"], "label_index": LABELS.index(selected["representative"]["label"])}
        keep.append({**base, "representative": row, "review_number": selected["review_number"],
                     "unused_variant_reason": "one_reviewed_representative_per_conservative_photo_source_group"})
    return keep, quarantine


def split_groups(groups):
    partitions = {"train": [], "validation": [], "test": []}
    rng = random.Random(42)
    for label in LABELS:
        group_class = [g for g in groups if g["representative"]["label"] == label]
        fresh = sorted([g for g in group_class if not g["prior_dataset_linked"]], key=lambda g: g["group_id"])
        rng.shuffle(fresh)
        n = max(10, round(len(group_class) * .15))
        if len(fresh) < 2*n or len(group_class)-2*n < 20:
            raise ValueError("Too few new source groups to reserve useful evaluation sets: " + label)
        partitions["test"].extend(fresh[:n])
        partitions["validation"].extend(fresh[n:2*n])
        heldout = {g["group_id"] for g in fresh[:2*n]}
        partitions["train"].extend(g for g in group_class if g["group_id"] not in heldout)
    for rows in partitions.values():
        rng.shuffle(rows)
    return partitions


def verify(manifest, draft):
    assert manifest["labels"] == LABELS and manifest["status"] == "FROZEN_RESEARCH_SPLIT"
    membership, hashes, pixels, known_old = {}, {}, {}, {}
    selected, source_paths = set(), set()
    by_path = {r["path"]: r for r in draft["source_rows"]}
    for split, groups in manifest["partitions"].items():
        assert Counter(g["representative"]["label"] for g in groups).keys() == set(LABELS)
        for g in groups:
            assert g["group_id"] not in selected
            selected.add(g["group_id"])
            r = g["representative"]
            assert r["path"] in g["member_paths"] and LABELS[r["label_index"]] == r["label"]
            assert r["sha256"] == by_path[r["path"]]["sha256"]
            assert not (split != "train" and g["prior_dataset_linked"])
            for p in g["member_paths"]:
                assert p not in source_paths
                source_paths.add(p)
                row = by_path[p]
                for field, mapping in [("sha256", hashes), ("decoded_rgb_sha256", pixels)]:
                    key = row[field]
                    assert key not in mapping or mapping[key] == split
                    mapping[key] = split
            for p in g["prior_paths"]:
                assert p not in known_old or known_old[p] == split
                known_old[p] = split
            for n in g["review_numbers"]:
                membership[n] = split
    # Check every automated candidate link, including those through prior data.
    node_splits = {}
    for split, groups in manifest["partitions"].items():
        for g in groups:
            for row in g["members"]:
                node_splits[f"c:{row['number']:05d}"] = split
            for p in g["prior_paths"]:
                node_splits["p:" + p] = split
    for edge in draft["links"]:
        a, b = node_splits.get(edge["a"]), node_splits.get(edge["b"])
        assert a is None or b is None or a == b
    all_accounted = list(source_paths)
    for g in manifest["quarantined_groups"]:
        all_accounted.extend(g["member_paths"])
    for g in draft["initial_quarantine"]:
        all_accounted.extend(g["member_paths"])
    all_accounted.extend(r["path"] for r in draft["source_rows"] if r["label"] == "acne")
    assert len(all_accounted) == len(set(all_accounted)) == 2813
    assert set(all_accounted) == set(by_path)
    return {"verified": True, "all_2813_source_paths_accounted_once": True,
            "all_selected_representatives_reviewed": True, "known_cross_partition_links": 0,
            "prior_linked_sources_in_validation_or_test": 0,
            "counts": {s: len(g) for s, g in manifest["partitions"].items()},
            "class_counts": {s: dict(Counter(g["representative"]["label"] for g in gs)) for s, gs in manifest["partitions"].items()},
            "patient_independence_verified": False, "clinical_labels_verified": False,
            "training_performed": False, "active_model_unchanged": True}


def main():
    out = RUN / "frozen-manifest.json"
    if out.exists():
        raise FileExistsError("Frozen membership must not be overwritten")
    draft_path, review_path = RUN / "curation-draft-v2.json", RUN / "visual-review.json"
    draft, review = json.loads(draft_path.read_text()), json.loads(review_path.read_text())
    assert review["draft_sha256"] == sha(draft_path)
    for page in review["pages"]:
        assert sha(RUN / "review-v2" / page["file"]) == page["sha256"]
    groups, quarantine = frozen_groups(draft, review)
    partitions = split_groups(groups)
    limitations = ["Exploratory supplied-label accuracy; clinical dry/normal/oily label validity is unverified.",
        "Patient identifiers and capture-session metadata are unavailable; patient independence is not established.",
        "Exact, perceptual, transformed and visual composition links are conservatively grouped; undiscovered cropped variants can remain.",
        "All known links to the previously examined dataset are confined to training, not evaluation.",
        "Sampling and source-quality differences prevent direct accuracy-delta comparison with the older 56-image experiment.",
        "No clinical utility, demographic fairness, calibrated confidence, consent or complete image licensing assurance follows from these metrics."]
    manifest = {"version": "faceskintype-source-clean-v1", "status": "FROZEN_RESEARCH_SPLIT",
        "source_dataset": "muttaqin1113/faceskintype", "labels": LABELS, "seed": 42,
        "draft_sha256": sha(draft_path), "visual_review_sha256": sha(review_path),
        "partition_policy": "Per-class 70/15/15 approximate source groups; all prior-data-linked groups training only; seed42. No outcome-based exclusions.",
        "partitions": partitions, "quarantined_groups": quarantine,
        "expected_counts": {s: len(gs) for s, gs in partitions.items()},
        "clinical_labels_changed": 0, "source_images_modified": False,
        "evaluation_policy": "Validation macro F1 selects one checkpoint; test scored once after checkpoint hash lock; no test-driven tuning.",
        "limitations": limitations}
    verification = verify(manifest, draft)
    save(out, manifest)
    verification["frozen_manifest_sha256"] = sha(out)
    verification["quality_excluded_review_representatives"] = len(review["exclusions"])
    verification["initial_conflicting_source_groups"] = len(draft["initial_quarantine"])
    verification["further_quarantined_merged_groups"] = len(quarantine)
    save(RUN / "independent-verification.json", verification)
    print(json.dumps(verification, indent=2))


if __name__ == "__main__":
    main()
