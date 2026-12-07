"""Independently reconcile source accounting and known leakage constraints."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from prepare_clean_dataset import read, digest

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/clean-v1-20261129"


def verify():
    frozen = read(RUN / "frozen-manifest.json")
    draft = read(RUN / "draft-manifest.json")
    review = read(RUN / "suitability-review.json")
    source = read(HERE / "runs/audit-20261129/extracted/audit/manifest.json")
    by_path = {row["path"]: row for row in source["rows"]}
    assert frozen["labels"] == source["labels"] == ["dry", "normal", "oily"]
    assert frozen["draft_sha256"] == digest(RUN / "draft-manifest.json")
    assert frozen["review_sha256"] == digest(RUN / "suitability-review.json")
    assert frozen["additional_source_review_sha256"] == digest(RUN / "additional-source-review.json")
    selected, members = {}, {}
    reason_counts = Counter()
    accounting = Counter()
    covered = set()
    draft_candidates = {c["review_number"]: c for c in draft["review_candidates"]}
    excluded = {int(n): reason for n, reason in review["excluded"].items()}
    for partition, rows in frozen["partitions"].items():
        for candidate in rows:
            number = candidate["review_number"]
            assert candidate == draft_candidates[number]
            assert number not in selected and number not in excluded
            selected[number] = partition
            assert candidate["representative"] == by_path[candidate["representative"]["path"]]
            for path in candidate["member_paths"]:
                assert path not in covered
                covered.add(path)
                members[path] = partition
                accounting["retained_representative" if path == candidate["representative"]["path"] else "unused_related_variant"] += 1
    for number, reason in excluded.items():
        reason_counts[reason] += 1
        for path in draft_candidates[number]["member_paths"]:
            assert path not in covered
            covered.add(path)
            accounting["suitability_quarantined_file"] += 1
    for group in draft["quarantined_groups"]:
        for row in group["members"]:
            assert row == by_path[row["path"]] and row["path"] not in covered
            covered.add(row["path"])
            accounting["initial_quarantined_file"] += 1
    assert covered == set(by_path) and sum(accounting.values()) == 3152
    assert set(selected) | set(excluded) == set(draft_candidates)
    assert len(frozen["suitability_decisions"]) == len(draft_candidates)
    for field in ("sha256", "decoded_rgb_sha256", "filename_family", "source_token"):
        values = defaultdict(set)
        for path, partition in members.items():
            row = by_path[path]
            key = re.sub(r"^(dry|normal|oily)_", "", row["filename_family"]) if field == "source_token" else row[field]
            values[key].add(partition)
        assert not any(len(parts) > 1 for parts in values.values()), field
    original_pairs = read(HERE / "runs/audit-20261129/visual-pair-review.json")["decisions"]
    for pair in original_pairs:
        a, b = members.get(pair["a"]), members.get(pair["b"])
        assert a is None or b is None or a == b
    additional = read(RUN / "additional-source-review.json")
    assert len(additional["decisions"]) == len(read(RUN / "additional-pair-candidates.json")["pairs"]) == 19
    for pair in additional["decisions"]:
        a, b = pair["a"], pair["b"]
        if pair["verdict"] in ("confirmed_same_photo", "unresolved_photo_overlap"):
            assert not (a in selected and b in selected)
            labels = {draft_candidates[n]["representative"]["label"] for n in (a, b)}
            if len(labels) > 1 or pair["verdict"] == "unresolved_photo_overlap":
                assert a not in selected and b not in selected
    for filename, sha in additional["pair_sheet_sha256"].items():
        assert digest(RUN / "additional-pair-sheets" / filename) == sha
    reference = read(HERE / "original-checkpoint-reference.json")
    with (HERE.parents[2] / reference["path"]).open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == reference["sha256"]
    summary = read(RUN / "frozen-summary.json")
    assert summary["manifest_sha256"] == digest(RUN / "frozen-manifest.json")
    assert summary["retained_representatives"] == len(selected)
    assert summary["exclusion_reasons"] == dict(reason_counts)
    counts = {name: dict(Counter(c["representative"]["label"] for c in rows)) for name, rows in frozen["partitions"].items()}
    result = {"verified": True, "frozen_manifest_sha256": summary["manifest_sha256"],
              "source_accounting": dict(accounting), "source_files_accounted": sum(accounting.values()),
              "original_class_counts": dict(Counter(r["label"] for r in source["rows"])),
              "split_class_counts": counts, "all_selected_representatives_reviewed": True,
              "known_cross_partition_links": 0, "active_model_unchanged": True,
              "training_performed": False, "labels_clinically_verified": False,
              "readiness": "Exploratory fresh B1 training only. Test n=56 means one error changes accuracy by about 1.79 percentage points. No reliable 85% or clinical-generalisation claim yet."}
    (RUN / "independent-verification.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    verify()
