"""Freeze a research-only split after exhaustive, bound suitability decisions.

Preserves original labels and source files. No model imports or training.
"""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random

from prepare_clean_dataset import read, digest

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/clean-v1-20261129"


def stratified_split(candidates, seed=42):
    partitions = {name: [] for name in ("train", "validation", "test")}
    for label in ("dry", "normal", "oily"):
        rows = sorted((c for c in candidates if c["representative"]["label"] == label),
                      key=lambda c: c["group_id"])
        # Each class has an independent stream; ordering another class cannot
        # change this class's membership. Selection never uses predictions.
        rng = random.Random(f"b1-clean-v1:{seed}:{label}")
        rng.shuffle(rows)
        count = len(rows)
        n_test = max(1, round(count * .1))
        n_validation = max(1, round(count * .1))
        if count - n_test - n_validation < 1:
            raise ValueError("Insufficient examples for three partitions")
        partitions["test"].extend(rows[:n_test])
        partitions["validation"].extend(rows[n_test:n_test + n_validation])
        partitions["train"].extend(rows[n_test + n_validation:])
    return {name: sorted(rows, key=lambda c: c["group_id"]) for name, rows in partitions.items()}


def validate_partitions(partitions, draft, source_rows):
    source = {r["path"]: r for r in source_rows}
    group_partition, source_partition = {}, {}
    invariants = defaultdict(dict)
    for name, rows in partitions.items():
        for row in rows:
            group_id = row["group_id"]
            if group_id in group_partition:
                raise ValueError("A source group is selected more than once")
            group_partition[group_id] = name
            if row["representative"] != source[row["representative"]["path"]]:
                raise ValueError("Representative label, hash or metadata changed")
            for path in row["member_paths"]:
                if path in source_partition:
                    raise ValueError("Original file belongs to multiple selected groups")
                source_partition[path] = name
                original = source[path]
                for field in ("sha256", "decoded_rgb_sha256", "filename_family"):
                    value = original[field]
                    if value in invariants[field] and invariants[field][value] != name:
                        raise ValueError(f"Cross-partition {field} leakage")
                    invariants[field][value] = name
    if len(source) != draft["source_image_count"]:
        raise ValueError("Original count changed")
    all_paths = []
    for candidate in draft["review_candidates"]:
        all_paths.extend(candidate["member_paths"])
    for group in draft["quarantined_groups"]:
        all_paths.extend(r["path"] for r in group["members"])
    if len(all_paths) != len(set(all_paths)) or set(all_paths) != set(source):
        raise ValueError("Source accounting is incomplete or repeated")


def freeze():
    draft_path = RUN / "draft-manifest.json"
    draft = read(draft_path)
    review = read(RUN / "suitability-review.json")
    if review["draft_sha256"] != digest(draft_path) or review["index_sha256"] != digest(RUN / "review-images/index.json"):
        raise ValueError("Review is not bound to the verified export")
    expected = set(range(len(draft["review_candidates"])))
    pages = review["pages"]
    seen = [n for p in pages for n in range(p["start"], p["end"] + 1)]
    if (review["complete"] is not True or len(seen) != len(set(seen)) or set(seen) != expected
            or not all(p["reviewed"] is True for p in pages)):
        raise ValueError("Complete representative review is required")
    for page in pages:
        if page["sheet_sha256"] != digest(RUN / f"review-sheets/{page['start']:04d}-{page['end']:04d}.jpg"):
            raise ValueError("A reviewed contact sheet changed")
    excluded = {int(n): reason for n, reason in review["excluded"].items()}
    if not set(excluded) <= expected or not all(reason in review["exclusion_criteria"] for reason in excluded.values()):
        raise ValueError("Unknown review decisions")
    candidates = draft["review_candidates"]
    accepted = [c for c in candidates if c["review_number"] not in excluded]
    pair_review = read(RUN / "additional-source-review.json")
    if pair_review["draft_sha256"] != digest(draft_path) or not pair_review["complete"]:
        raise ValueError("Additional source review is incomplete")
    selected = {c["review_number"] for c in accepted}
    for pair in pair_review["decisions"]:
        a, b = pair["a"], pair["b"]
        if pair["verdict"] in ("confirmed_same_photo", "unresolved_photo_overlap"):
            labels = {candidates[n]["representative"]["label"] for n in (a, b)}
            if a in selected and b in selected:
                raise ValueError("Additional related photo pair remains selected twice")
            if (len(labels) > 1 or pair["verdict"] == "unresolved_photo_overlap") and ({a, b} & selected):
                raise ValueError("An unresolved or conflicting photo group remains selected")
    partitions = stratified_split(accepted)
    original = read(HERE / "runs/audit-20261129/extracted/audit/manifest.json")
    if digest(HERE / "runs/audit-20261129/extracted/audit/manifest.json") != draft["source_manifest_sha256"]:
        raise ValueError("Original audit manifest changed")
    validate_partitions(partitions, draft, original["rows"])
    decisions = [{"review_number": c["review_number"], "group_id": c["group_id"],
                  "path": c["representative"]["path"], "decision": "exclude" if c["review_number"] in excluded else "retain_for_research",
                  "reason": excluded.get(c["review_number"], "no_listed_suitability_exclusion_observed"),
                  "clinical_label_verified": False} for c in candidates]
    reference = read(HERE / "original-checkpoint-reference.json")
    repository = HERE.parents[2]
    checkpoint = repository / reference["path"]
    with checkpoint.open("rb") as stream:
        checkpoint_sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if checkpoint_sha != reference["sha256"] or checkpoint.stat().st_size != reference["bytes"]:
        raise ValueError("Active B1 differs from the recorded checkpoint")
    summary = {"source_files": draft["source_image_count"], "conservative_groups": draft["group_count"],
               "initial_quarantined_groups": len(draft["quarantined_groups"]),
               "initial_quarantined_files": sum(len(g["members"]) for g in draft["quarantined_groups"]),
               "all_representatives_reviewed": len(decisions), "suitability_excluded_groups": len(excluded),
               "suitability_excluded_source_files": sum(len(c["member_paths"]) for c in candidates if c["review_number"] in excluded),
               "retained_representatives": len(accepted),
               "unused_variants_in_retained_groups": sum(len(c["member_paths"]) - 1 for c in accepted),
               "counts": {name: {"total": len(rows), "classes": dict(Counter(c["representative"]["label"] for c in rows))}
                          for name, rows in partitions.items()},
               "exclusion_reasons": dict(Counter(excluded.values())),
               "additional_confirmed_photo_pairs": sum(p["verdict"] == "confirmed_same_photo" for p in pair_review["decisions"]),
               "additional_unresolved_photo_pairs": sum(p["verdict"] == "unresolved_photo_overlap" for p in pair_review["decisions"]),
               "known_group_and_exact_hash_cross_split_leakage": 0,
               "all_original_files_accounted_for": True,
               "active_checkpoint_sha256": checkpoint_sha, "active_checkpoint_unchanged": True,
               "training_started": False, "accuracy_measured": False, "clinically_validated": False}
    manifest = {"version": "b1-research-clean-v1", "status": "FROZEN_RESEARCH_SPLIT",
                "source_dataset": draft["source_dataset"], "draft_sha256": digest(draft_path),
                "review_sha256": digest(RUN / "suitability-review.json"), "labels": draft["labels"],
                "additional_source_review_sha256": digest(RUN / "additional-source-review.json"),
                "seed": 42, "split_policy": "stratified 80/10/10, rounded per class, one representative per source group",
                "partitions": partitions, "suitability_decisions": decisions,
                "quarantined_groups": draft["quarantined_groups"],
                "limitations": draft["limitations"] + [
                    "Suitability review used 360px thumbnails, not clinical adjudication or guaranteed detection of all visual artifacts.",
                    "Retained photos may still contain cosmetics, retouching, acquisition bias or subtle overlays not confidently identified.",
                    "No patient identifiers, source-consent verification, professional skin-type ground truth or independent external test set.",
                    "Facial photos do not establish model accuracy for body-part images accepted by the app.",
                    "Cleaning changes the benchmark. Do not compare its accuracy directly against the supplied split.",
                    "Use only for isolated research until model accuracy, class metrics and app compatibility are verified."],
                "source_images_modified": False, "labels_corrected": False,
                "application_model_replaced": False, "summary": summary}
    manifest_path = RUN / "frozen-manifest.json"
    if manifest_path.exists():
        raise ValueError("Frozen split already exists; create a new version")
    manifest_path.write_text(json.dumps(manifest, indent=2))
    (RUN / "frozen-summary.json").write_text(json.dumps({**summary, "manifest_sha256": digest(manifest_path)}, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    freeze()
