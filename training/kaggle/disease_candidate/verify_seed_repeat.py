"""Recompute the finished B3 repeat from saved predictions, with no model imports."""
import argparse
from collections import Counter
import gc
import hashlib
import json
import math
from pathlib import Path
import sys

from verify_completed_mixup import read, split_signature, verify_trial

BASE = Path(__file__).resolve().parent.parent


def verify_repeat(root):
    root = Path(root)
    run = BASE / "runs/b3-seed-repeat-20261201"
    plan = read(run / "job/experiment-plan.json")
    assert read(root / "experiment-plan.json") == plan
    assert (run / "job/repeat_job.py").read_text(encoding="utf-8-sig") == (run / "submission-verification/dermasoul-b3-seed-repeat-20261201.py").read_text(encoding="utf-8-sig")
    metadata = read(run / "submission-verification/kernel-metadata.json")
    assert metadata["id"] == plan["id"] and metadata["is_private"] is True
    assert metadata["dataset_sources"] == [plan["dataset"]]
    signature, counts = split_signature(BASE / "runs/data-audit-20261129-v2/approved-manifest.json")
    assert signature == plan["split_signature"] and counts == plan["counts"]
    assert plan["seed"] == 43 and not plan["partition_membership_changed"]
    preflight = read(root / "gpu-preflight.json")
    assert preflight["passed"] and preflight["default_training_checkpoint_bitwise_equal"]
    inputs = read(root / "input-verification.json")
    assert inputs["images_hash_verified"] == sum(counts.values())
    assert inputs["split_signature"] == signature and inputs["counts"] == counts
    assert not inputs["test_predictions_performed"]
    comparison = read(root / "comparison.json")
    assert comparison["complete"] and comparison["fresh_control"] and comparison["same_split"]
    assert not comparison["app_changed"] and not comparison["test_evaluated"] and not comparison["automatic_activation"]
    assert read(root / "progress.json")["stage"] == "complete"
    results = []
    for trial, saved in zip(plan["trials"], comparison["trials"], strict=True):
        name = trial["name"]
        assert saved["name"] == name
        assert split_signature(root / name / "manifest.json") == (signature, counts)
        assert read(root / name / "manifest.json")["seed"] == 43
        config = read(root / name / "experiment.json")
        assert config["seed"] == 43
        assert config["source_sha256"] == plan["source_sha256"]["train_tuned.py"]
        for key, value in trial["policy"].items():
            assert config[key] == value
        for key, value in plan["control_runtime"].items():
            assert config[key] == value
        result, predictions = verify_trial(root, name)
        for key in ("accuracy", "macro_f1", "skin_cancer_recall", "best_epoch"):
            assert math.isclose(result[key], saved[key], abs_tol=1e-12)
        del predictions
        gc.collect()
        results.append({"name": name, **result, "checkpoint_binary_downloaded": False})
    control, candidate = results
    repeated = (candidate["accuracy"] > control["accuracy"] and candidate["macro_f1"] >= control["macro_f1"]
                and candidate["skin_cancer_recall"] >= control["skin_cancer_recall"])
    gain = 100 * (candidate["accuracy"] - control["accuracy"])
    assert comparison["improvement_repeated_at_new_seed"] == repeated
    assert math.isclose(comparison["accuracy_gain_points"], gain, abs_tol=1e-12)
    assert comparison["target_85_reached"] == (candidate["accuracy"] >= .85)
    assert "torch" not in sys.modules
    return {"verified": True, "all_validation_predictions_recomputed": True,
            "same_partition_membership": True, "split_signature": signature, "counts": counts,
            "seed": 43, "trials": results, "accuracy_gain_points": gain,
            "improvement_repeated_at_new_seed": repeated, "target_85_reached": candidate["accuracy"] >= .85,
            "historical_test_evaluated": False, "application_weights_changed": False,
            "checkpoint_binaries_verified": False, "model_runtime_loaded": False}


def verify_quality(root):
    root = Path(root)
    original = read(BASE / "runs/data-audit-20261129-v2/approved-manifest.json")
    expected = [{**row, "split": split} for split in ("train", "validation", "test")
                for row in original["samples"][split]]
    signature, counts = split_signature(BASE / "runs/data-audit-20261129-v2/approved-manifest.json")
    index = read(root / "index.json")
    rows = index["images"]
    summary = read(root / "summary.json")
    assert summary["complete"] and summary["source_hashes_verified"] == len(expected) == len(rows)
    assert summary["processed_images"] == summary["expected_images"] == len(rows)
    assert summary["split_signature"] == index["split_signature"] == signature
    assert summary["counts_by_partition"] == counts
    assert not summary["source_images_modified"] and not summary["model_imported"]
    assert not summary["application_changed"] and not summary["training_performed"]
    assert not summary["visual_review_complete"] and summary["automatic_exclusions"] == 0
    for number, (actual, source) in enumerate(zip(rows, expected, strict=True)):
        assert actual["number"] == number
        for key in ("path", "sha256", "label", "split"):
            assert actual[key] == source[key]
        assert actual["thumbnail"] in (None, f"{number:05d}.jpg")
    assert Counter(flag for row in rows for flag in row["flags"]) == Counter(summary["flag_counts"])
    assert sum(bool(row["flags"]) for row in rows) == summary["flagged_images"]
    order = read(root / "review-order.json")
    assert sorted(order["numbers"]) == list(range(len(rows)))
    assert order["all_images_included"] and order["labels_hidden_on_sheets"]
    return {"verified": True, "all_records_match_frozen_manifest": True, "images": len(rows),
            "flagged_images": summary["flagged_images"], "flag_counts": summary["flag_counts"],
            "visual_review_complete": False, "automatic_exclusions": 0,
            "clinical_labels_verified": False, "application_changed": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=Path, required=True)
    parser.add_argument("--quality", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = {"repeat": verify_repeat(args.repeat), "quality_inventory": verify_quality(args.quality)}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"repeat_verified": True, "candidate_validation_accuracy": report["repeat"]["trials"][1]["accuracy"],
                      "improvement_repeated": report["repeat"]["improvement_repeated_at_new_seed"],
                      "quality_inventory": report["quality_inventory"]}, indent=2))
