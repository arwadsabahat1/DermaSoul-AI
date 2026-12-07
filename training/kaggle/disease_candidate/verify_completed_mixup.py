"""Recompute the completed experiment's metrics without importing model runtimes."""
from collections import Counter
import csv
import gc
import hashlib
import json
import math
from pathlib import Path
import zipfile


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def split_signature(path):
    manifest = read(path)
    samples = manifest["samples"]
    result = hashlib.sha256(json.dumps(samples, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return result, {split: len(rows) for split, rows in samples.items()}


def verify_trial(root, name):
    folder = root / name
    manifest = read(folder / "manifest.json")
    labels = manifest["labels"]
    expected = {row["path"]: row for row in manifest["samples"]["validation"]}
    del manifest
    gc.collect()
    matrix = [[0 for _ in labels] for _ in labels]
    predictions = {}
    with (root / (name + "-diagnostics/validation-predictions.jsonl")).open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            source = expected[row["path"]]
            assert row["path"] not in predictions
            assert row["actual"] == source["label"] and row["sha256"] == source["sha256"]
            truth, guess = labels.index(row["actual"]), labels.index(row["predicted"])
            assert row["correct"] == (truth == guess)
            matrix[truth][guess] += 1
            predictions[row["path"]] = row
    assert set(predictions) == set(expected)
    report = read(folder / "best-validation.json")
    assert report["confusion_matrix"] == matrix
    count = len(predictions)
    correct = sum(matrix[i][i] for i in range(len(labels)))
    per_class = []
    for index, label in enumerate(labels):
        support = sum(matrix[index])
        selected = sum(row[index] for row in matrix)
        true_positive = matrix[index][index]
        precision = true_positive / selected if selected else 0
        recall = true_positive / support if support else 0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
        per_class.append(dict(label=label, support=support, correct=true_positive,
                              precision=precision, recall=recall, f1=f1))
        saved = report["per_class"][index]
        assert saved["label"] == label and saved["support"] == support
        for metric in ("precision", "recall", "f1"):
            assert math.isclose(saved[metric], per_class[-1][metric], abs_tol=1e-12)
    accuracy = correct / count
    macro_f1 = sum(row["f1"] for row in per_class) / len(labels)
    weighted_f1 = sum(row["f1"] * row["support"] for row in per_class) / count
    assert report["images"] == count
    for key, value in dict(accuracy=accuracy, macro_f1=macro_f1, weighted_f1=weighted_f1).items():
        assert math.isclose(report[key], value, abs_tol=1e-12)
    config = read(folder / "experiment.json")
    metadata = read(folder / "candidate-metadata.json")
    assert config["manifest_sha256"] == metadata["manifest_sha256"] == digest(folder / "manifest.json")
    assert metadata["validation"]["confusion_matrix"] == matrix
    assert metadata["test_evaluated"] is False and metadata["activated_in_application"] is False
    history = read(folder / "history.json")
    selected = max(history, key=lambda row: row["validation_macro_f1"])
    assert selected["epoch"] == report["epoch"] == metadata["best_epoch"]
    assert math.isclose(selected["validation_accuracy"], accuracy, abs_tol=1e-12)
    assert math.isclose(selected["validation_macro_f1"], macro_f1, abs_tol=1e-12)
    diagnosis = read(root / (name + "-diagnostics/diagnosis.json"))
    assert diagnosis["independent_inference_reproduced"] is True
    assert diagnosis["test_inference_performed"] is False and diagnosis["app_modified"] is False
    assert math.isclose(diagnosis["accuracy"], accuracy, abs_tol=1e-12)
    return dict(accuracy=accuracy, macro_f1=macro_f1, weighted_f1=weighted_f1,
                images=count, correct=correct, best_epoch=report["epoch"],
                epochs_completed=len(history), elapsed_training_seconds=history[-1]["elapsed_seconds"],
                skin_cancer_recall=next(row["recall"] for row in per_class if row["label"] == "Skin Cancer"),
                clean_training_subset_comparison=diagnosis["clean_training_subset_comparison"],
                class_report=per_class, checkpoint_sha256=metadata["model_sha256"]), predictions


def verify_archive():
    run = Path(__file__).resolve().parents[1] / "runs/mixup-20261129"
    root = run / "results/dermasoul-mixup-experiment"
    archive = run / "archive/dermasoul-mixup-experiment.zip"
    checksums = {}
    with zipfile.ZipFile(archive) as stored:
        entries = stored.infolist()
        assert len(entries) <= 100 and sum(row.file_size for row in entries) <= 200 * 1024 * 1024
        assert len({row.filename for row in entries}) == len(entries)
        for row in entries:
            assert not row.is_dir() and not Path(row.filename).is_absolute()
            assert ".." not in Path(row.filename).parts and "\\" not in row.filename
            value = hashlib.sha256()
            with stored.open(row) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    value.update(block)
            checksums[row.filename] = value.hexdigest()
            downloaded = root / row.filename
            if downloaded.is_file():
                assert digest(downloaded) == checksums[row.filename]
    for name in ("control", "mixup"):
        metadata = read(root / name / "candidate-metadata.json")
        assert checksums[name + "/candidate.pth"] == metadata["model_sha256"]
        source_name = "train_candidate.py" if name == "control" else "train_regularized.py"
        assert checksums["scripts/" + source_name] == metadata["source_sha256"]
    result = {"archive_bytes": archive.stat().st_size, "archive_sha256": digest(archive),
              "all_entry_crc_and_streamed_sha256_verified": True,
              "downloaded_reports_match_archive": True,
              "both_checkpoint_hashes_match_metadata": True,
              "model_deserialized": False, "entries": checksums}
    target = run / "archive-integrity.json"
    if target.exists():
        raise FileExistsError(target)
    target.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "entries"}, indent=2))


def main():
    base = Path(__file__).resolve().parents[1]
    run = base / "runs/mixup-20261129"
    root = run / "results/dermasoul-mixup-experiment"
    approved_signature, counts = split_signature(base / "runs/data-audit-20261129-v2/approved-manifest.json")
    for name in ("control", "mixup"):
        signature, observed_counts = split_signature(root / name / "manifest.json")
        assert signature == approved_signature and observed_counts == counts
    original_signature, _ = split_signature(root / "original-audit/manifest.json")
    local_plan = read(run / "experiment-plan.json")
    assert read(root / "experiment-plan.json") == local_plan
    assert original_signature == local_plan["original_split_signature"]
    assert read(root / "gpu-preflight.json")["weighted_mixup_loss_and_gradients_passed"] is True
    control, control_predictions = verify_trial(root, "control")
    candidate, candidate_predictions = verify_trial(root, "mixup")
    assert control_predictions.keys() == candidate_predictions.keys()
    paired = Counter((a["correct"], candidate_predictions[path]["correct"])
                     for path, a in control_predictions.items())
    comparison = read(root / "comparison.json")
    for prefix, result in (("control", control), ("mixup", candidate)):
        for metric in ("accuracy", "macro_f1", "skin_cancer_recall"):
            assert math.isclose(comparison[prefix + "_" + metric], result[metric], abs_tol=1e-12)
    assert comparison["app_changed"] is False and comparison["test_evaluated"] is False
    assert comparison["same_split_comparison"] is True and comparison["fresh_control_trained"] is True
    assert math.isclose(comparison["accuracy_gain_points"], 100 * (candidate["accuracy"] - control["accuracy"]), abs_tol=1e-12)
    conclusion = {"status": "Verified within reviewed scope; candidate not recommended for activation",
                  "same_approved_split_verified": True, "split_counts": counts,
                  "gpu_preflight_passed": True, "reports_recomputed_from_all_predictions": True,
                  "control": control, "mixup": candidate,
                  "accuracy_difference_points": 100 * (candidate["accuracy"] - control["accuracy"]),
                  "paired_validation_outcomes": {"both_correct": paired[True, True],
                      "control_only_correct": paired[True, False], "mixup_only_correct": paired[False, True],
                      "both_wrong": paired[False, False]},
                  "target_85_reached": candidate["accuracy"] >= .85,
                  "local_model_loaded": False, "application_model_replaced": False,
                  "historical_test_evaluated": False,
                  "limitations": ["One seed per method; this does not establish a consistent difference across runs.",
                      "Validation selected checkpoints; no independent test or clinical accuracy claim.",
                      "The earlier 73.12% baseline used a different split and is not a like-for-like comparison.",
                      "Strict reviewed grouping cannot rule out all remaining near-duplicates or patient overlap.",
                      "Dataset labels and web-image artifacts remain unadjudicated."]}
    target = run / "verified-comparison.json"
    if target.exists():
        raise FileExistsError(target)
    target.write_text(json.dumps(conclusion, indent=2, allow_nan=False), encoding="utf-8")
    with (run / "verified-class-comparison.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["label", "support", "control_recall", "mixup_recall", "control_f1", "mixup_f1"])
        writer.writeheader()
        for a, b in zip(control["class_report"], candidate["class_report"]):
            assert a["label"] == b["label"] and a["support"] == b["support"]
            writer.writerow(dict(label=a["label"], support=a["support"], control_recall=a["recall"],
                                 mixup_recall=b["recall"], control_f1=a["f1"], mixup_f1=b["f1"]))
    print(json.dumps({key: value for key, value in conclusion.items() if key not in {"control", "mixup"}}, indent=2))
    for name, result in (("control", control), ("mixup", candidate)):
        print(name, json.dumps({key: value for key, value in result.items() if key != "class_report"}))


if __name__ == "__main__":
    main()
