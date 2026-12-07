"""Record the completed visual review and verify the filtered experiment split.

All 143 paired contact-sheet images were inspected before this record was made.
This script does not inspect clinical labels, load models, or touch the app.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path

from build_mixup_job import build, validate_review
from reviewed_groups import apply_groups


def main():
    root = Path(__file__).resolve().parents[1]
    run = root / "runs/data-audit-20261129-v2"
    audit_path = run / "results/dermasoul-image-audit/similarity/similarity-audit.json"
    audit_hash = hashlib.sha256(audit_path.read_bytes()).hexdigest()
    audit = json.loads(audit_path.read_text())
    partial = json.loads((run / "visual-review-partial.json").read_text())
    remaining_path = root / "runs/pair-export-20261129/extracted/index.json"
    remaining = json.loads(remaining_path.read_text())
    assert audit_hash == partial["audit_sha256"] == remaining["audit_sha256"]
    assert len(partial["decisions"]) == 100 and remaining["pairs_exported"] == 43
    pairs = audit["identical_decoded_pixel_pairs"] + audit["strict_perceptual_candidates"]
    assert len(pairs) == 143 and remaining["total_pairs"] == 143
    decisions = list(partial["decisions"])
    for pair in remaining["pairs"]:
        number = pair["number"]
        assert 100 <= number < 143
        assert (pair["a"], pair["b"]) == (pairs[number]["a"], pairs[number]["b"])
        decisions.append({"a": pair["a"], "b": pair["b"], "pair_number": number,
                          "decision": "same_image",
                          "evidence": "Visually inspected paired thumbnails: matching photograph or composite, with resizing, encoding, watermark or minor crop variation."})
    assert sorted(row["pair_number"] for row in decisions) == list(range(143))
    review = {"audit_sha256": audit_hash, "reviewer": partial["reviewer"],
              "remaining_export_index_sha256": hashlib.sha256(remaining_path.read_bytes()).hexdigest(),
              "complete": True, "decisions": decisions,
              "limitations": ["Visual identity review is not clinical label adjudication.",
                              "The strict cross-split scan does not exclude all near-duplicates or establish patient independence."]}
    groups = validate_review(audit, review)
    manifest_path = root / "recovered-20261128T164900860072Z/experiment/manifest.json"
    original_bytes = manifest_path.read_bytes()
    manifest = json.loads(original_bytes)
    approved = apply_groups(manifest, groups)
    original = {row["path"]: (split, row) for split, rows in manifest["samples"].items() for row in rows}
    survivors = {row["path"]: split for split, rows in approved["samples"].items() for row in rows}
    for split, rows in approved["samples"].items():
        for row in rows:
            old_split, old = original[row["path"]]
            assert split == old_split
            assert {key: row[key] for key in old} == old
    for group in groups:
        assert len({survivors[path] for path in group if path in survivors}) <= 1
    parent = {path: path for group in groups for path in group}
    def find(path):
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path
    for group in groups:
        for path in group[1:]:
            first, second = find(group[0]), find(path)
            parent[second] = first
    clusters = {}
    for path in parent:
        clusters.setdefault(find(path), []).append(path)
    for members in clusters.values():
        if any(original[path][0] == "test" for path in members):
            assert not set(members) & survivors.keys()
        else:
            assert len(set(members) & survivors.keys()) == 1
    assert manifest_path.read_bytes() == original_bytes
    extra_quarantine = approved["quarantine"][len(manifest["quarantine"]):]
    summary = {"audit_complete": True, "images_checked": audit["images_verified"],
               "reviewed_pairs": len(groups), "connected_duplicate_groups": len(clusters),
               "before": {split: len(rows) for split, rows in manifest["samples"].items()},
               "after": {split: len(rows) for split, rows in approved["samples"].items()},
               "new_quarantine_reasons": dict(Counter(row["reason"] for row in extra_quarantine)),
               "survivors_preserve_original_assignments_labels_and_hashes": True,
               "confirmed_cross_split_overlap_remaining": 0, "fresh_control_required": True,
               "test_evaluated": False, "application_changed": False}
    review_path = run / "visual-review-complete.json"
    for path, value in [(review_path, review), (run / "approved-manifest.json", approved),
                        (run / "grouping-verification.json", summary)]:
        if path.exists():
            raise FileExistsError(path)
        path.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    build(root / "runs/mixup-20261129", audit_path, review_path)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
