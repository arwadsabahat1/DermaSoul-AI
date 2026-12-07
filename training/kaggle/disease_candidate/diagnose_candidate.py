"""Offline validation diagnostics. No training, test inference or app access.

Run on Kaggle beside train_candidate.py with the ORIGINAL experiment folder:
python diagnose_candidate.py --experiment /kaggle/input/OLD_OUTPUT_FOLDER --output /kaggle/working/diagnostics
Add --data-root PATH --scan-images for duplicate candidates, and --predict for GPU validation errors.
All outputs go to a new directory; original dataset, checkpoint and manifest are read-only.
"""
import argparse
from collections import defaultdict
import csv
import hashlib
import html
import io
import json
import math
from pathlib import Path, PurePosixPath
import random

import train_candidate as trainer


def safe_image(root, relative):
    item = PurePosixPath(relative)
    if (not relative or item.is_absolute() or ".." in item.parts or "\\" in relative
            or ":" in relative or item.as_posix() != relative):
        raise ValueError("Unsafe manifest image path")
    path = (Path(root) / relative).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError("Manifest path escapes image root")
    return path


def validate_report(report, manifest):
    matrix = report["confusion_matrix"]
    size = len(trainer.LABELS)
    if len(matrix) != size or any(len(row) != size for row in matrix):
        raise ValueError("Incorrect confusion-matrix dimensions")
    if any(type(value) is not int or value < 0 for row in matrix for value in row):
        raise ValueError("Invalid confusion-matrix counts")
    actual, predicted = [], []
    for truth, row in enumerate(matrix):
        support = sum(r["label_index"] == truth for r in manifest["samples"]["validation"])
        if sum(row) != support:
            raise ValueError("Confusion-matrix support differs from original manifest")
        for guess, count in enumerate(row):
            actual.extend([truth] * count)
            predicted.extend([guess] * count)
    recomputed = trainer.metrics(actual, predicted)
    for key in ["accuracy", "macro_f1", "weighted_f1"]:
        if not math.isfinite(report[key]) or abs(recomputed[key] - report[key]) > 1e-10:
            raise ValueError("Reported metrics do not match confusion matrix")
    return recomputed


def summarise(report):
    matrix = report["confusion_matrix"]
    confusions = [{"actual": trainer.LABELS[a], "predicted": trainer.LABELS[b], "count": count}
                  for a, row in enumerate(matrix) for b, count in enumerate(row) if a != b and count]
    return {"accuracy": report["accuracy"], "macro_f1": report["macro_f1"],
            "images": report["images"],
            "classes_by_lowest_recall": sorted(report["per_class"], key=lambda row: row["recall"]),
            "classes_by_error_count": sorted(
                [{**row, "errors": row["support"] - matrix[i][i]}
                 for i, row in enumerate(report["per_class"])], key=lambda row: -row["errors"]),
            "largest_confusions": sorted(confusions, key=lambda row: -row["count"])[:30],
            "caveat": "Low-support class estimates are uncertain. No label changes are inferred from predictions."}


def image_fingerprints(path):
    from PIL import Image
    with Image.open(path) as source:
        image = source.convert("RGB")
        identity = hashlib.sha256(f"{image.width}x{image.height}:RGB:".encode() + image.tobytes()).hexdigest()
        grey = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        values = list(grey.getdata())
        difference = 0
        for y in range(8):
            for x in range(8):
                difference = (difference << 1) | (values[y * 9 + x] > values[y * 9 + x + 1])
        return identity, difference


def bands(value):
    # Five disjoint bands: any 64-bit hashes within Hamming distance 4
    # share at least one band. Candidates still need an exact distance check.
    return [(index, (value >> offset) & ((1 << width) - 1))
            for index, (offset, width) in enumerate([(0, 13), (13, 13), (26, 13), (39, 13), (52, 12)])]


def duplicate_audit(manifest, root, max_pairs=1000, max_comparisons=2000000):
    decoded, buckets, seen, pairs = defaultdict(list), defaultdict(list), [], []
    comparisons, processed, complete = 0, 0, True
    rows = [{**row, "split": split} for split in ["train", "validation", "test"]
            for row in manifest["samples"][split]]
    for row in rows:
        path = safe_image(root, row["path"])
        if trainer.digest(path) != row["sha256"]:
            raise ValueError("Dataset file differs from original manifest")
        pixel_hash, perceptual_hash = image_fingerprints(path)
        candidates = set(decoded[pixel_hash])
        for band in bands(perceptual_hash):
            candidates.update(buckets[band])
        for index in sorted(candidates):
            prior, old_pixel, old_perceptual = seen[index]
            if prior["split"] == row["split"]:
                continue
            comparisons += 1
            if comparisons > max_comparisons:
                complete = False
                break
            distance = (old_perceptual ^ perceptual_hash).bit_count()
            if pixel_hash == old_pixel or distance <= 4:
                pairs.append({"a": prior["path"], "a_split": prior["split"],
                              "b": row["path"], "b_split": row["split"],
                              "kind": "identical_decoded_pixels" if pixel_hash == old_pixel else "perceptual_candidate_only",
                              "hamming_distance": distance})
                if len(pairs) >= max_pairs:
                    complete = False
                    break
        if not complete:
            break
        index = len(seen)
        seen.append((row, pixel_hash, perceptual_hash))
        decoded[pixel_hash].append(index)
        for band in bands(perceptual_hash):
            buckets[band].append(index)
        processed += 1
    return {"complete": complete, "images_processed": processed, "total_images": len(rows),
            "comparisons": comparisons, "pairs": pairs,
            "limitations": ["dHash candidates require visual review; similarity is not proof of duplication.",
                            "Rotation, crops and other near-duplicates can be missed; patient independence remains unknown.",
                            "Cross-split audit only; no test predictions or test error-driven tuning.",
                            "No automatic deletion, relabelling or changes to splits."]}


def validation_predictions(manifest, root, checkpoint, out):
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("Run --predict on Kaggle GPU, not the local application machine")
    device = torch.device("cuda:0")
    model = trainer.make_model().to(device)
    model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True), strict=True)
    model.eval()
    rows = manifest["samples"]["validation"]
    for row in rows:
        if trainer.digest(safe_image(root, row["path"])) != row["sha256"]:
            raise ValueError("Validation source changed since original audit")
    data = trainer.ImageDataset(root, rows, trainer.transforms_for_app(False))
    loader = torch.utils.data.DataLoader(data, batch_size=16, num_workers=0, shuffle=False)
    records, actual, predicted, validation_loss = [], [], [], 0.0
    with torch.inference_mode():
        for images, labels in loader:
            logits = model(images.to(device))
            if not torch.isfinite(logits).all():
                raise ValueError("Non-finite model output")
            validation_loss += torch.nn.functional.cross_entropy(logits, labels.to(device), reduction="sum").item()
            probability = logits.softmax(1).cpu()
            values, indices = probability.topk(3, dim=1)
            for truth, scores, guesses in zip(labels.tolist(), values.tolist(), indices.tolist()):
                row = rows[len(records)]
                records.append({"path": row["path"], "sha256": row["sha256"],
                                "actual": trainer.LABELS[truth], "predicted": trainer.LABELS[guesses[0]],
                                "confidence_uncalibrated": scores[0], "correct": truth == guesses[0],
                                "top3": [{"label": trainer.LABELS[g], "probability_uncalibrated": p}
                                         for g, p in zip(guesses, scores)]})
                actual.append(truth)
                predicted.append(guesses[0])
        # Same deterministic preprocessing, plain cross-entropy and eval mode.
        # A fixed training subset provides a limited gap diagnostic, not full training accuracy.
        selected = random.Random(manifest["seed"]).sample(
            manifest["samples"]["train"], min(512, len(manifest["samples"]["train"])))
        for row in selected:
            if trainer.digest(safe_image(root, row["path"])) != row["sha256"]:
                raise ValueError("Training-subset source changed since audit")
        clean_loader = torch.utils.data.DataLoader(
            trainer.ImageDataset(root, selected, trainer.transforms_for_app(False)),
            batch_size=16, num_workers=0, shuffle=False)
        train_loss, train_correct = 0.0, 0
        for images, labels in clean_loader:
            logits = model(images.to(device))
            if not torch.isfinite(logits).all():
                raise ValueError("Non-finite model output")
            train_loss += torch.nn.functional.cross_entropy(logits, labels.to(device), reduction="sum").item()
            train_correct += (logits.argmax(1).cpu() == labels).sum().item()
    report = trainer.metrics(actual, predicted)
    with (out / "validation-predictions.jsonl").open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, allow_nan=False) + "\n")
    write_gallery(records, root, out)
    return report, {"training_subset_images": len(selected), "training_subset_accuracy": train_correct / len(selected),
                    "training_subset_plain_cross_entropy": train_loss / len(selected),
                    "validation_plain_cross_entropy": validation_loss / len(rows),
                    "caveat": "Training subset is not stratified; compare losses cautiously. No augmented training-loss comparison."}


def write_gallery(records, root, out):
    from PIL import Image
    import base64
    wrong = sorted((row for row in records if not row["correct"]), key=lambda row: -row["confidence_uncalibrated"])
    # Up to three high-confidence errors per true class; avoid only showing common classes.
    selected, counts = [], defaultdict(int)
    for row in wrong:
        if counts[row["actual"]] < 3:
            counts[row["actual"]] += 1
            selected.append(row)
    cards = []
    for row in selected:
        with Image.open(safe_image(root, row["path"])) as source:
            image = source.convert("RGB")
            image.thumbnail((240, 200))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=80)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        cards.append(f'<article><img alt="Dataset validation image" src="data:image/jpeg;base64,{encoded}">'
                     f'<p>Dataset label: {html.escape(row["actual"])}<br>Prediction: {html.escape(row["predicted"])}'
                     f'<br>Uncalibrated confidence: {row["confidence_uncalibrated"]:.1%}</p>'
                     f'<small>{html.escape(row["path"])}</small></article>')
    (out / "validation-error-gallery.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Validation errors for review</title>'
        '<style>body{font:16px system-ui;max-width:1100px;margin:30px auto}main{display:flex;flex-wrap:wrap;gap:20px}'
        'article{width:300px;overflow-wrap:anywhere}img{max-width:100%}</style>'
        '<h1>Validation errors for review</h1><p>Up to three high-confidence errors per true class. '
        'Confidence is not calibrated. Dataset labels are not clinically verified; predictions do not justify relabelling.</p><main>'
        + "".join(cards) + '</main>', encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--data-root")
    parser.add_argument("--scan-images", action="store_true")
    parser.add_argument("--predict", action="store_true")
    args = parser.parse_args()
    experiment = Path(args.experiment).resolve()
    manifest_path = experiment / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    metadata = json.loads((experiment / "candidate-metadata.json").read_text(encoding="utf-8"))
    expected_preprocessing = {"resize": [300, 300], "mean": trainer.MEAN, "std": trainer.STD}
    if metadata["architecture"] != "efficientnet_b3" or metadata["preprocessing"] != expected_preprocessing:
        raise ValueError("Unsupported model architecture or preprocessing; use the original B3 experiment")
    if manifest["labels"] != trainer.LABELS or metadata["labels"] != trainer.LABELS:
        raise ValueError("Class order differs from reviewed trainer")
    if metadata["manifest_sha256"] != trainer.digest(manifest_path):
        raise ValueError("Manifest differs from selected checkpoint metadata")
    root = Path(args.data_root or manifest["dataset_root"]).resolve()
    out = Path(args.output).resolve()
    if out.is_relative_to(experiment) or out.is_relative_to(root):
        raise ValueError("Diagnostics output must be outside experiment and dataset")
    for split, rows in manifest["samples"].items():
        if split not in {"train", "validation", "test"}:
            raise ValueError("Unexpected split")
        for row in rows:
            safe_image(root, row["path"])
            if (type(row["label_index"]) is not int or not 0 <= row["label_index"] < len(trainer.LABELS)
                    or row["label"] != trainer.LABELS[row["label_index"]]):
                raise ValueError("Manifest label mismatch")
    hashes = [{row["sha256"] for row in manifest["samples"][split]} for split in ["train", "validation", "test"]]
    if any(hashes[a] & hashes[b] for a, b in [(0, 1), (0, 2), (1, 2)]):
        raise ValueError("Original manifest contains cross-split exact duplicates")
    best = json.loads((experiment / "best-validation.json").read_text(encoding="utf-8"))
    report = validate_report(best, manifest)
    validate_report(metadata["validation"], manifest)
    if best["epoch"] != metadata["best_epoch"] or best["confusion_matrix"] != metadata["validation"]["confusion_matrix"]:
        raise ValueError("Selected checkpoint reports disagree")
    out.mkdir(parents=True, exist_ok=False)
    summary = summarise(report)
    summary.update({"test_inference_performed": False, "app_modified": False,
                    "source_manifest_sha256": trainer.digest(manifest_path),
                    "class_report_verified_against_matrix": True,
                    "independent_inference_reproduced": False})
    if args.scan_images:
        trainer.write_json(out / "duplicate-candidates.json", duplicate_audit(manifest, root))
    if args.predict:
        checkpoint = experiment / "candidate.pth"
        if trainer.digest(checkpoint) != metadata["model_sha256"]:
            raise ValueError("Checkpoint differs from selected model metadata")
        reproduced, gap = validation_predictions(manifest, root, checkpoint, out)
        if reproduced["confusion_matrix"] != report["confusion_matrix"]:
            trainer.write_json(out / "nonreproducing-validation.json", reproduced)
            raise ValueError("Validation did not reproduce; inspect environment and preprocessing before experiments")
        summary.update({"independent_inference_reproduced": True, "clean_training_subset_comparison": gap})
    trainer.write_json(out / "diagnosis.json", summary)
    with (out / "class-performance.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["label", "support", "precision", "recall", "f1"])
        writer.writeheader()
        writer.writerows(summary["classes_by_lowest_recall"])
    print(json.dumps({"accuracy": summary["accuracy"], "macro_f1": summary["macro_f1"],
                      "test_inference_performed": False, "output": str(out)}))


if __name__ == "__main__":
    main()
