"""Validate a supplied experiment ZIP as data; never execute archived code or load weights."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import shutil
import zipfile

import diagnose_candidate as diagnostic
import train_candidate as trainer


def stream_hash(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def inspect(archive_path, output):
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError("Use a new review directory")
    archive_path = Path(archive_path).resolve()
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(entries) > 200 or len(names) != len(set(names)):
            raise ValueError("Unexpected or duplicate archive entries")
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if (path.is_absolute() or ".." in path.parts or "\\" in entry.filename
                    or ":" in entry.filename or path.as_posix() != entry.filename
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("Unsafe archive member")
        if sum(entry.file_size for entry in entries) > 100 * 1024 * 1024:
            raise ValueError("Unexpected archive size")

        def read_json(name):
            if archive.getinfo(name).file_size > 8 * 1024 * 1024:
                raise ValueError("Unexpected report size")
            return json.loads(archive.read(name))

        manifest = read_json("experiment/manifest.json")
        metadata = read_json("experiment/candidate-metadata.json")
        best = read_json("experiment/best-validation.json")
        diagnosis = read_json("diagnostics/diagnosis.json")
        duplicates = read_json("diagnostics/duplicate-candidates.json")
        comparison = read_json("baseline-comparison.json")
        if manifest["labels"] != trainer.LABELS or metadata["labels"] != trainer.LABELS:
            raise ValueError("Class order mismatch")
        manifest_hash = hashlib.sha256(archive.read("experiment/manifest.json")).hexdigest()
        if manifest_hash != metadata["manifest_sha256"] or manifest_hash != diagnosis["source_manifest_sha256"]:
            raise ValueError("Manifest fingerprint mismatch")
        with archive.open("experiment/candidate.pth") as stream:
            checkpoint_hash = stream_hash(stream)
        if checkpoint_hash != metadata["model_sha256"]:
            raise ValueError("Checkpoint fingerprint mismatch")
        source_hashes = read_json("source-hashes.json")
        for name, expected in source_hashes.items():
            if name not in {"train_candidate.py", "diagnose_candidate.py"}:
                raise ValueError("Unexpected embedded source")
            if hashlib.sha256(archive.read("scripts/" + name)).hexdigest() != expected:
                raise ValueError("Embedded source fingerprint mismatch")
        if source_hashes["train_candidate.py"] != metadata["source_sha256"]:
            raise ValueError("Trainer identity differs from model metadata")
        report = diagnostic.validate_report(best, manifest)
        diagnostic.validate_report(metadata["validation"], manifest)
        if best["confusion_matrix"] != metadata["validation"]["confusion_matrix"]:
            raise ValueError("Checkpoint reports disagree")
        if metadata["test_evaluated"] or metadata["activated_in_application"] or diagnosis["test_inference_performed"]:
            raise ValueError("Unexpected test evaluation or activation claim")
        all_rows = {}
        hashes = {}
        for split in ["train", "validation", "test"]:
            rows = manifest["samples"][split]
            hashes[split] = {row["sha256"] for row in rows}
            for row in rows:
                if row["path"] in all_rows:
                    raise ValueError("Repeated manifest path")
                all_rows[row["path"]] = row
        if any(hashes[a] & hashes[b] for a, b in [("train", "validation"), ("train", "test"), ("validation", "test")]):
            raise ValueError("Cross-split byte-identical duplicates")
        if archive.getinfo("diagnostics/validation-predictions.jsonl").file_size > 8 * 1024 * 1024:
            raise ValueError("Unexpected predictions size")
        predictions = [json.loads(line) for line in archive.read("diagnostics/validation-predictions.jsonl").decode().splitlines()]
        rows = manifest["samples"]["validation"]
        if len(rows) != len(predictions):
            raise ValueError("Prediction count mismatch")
        actual, predicted = [], []
        for row, prediction in zip(rows, predictions):
            if any(row[key] != prediction[key] for key in ["path", "sha256"]):
                raise ValueError("Prediction membership or order mismatch")
            if row["label"] != prediction["actual"] or prediction["predicted"] not in trainer.LABELS:
                raise ValueError("Prediction label mismatch")
            confidence = prediction["confidence_uncalibrated"]
            if not math.isfinite(confidence) or not 0 <= confidence <= 1:
                raise ValueError("Invalid prediction confidence")
            correct = prediction["actual"] == prediction["predicted"]
            if prediction["correct"] != correct:
                raise ValueError("Prediction correctness flag mismatch")
            actual.append(row["label_index"])
            predicted.append(trainer.LABELS.index(prediction["predicted"]))
        reproduced = trainer.metrics(actual, predicted)
        if reproduced["confusion_matrix"] != report["confusion_matrix"]:
            raise ValueError("Individual predictions do not reproduce class report")
        summary = diagnostic.summarise(report)
        wrong = [row for row in predictions if not row["correct"]]
        train = diagnosis["clean_training_subset_comparison"]
        summary.update({
            "training_subset": train,
            "training_subset_validation_gap_points": 100 * (train["training_subset_accuracy"] - report["accuracy"]),
            "interpretation": "A substantial generalization gap on the measured subset suggests overfitting; label quality, domain differences and leakage still require investigation.",
            "wrong_predictions": len(wrong),
            "wrong_predictions_at_least_90_percent_confidence": sum(row["confidence_uncalibrated"] >= 0.9 for row in wrong),
            "wrong_predictions_at_least_80_percent_confidence": sum(row["confidence_uncalibrated"] >= 0.8 for row in wrong),
            "additional_correct_needed_for_85_percent": math.ceil(0.85 * len(rows)) - (len(rows) - len(wrong)),
            "best_epoch": best["epoch"],
            "baseline_comparison": comparison,
            "duplicate_audit": {
                "complete": duplicates["complete"], "processed": duplicates["images_processed"],
                "total": duplicates["total_images"], "candidate_pairs": len(duplicates["pairs"]),
                "kinds": dict(Counter(row["kind"] for row in duplicates["pairs"])),
                "splits": dict(Counter(row["a_split"] + "-" + row["b_split"] for row in duplicates["pairs"])),
                "different_label_candidates": sum(all_rows[row["a"]]["label"] != all_rows[row["b"]]["label"] for row in duplicates["pairs"]),
                "meaning": "Perceptual candidates are not confirmed duplicates or evidence of wrong labels. Scan stopped at a cap; no complete clean-split claim is justified."},
            "verification": {"manifest_sha256": manifest_hash, "checkpoint_sha256": checkpoint_hash,
                             "checkpoint_hash_matches": True, "predictions_reproduce_matrix": True,
                             "archived_scripts_executed": False, "checkpoint_deserialized": False,
                             "test_predictions_present": any("test-predictions" in name for name in names)},
            "next_steps": [
                "Retain this original checkpoint and all reports before further experiments.",
                "Finish an audit of cross-split similarity with a stronger verification step; the simple dHash scan saturated its cap. No automatic relabelling or deletion.",
                "Inspect representative validation errors. Predictions alone cannot establish clinical label correctness.",
                "Prioritize generalization experiments: augmentation and regularization, then pretrained architecture comparisons. A longer schedule alone is not the main recommendation after observing the training/validation gap.",
                "Use the same reviewed split and record one major change per experiment. If duplicate grouping changes the split, rerun a baseline on that new split.",
                "Track overall accuracy, macro F1 and class recall including Skin Cancer. Reserve historical test evaluation for the selected candidate and disclose its historical use.",
            ],
        })
        output.mkdir(parents=True, exist_ok=False)
        selected = {"baseline-comparison.json", "source-hashes.json", "class-recall.png", "learning-curve.png"}
        selected.update(name for name in names if name.startswith("diagnostics/") and name.endswith((".json", ".jsonl", ".csv", ".html")))
        selected.update(name for name in names if name.startswith("experiment/") and name.endswith(".json"))
        for name in sorted(selected):
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, target.open("xb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
        # Preserve the whole archive without deserializing or separately activating weights.
        target_archive = output / archive_path.name
        with archive_path.open("rb") as source, target_archive.open("xb") as destination:
            shutil.copyfileobj(source, destination, length=1024 * 1024)
        with archive_path.open("rb") as source:
            original_archive_hash = stream_hash(source)
        with target_archive.open("rb") as source:
            if stream_hash(source) != original_archive_hash:
                raise ValueError("Preserved archive copy differs")
        summary["verification"]["archive_sha256"] = original_archive_hash
        summary["verification"]["preserved_archive_copy_matches"] = True
        trainer.write_json(output / "verified-review.json", summary)
        with (output / "class-recall-and-errors.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=["label", "support", "precision", "recall", "f1", "errors"])
            writer.writeheader()
            writer.writerows(summary["classes_by_error_count"])
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    summary = inspect(args.archive, args.output)
    print(json.dumps({key: summary[key] for key in ["accuracy", "macro_f1", "training_subset_validation_gap_points",
                                                 "wrong_predictions_at_least_90_percent_confidence", "duplicate_audit", "verification"]}, indent=2))


if __name__ == "__main__":
    main()
