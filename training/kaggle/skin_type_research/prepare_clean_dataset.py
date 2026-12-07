"""Build auditable source groups and a complete representative review queue.

This changes no source files, labels, models or application state. Filename
families are conservative grouping hypotheses, not patient identities.
"""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def group_rows(rows, decisions):
    known = {row["path"]: row for row in rows}
    if len(known) != len(rows):
        raise ValueError("Repeated source paths")
    parent = {path: path for path in known}
    def find(path):
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path
    def union(paths):
        first = find(paths[0])
        for path in paths[1:]:
            parent[find(path)] = first
    for field in ("sha256", "decoded_rgb_sha256", "filename_family"):
        matches = defaultdict(list)
        for row in rows:
            matches[row[field]].append(row["path"])
        for members in matches.values():
            union(members)
    # Label prefixes are not reliable source identifiers: a photograph may have
    # been exported under both dry_HASH and normal_HASH. Over-grouping is safer
    # than placing potential related copies in different evaluation partitions.
    matches = defaultdict(list)
    for row in rows:
        token = re.sub(r"^(dry|normal|oily)_", "", row["filename_family"])
        matches[token].append(row["path"])
    for members in matches.values():
        union(members)
    for decision in decisions:
        if decision["same_image"] is not True or decision["a"] not in known or decision["b"] not in known:
            raise ValueError("Unresolved or unknown visual pair")
        union([decision["a"], decision["b"]])
    groups = defaultdict(list)
    for row in rows:
        groups[find(row["path"])].append(row)
    result = []
    for members in groups.values():
        members.sort(key=lambda row: row["path"])
        group_id = hashlib.sha256(json.dumps([(row["path"], row["sha256"]) for row in members]).encode()).hexdigest()
        result.append({"group_id": group_id, "members": members})
    return sorted(result, key=lambda group: group["group_id"])


def prepare(destination):
    audit_run = HERE / "runs/audit-20261129"
    audit = audit_run / "extracted/audit"
    manifest_path = audit / "manifest.json"
    manifest = read(manifest_path)
    reviewed = read(audit_run / "visual-pair-review.json")
    if not reviewed["complete"] or reviewed["pair_index_sha256"] != digest(audit / "pair-review/index.json"):
        raise ValueError("Visual decisions do not bind the exported audit pairs")
    expected = {tuple(sorted((row["a"], row["b"]))) for row in read(audit / "perceptual-candidates.json")}
    actual = [tuple(sorted((row["a"], row["b"]))) for row in reviewed["decisions"]]
    if len(actual) != len(set(actual)) or set(actual) != expected:
        raise ValueError("Incomplete or repeated pair review")
    if manifest["labels"] != ["dry", "normal", "oily"] or manifest["rejected"]:
        raise ValueError("Unexpected labels or previously rejected images")
    groups = group_rows(manifest["rows"], reviewed["decisions"])
    samples = read(audit / "sample-review/index.json")["images"]
    # Do not assert this unresolved sample match is a duplicate. Exclude both
    # groups conservatively while keeping the reason separate from conflicts.
    unresolved_paths = {samples[index]["path"] for index in (37, 42)}
    quarantined, candidates = [], []
    for group in groups:
        members = group["members"]
        if len({row["label"] for row in members}) != 1:
            quarantined.append({**group, "reason": "contradictory_labels_in_conservative_source_group"})
        elif any(row["path"] in unresolved_paths for row in members):
            quarantined.append({**group, "reason": "unresolved_possible_source_overlap_from_sample_review"})
        else:
            # Supplied validation/test images avoid many stored train-time
            # augmentations seen in the audit. This is a deterministic priority,
            # not proof of image quality; every chosen representative is reviewed.
            representative = min(members, key=lambda row: (row["split"] == "train", row["path"]))
            candidates.append({"group_id": group["group_id"], "representative": representative,
                               "member_paths": [row["path"] for row in members],
                               "unused_variant_reason": "one_representative_per_related_source_group"})
    candidates.sort(key=lambda row: (row["representative"]["label_index"], row["group_id"]))
    for number, candidate in enumerate(candidates):
        candidate["review_number"] = number
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    draft = {"version": "b1-source-clean-v1", "status": "PENDING_COMPLETE_REPRESENTATIVE_REVIEW",
             "source_dataset": "shakyadissanayake/oily-dry-and-normal-skin-types-dataset",
             "source_manifest_sha256": digest(manifest_path), "visual_review_sha256": digest(audit_run / "visual-pair-review.json"),
             "labels": manifest["labels"], "grouping_policy": ["exact file hash", "decoded RGB hash", "exported filename family",
                 "source token ignoring class prefix (conservative)", "all visually confirmed same-image edges"],
             "group_count": len(groups), "source_image_count": len(manifest["rows"]),
             "quarantined_groups": quarantined, "review_candidates": candidates,
             "source_images_modified": False, "clinical_labels_corrected": False,
             "training_authorized_by_manifest": False, "evaluation_split_frozen": False,
             "limitations": ["Filename grouping can over-group and does not establish patient independence.",
                 "Unrecognised related photographs may remain in different groups.",
                 "All retained class labels remain the original unverified dataset labels.",
                 "The old B1 training overlap is unknown; new splits do not retroactively make its evaluation independent."]}
    (destination / "draft-manifest.json").write_text(json.dumps(draft, indent=2), encoding="utf-8")
    summary = {"original_files": len(manifest["rows"]), "conservative_source_groups": len(groups),
               "quarantined_groups": len(quarantined), "quarantined_source_files": sum(len(group["members"]) for group in quarantined),
               "quarantine_reasons_groups": dict(Counter(group["reason"] for group in quarantined)),
               "representatives_requiring_review": len(candidates),
               "candidate_class_counts": dict(Counter(row["representative"]["label"] for row in candidates)),
               "training_started": False}
    (destination / "draft-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return draft


if __name__ == "__main__":
    prepare(HERE / "runs/clean-v1-20261129")
