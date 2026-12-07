"""Verify a completed candidate without unpickling/loading any model locally."""
import csv
import json
import math
from pathlib import Path
import sys

from curate_faceskintype import HERE, RUN, save, sha
import train_b1_baseline as trainer

TRAINING = HERE / "runs/faceskintype-baseline-20261201"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def verify_submission():
    source = TRAINING / "submission-verification/dermasoul-b1-faceskintype-train-20261201.py"
    assert sha(source) == sha(TRAINING / "job/baseline_job.py")
    meta = read(TRAINING / "submission-verification/kernel-metadata.json")
    assert meta["id"] == "arwadsabahat/dermasoul-b1-faceskintype-train-20261201"
    assert meta["is_private"] and meta["enable_gpu"] and not meta["enable_tpu"]
    assert meta["machine_shape"] == "NvidiaTeslaT4"
    assert meta["dataset_sources"] == ["muttaqin1113/faceskintype"]
    return {"source_matches_exactly": True, "private": True, "gpu": meta["machine_shape"],
            "kernel": meta["id"], "source_dataset": meta["dataset_sources"][0]}


def verify_results():
    submission = verify_submission()
    root = TRAINING / "retrieved/dermasoul-b1-baseline"
    plan = read(TRAINING / "job/experiment-plan.json")
    assert read(root / "experiment-plan.json") == plan
    assert sha(root / "frozen-manifest.json") == sha(RUN / "frozen-manifest.json") == plan["frozen_manifest_sha256"]
    manifest, metadata = read(root / "frozen-manifest.json"), read(root / "candidate-metadata.json")
    assert sha(root / "scripts/train_b1_baseline.py") == plan["trainer_sha256"] == metadata["source_sha256"]
    model_hash = sha(root / "candidate.pth")
    assert model_hash == metadata["model_sha256"]
    assert metadata["labels"] == manifest["labels"] == trainer.LABELS
    assert metadata["architecture"] == "efficientnet_b1"
    assert metadata["input_resize"] == [240, 240]
    assert metadata["mean"] == [.485, .456, .406] and metadata["std"] == [.229, .224, .225]
    assert metadata["mixed_precision"] is False and metadata["strict_app_architecture_reload_passed"]
    assert not metadata["activated_in_application"] and not metadata["clinical_accuracy_established"]
    assert not metadata["current_application_model_accuracy_measured"]
    assert read(root / "gpu-preflight.json")["passed"]
    inputs = read(root / "input-verification.json")
    assert inputs["counts"] == plan["counts"] and inputs["selected_images_hash_verified"] == 659
    verified = {}
    for split, prefix in [("train", "training-set"), ("validation", "validation"), ("test", "test")]:
        expected = {g["representative"]["path"]: g for g in manifest["partitions"][split]}
        truths, guesses, seen, losses = [], [], set(), []
        with (root / (prefix + "-predictions.csv")).open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                group = expected[row["path"]]
                assert row["path"] not in seen
                assert row["sha256"] == group["representative"]["sha256"]
                assert row["source_group"] == group["group_id"]
                assert row["actual_label"] == group["representative"]["label"]
                truth, guess = trainer.LABELS.index(row["actual_label"]), trainer.LABELS.index(row["predicted_label"])
                assert row["correct"] == str(truth == guess)
                probabilities = [float(row["probability_" + label]) for label in trainer.LABELS]
                assert all(math.isfinite(v) and 0 <= v <= 1 for v in probabilities)
                assert math.isclose(sum(probabilities), 1, abs_tol=1e-5)
                assert max(range(3), key=lambda i: probabilities[i]) == guess
                truths.append(truth); guesses.append(guess); seen.add(row["path"])
        assert seen == set(expected)
        metrics = trainer.classification_metrics(truths, guesses)
        report = read(root / (prefix + "-report.json"))
        for key, value in metrics.items():
            if isinstance(value, float):
                assert math.isclose(value, report[key], abs_tol=1e-12)
            else:
                assert value == report[key]
        assert metadata[{"train": "training_set"}.get(split, split)]["correct"] == metrics["correct"]
        verified[split] = metrics
    history = read(root / "history.json")
    chosen = max(history, key=lambda r: (r["validation_macro_f1"], -r["validation_cross_entropy"]))
    locked = read(root / "final-selection.json")
    assert locked["selection_locked_before_test"] and not locked["test_evaluated"]
    assert locked["model_sha256"] == model_hash
    assert locked["selected_epoch"] == chosen["epoch"] == metadata["best_epoch"]
    assert len(history) == metadata["epochs_completed"]
    assert math.isclose(chosen["validation_macro_f1"], verified["validation"]["macro_f1"], abs_tol=1e-12)
    marker = read(root / "test-evaluation-started.json")
    assert marker["attempt"] == 1 and marker["checkpoint_sha256"] == model_hash
    assert read(root / "test-report.json")["test_evaluations"] == 1
    reference = read(HERE / "original-checkpoint-reference.json")
    assert sha(HERE.parents[2] / reference["path"]) == reference["sha256"]
    assert "torch" not in sys.modules
    return {"verified": True, "submission": submission, "all_predictions_independently_recomputed": True,
        "frozen_manifest_sha256": plan["frozen_manifest_sha256"], "candidate_sha256": model_hash,
        "epochs_completed": len(history), "selected_epoch": chosen["epoch"],
        "metrics": verified, "heldout_test_evaluations": 1, "checkpoint_locked_before_test": True,
        "test_wilson_95pct_exploratory": trainer.wilson_interval(verified["test"]["correct"], verified["test"]["count"]),
        "application_models_changed": False, "model_loaded_locally": False,
        "deployed_b1_accuracy_measured": False, "candidate_activated": False,
        "clinical_accuracy_verified": False, "limitations": manifest["limitations"]}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission-only", action="store_true")
    args = parser.parse_args()
    if args.submission_only:
        result = verify_submission()
        save(TRAINING / "submission-verification/verified-submission.json", result)
    else:
        output = TRAINING / "verified-results.json"
        if output.exists():
            raise FileExistsError("Preserve completed results")
        result = verify_results()
        save(output, result)
    print(json.dumps(result, indent=2))
