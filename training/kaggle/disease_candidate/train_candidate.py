"""Isolated disease-model experiment. Never imports or writes to the live app.

The notebook embeds this source, so uploading the notebook is sufficient.
Training selects checkpoints on validation macro F1; test evaluation is separate.
"""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import sys
import time


LABELS = [
    "Acne", "Actinic Keratosis", "Benign Tumors", "Bullous", "Candidiasis",
    "Drug Eruption", "Eczema", "Infestations/Bites", "Lichen", "Lupus",
    "Moles", "Psoriasis", "Rosacea", "Seborrheic Keratoses", "Skin Cancer",
    "Sun/Sunlight Damage", "Tinea", "Unknown/Normal", "Vascular Tumors",
    "Vasculitis", "Vitiligo", "Warts",
]
FOLDER_LABELS = dict(zip([
    "acne", "actinic_keratosis", "benign_tumors", "bullous", "candidiasis",
    "drugeruption", "eczema", "infestations_bites", "lichen", "lupus",
    "moles", "psoriasis", "rosacea", "seborrh_keratoses", "skincancer",
    "sun_sunlight_damage", "tinea", "unknown_normal", "vascular_tumors",
    "vasculitis", "vitiligo", "warts",
], LABELS))
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
LIMITATIONS = [
    "Only exact file duplicates are grouped; near-duplicates remain possible.",
    "Patient identifiers are unavailable, so patient-independent splitting is unverified.",
    "Conflicting labels are quarantined, not corrected or clinically adjudicated.",
    "The existing test folder is a previously examined historical benchmark, not a new unseen test set.",
    "No prospective clinical, demographic-subgroup, or calibrated-confidence claims.",
]


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def find_dataset(base):
    """Fail closed if multiple datasets or unexpected folders could be selected."""
    base = Path(base).resolve()
    candidates = [base] if (base / "train").is_dir() and (base / "test").is_dir() else []
    if not candidates:
        candidates = sorted({p.parent for p in base.rglob("train")
                             if p.is_dir() and (p.parent / "test").is_dir()})
    if len(candidates) != 1:
        raise ValueError("Attach only the 22-class dataset, or set DATA_ROOT to its train/test parent.")
    return candidates[0].resolve()


def scan_dataset(root):
    from PIL import Image

    samples, corrupt = [], []
    for split in ("train", "test"):
        found = set()
        for folder in sorted((root / split).iterdir()):
            if not folder.is_dir():
                continue
            key = folder.name.strip().lower().replace(" ", "_").replace("-", "_")
            if key not in FOLDER_LABELS:
                raise ValueError(f"Unknown class folder: {folder.name}")
            label = FOLDER_LABELS[key]
            if label in found:
                raise ValueError(f"Multiple folders mapped to {label}")
            found.add(label)
            for path in sorted(folder.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                    continue
                relative = path.relative_to(root).as_posix()
                if not path.resolve().is_relative_to(root):
                    raise ValueError("Dataset contains an image outside its root")
                row = {"path": relative, "split": split, "label": label,
                       "label_index": LABELS.index(label), "sha256": digest(path)}
                try:
                    with Image.open(path) as image:
                        image.verify()
                    with Image.open(path) as image:
                        image.convert("RGB").load()
                except (OSError, ValueError, SyntaxError):
                    corrupt.append({**row, "reason": "unreadable_image"})
                    continue
                samples.append(row)
        if found != set(LABELS):
            raise ValueError(f"Missing class folders in {split}: {sorted(set(LABELS) - found)}")
    return samples, corrupt


def make_splits(samples, seed=42, validation_fraction=0.15):
    """Deduplicate before splitting; keep all original test hashes out of training."""
    if not 0 < validation_fraction < 0.5:
        raise ValueError("Validation fraction must be between zero and 0.5")
    groups = defaultdict(list)
    for row in samples:
        if row["split"] not in {"train", "test"} or row["label"] not in LABELS:
            raise ValueError("Unexpected sample split or label")
        if row["label_index"] != LABELS.index(row["label"]):
            raise ValueError("Sample label index does not match application label order")
        if Path(row["path"]).is_absolute() or ".." in Path(row["path"]).parts:
            raise ValueError("Unsafe sample path")
        groups[row["sha256"]].append(row)
    pools = {"train": [], "test": []}
    quarantine = []
    for _, rows in sorted(groups.items()):
        if len({r["label"] for r in rows}) > 1:
            quarantine.extend({**r, "reason": "conflicting_labels"} for r in rows)
            continue
        # Overlap is quarantined in its entirety, preserving isolation from the
        # original held-out folder, rather than promoting test images into training.
        if len({r["split"] for r in rows}) > 1:
            quarantine.extend({**r, "reason": "original_train_test_overlap"} for r in rows)
            continue
        rows = sorted(rows, key=lambda r: r["path"])
        pools[rows[0]["split"]].append(dict(rows[0]))
        quarantine.extend({**r, "reason": "same_label_exact_duplicate"} for r in rows[1:])
    result = {"train": [], "validation": [], "test": pools["test"]}
    for index, label in enumerate(LABELS):
        rows = sorted((r for r in pools["train"] if r["label"] == label), key=lambda r: r["sha256"])
        if len(rows) < 3:
            raise ValueError(f"Too few independent training images for {label}")
        random.Random(seed + index).shuffle(rows)
        count = max(1, min(len(rows) - 2, round(len(rows) * validation_fraction)))
        result["validation"].extend({**r, "split": "validation"} for r in rows[:count])
        result["train"].extend(rows[count:])
        if not any(r["label"] == label for r in result["test"]):
            raise ValueError(f"No uncontested independent test images for {label}")
    hashes = {split: {r["sha256"] for r in rows} for split, rows in result.items()}
    if any(hashes[a] & hashes[b] for a, b in [("train", "validation"), ("train", "test"), ("validation", "test")]):
        raise AssertionError("Exact duplicate leakage in finalized splits")
    return result, quarantine


def metrics(actual, predicted):
    if not actual or len(actual) != len(predicted):
        raise ValueError("Metrics require nonempty, equally sized prediction arrays")
    matrix = [[0] * len(LABELS) for _ in LABELS]
    for truth, guess in zip(actual, predicted):
        if not 0 <= truth < len(LABELS) or not 0 <= guess < len(LABELS):
            raise ValueError("Prediction index out of range")
        matrix[truth][guess] += 1
    details = []
    for i, label in enumerate(LABELS):
        support, selected, correct = sum(matrix[i]), sum(row[i] for row in matrix), matrix[i][i]
        precision = correct / selected if selected else 0.0
        recall = correct / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        details.append(dict(label=label, support=support, precision=precision, recall=recall, f1=f1))
    return {"images": len(actual), "accuracy": sum(matrix[i][i] for i in range(len(LABELS))) / len(actual),
            "macro_f1": sum(r["f1"] for r in details) / len(LABELS),
            "weighted_f1": sum(r["f1"] * r["support"] for r in details) / len(actual),
            "per_class": details, "confusion_matrix": matrix}


def audit(data_root, output_dir, seed=42):
    root, out = find_dataset(data_root), Path(output_dir).resolve()
    if out == root or out.is_relative_to(root):
        raise ValueError("Experiment output must be outside the source dataset")
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    if manifest_path.exists() or any(out.iterdir()):
        raise FileExistsError("Choose a new empty output directory; previous results will not be overwritten.")
    samples, corrupt = scan_dataset(root)
    splits, quarantine = make_splits(samples, seed)
    manifest = {"dataset_root": str(root), "seed": seed, "validation_fraction": 0.15,
                "labels": LABELS, "samples": splits, "quarantine": quarantine + corrupt}
    write_json(manifest_path, manifest)
    summary = {"dataset_root": str(root), "manifest_sha256": digest(manifest_path),
               "counts": {k: len(v) for k, v in splits.items()},
               "per_class": {k: dict(Counter(r["label"] for r in v)) for k, v in splits.items()},
               "quarantine_reasons": dict(Counter(r["reason"] for r in quarantine + corrupt)),
               "limitations": LIMITATIONS}
    write_json(out / "audit.json", summary)
    print(json.dumps({"stage": "audit_complete", **summary}), flush=True)
    return manifest


class ImageDataset:
    def __init__(self, root, rows, transform):
        self.root, self.rows, self.transform = Path(root), rows, transform

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        from PIL import Image
        row = self.rows[index]
        with Image.open(self.root / row["path"]) as image:
            tensor = self.transform(image.convert("RGB"))
        return tensor, row["label_index"]


def transforms_for_app(training=False):
    from torchvision import transforms as T
    operations = [T.Resize((300, 300))]
    if training:
        operations += [T.RandomHorizontalFlip(), T.RandomRotation(15),
                       T.RandomAffine(0, translate=(0.05, 0.05), scale=(0.9, 1.1)),
                       T.ColorJitter(brightness=0.1, contrast=0.1, saturation=0.05)]
    return T.Compose(operations + [T.ToTensor(), T.Normalize(mean=MEAN, std=STD)])


def make_model(pretrained=False):
    import torch
    from torchvision.models import efficientnet_b3, EfficientNet_B3_Weights
    model = efficientnet_b3(weights=EfficientNet_B3_Weights.IMAGENET1K_V1 if pretrained else None)
    model.classifier[1] = torch.nn.Linear(model.classifier[1].in_features, len(LABELS))
    return model


def seed_worker(worker_id):
    import numpy as np
    import torch
    seed = torch.initial_seed() % (2**32)
    random.seed(seed)
    np.random.seed(seed)


def predict(model, loader, device):
    import torch
    model.eval()
    actual, predicted = [], []
    with torch.inference_mode():
        for images, labels in loader:
            logits = model(images.to(device, non_blocking=True))
            if not torch.isfinite(logits).all():
                raise RuntimeError("Non-finite evaluation output")
            actual.extend(labels.tolist())
            predicted.extend(logits.argmax(1).cpu().tolist())
    return actual, predicted


def loader_for(manifest, split, batch_size, workers=2):
    import torch
    generator = torch.Generator().manual_seed(manifest["seed"])
    return torch.utils.data.DataLoader(
        ImageDataset(manifest["dataset_root"], manifest["samples"][split], transforms_for_app(split == "train")),
        batch_size=batch_size, shuffle=split == "train", num_workers=workers,
        pin_memory=torch.cuda.is_available(), generator=generator,
        worker_init_fn=seed_worker, persistent_workers=workers > 0,
    )


def train(manifest, output_dir, epochs=24, batch_size=16, workers=2):
    import platform
    import numpy as np
    import torch
    import torchvision

    if epochs < 3 or batch_size < 1 or workers < 0:
        raise ValueError("Use at least three epochs, a positive batch size, and nonnegative workers")
    if not torch.cuda.is_available():
        raise RuntimeError("GPU unavailable. Select GPU T4 x2 in Kaggle before training.")
    out = Path(output_dir)
    if (out / "candidate.pth").exists() or (out / "history.json").exists():
        raise FileExistsError("Training already exists; use a new output directory.")
    seed = manifest["seed"]
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    # One T4 is sufficient for B3; two GPUs are not implicitly combined.
    device = torch.device("cuda:0")
    model = make_model(pretrained=True).to(device)
    loaders = {s: loader_for(manifest, s, batch_size, workers) for s in ("train", "validation")}
    counts = Counter(r["label_index"] for r in manifest["samples"]["train"])
    weights = torch.tensor([1 / math.sqrt(counts[i]) for i in range(len(LABELS))], device=device)
    weights /= weights.mean()
    criterion = torch.nn.CrossEntropyLoss(weight=weights, label_smoothing=0.05)
    scaler = torch.amp.GradScaler("cuda")
    history, best, stale, optimizer, scheduler = [], -1.0, 0, None, None
    started = time.monotonic()
    config = {"architecture": "efficientnet_b3", "labels": LABELS, "seed": seed,
              "epochs": epochs, "warmup_epochs": 2, "batch_size": batch_size,
              "workers": workers, "head_lr": 1e-3, "finetune_lr": 3e-5,
              "weight_decay": 1e-4, "label_smoothing": 0.05,
              "early_stopping_patience": 6, "selection_metric": "validation_macro_f1",
              "pretraining": "torchvision IMAGENET1K_V1 (not current application weights)",
              "preprocessing": {"resize": [300, 300], "mean": MEAN, "std": STD},
              "manifest_sha256": digest(out / "manifest.json"), "source_sha256": digest(__file__),
              "python": platform.python_version(), "torch": torch.__version__,
              "torchvision": torchvision.__version__, "cuda": torch.version.cuda,
              "gpu": torch.cuda.get_device_name(0), "gpu_count_available": torch.cuda.device_count(),
              "gpus_used": 1, "limitations": LIMITATIONS}
    write_json(out / "experiment.json", config)
    for epoch in range(epochs):
        warmup = epoch < 2
        if epoch in (0, 2):
            for parameter in model.features.parameters():
                parameter.requires_grad_(not warmup)
            optimizer = torch.optim.AdamW(
                (p for p in model.parameters() if p.requires_grad),
                lr=1e-3 if warmup else 3e-5, weight_decay=1e-4)
            if not warmup:
                scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs - 2, eta_min=1e-6)
                stale = 0
        model.train()
        if warmup:
            model.features.eval()  # Frozen feature extraction must not update batchnorm statistics.
        total_loss, seen = 0.0, 0
        for images, labels in loaders["train"]:
            images, labels = images.to(device, non_blocking=True), labels.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda"):
                loss = criterion(model(images), labels)
            if not torch.isfinite(loss):
                raise RuntimeError("Non-finite training loss; checkpoint was not replaced.")
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            scaler.step(optimizer)
            scaler.update()
            total_loss += loss.item() * labels.size(0)
            seen += labels.size(0)
        actual, predicted = predict(model, loaders["validation"], device)
        report = metrics(actual, predicted)
        record = {"epoch": epoch + 1, "phase": "head_warmup" if warmup else "finetune",
                  "training_loss": total_loss / seen, "validation_accuracy": report["accuracy"],
                  "validation_macro_f1": report["macro_f1"], "lr": optimizer.param_groups[0]["lr"],
                  "elapsed_seconds": round(time.monotonic() - started, 2)}
        history.append(record)
        write_json(out / "history.json", history)
        if report["macro_f1"] > best:
            best, stale = report["macro_f1"], 0
            state = {key: value.detach().cpu() for key, value in model.state_dict().items()}
            temporary = out / "candidate.pth.tmp"
            torch.save(state, temporary)
            temporary.replace(out / "candidate.pth")
            write_json(out / "best-validation.json", {"epoch": epoch + 1, **report})
        elif not warmup:
            stale += 1
        print(json.dumps({"stage": "epoch_complete", **record}), flush=True)
        if scheduler is not None:
            scheduler.step()
        if not warmup and stale >= 6:
            break
    candidate_hash = digest(out / "candidate.pth")
    del model, optimizer, scaler
    torch.cuda.empty_cache()
    # Check strict application-compatible architecture loading using weights_only.
    candidate = make_model().to(device)
    candidate.load_state_dict(torch.load(out / "candidate.pth", map_location="cpu", weights_only=True), strict=True)
    actual, predicted = predict(candidate, loaders["validation"], device)
    final_validation = metrics(actual, predicted)
    saved_validation = json.loads((out / "best-validation.json").read_text(encoding="utf-8"))
    if abs(final_validation["macro_f1"] - saved_validation["macro_f1"]) > 1e-12:
        raise RuntimeError("Saved checkpoint validation does not reproduce selected score")
    write_json(out / "candidate-metadata.json", {**config, "model_sha256": candidate_hash,
               "best_epoch": saved_validation["epoch"], "validation": final_validation,
               "test_evaluated": False, "activated_in_application": False})
    print("Candidate saved and reloaded successfully. Test set remains unused. App models unchanged.", flush=True)


def evaluate_test(output_dir, checkpoint_path):
    """Explicit final evaluation; never used for checkpoint selection or early stopping."""
    import torch
    out = Path(output_dir)
    if (out / "test-report.json").exists():
        raise FileExistsError("Test already evaluated in this experiment; report will not be overwritten.")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    # Fail if the reviewed source dataset changed since audit.
    root = Path(manifest["dataset_root"])
    for row in manifest["samples"]["test"]:
        if digest(root / row["path"]) != row["sha256"]:
            raise RuntimeError("Test data changed since audit")
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    model = make_model().to(device)
    model.load_state_dict(torch.load(checkpoint_path, map_location="cpu", weights_only=True), strict=True)
    actual, predicted = predict(model, loader_for(manifest, "test", 16, 0), device)
    report = {"model_sha256": digest(checkpoint_path), "manifest_sha256": digest(out / "manifest.json"),
              **metrics(actual, predicted), "limitations": LIMITATIONS}
    write_json(out / "test-report.json", report)
    with (out / "test-predictions.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["path", "sha256", "actual_label", "predicted_label"])
        for row, truth, guess in zip(manifest["samples"]["test"], actual, predicted):
            writer.writerow([row["path"], row["sha256"], LABELS[truth], LABELS[guess]])
    print(json.dumps({"stage": "test_complete", "accuracy": report["accuracy"], "macro_f1": report["macro_f1"]}), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["audit", "train", "evaluate-test"], default="audit")
    parser.add_argument("--data-root", default="/kaggle/input")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--checkpoint")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--epochs", type=int, default=24)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.mode == "evaluate-test":
        evaluate_test(args.output_dir, args.checkpoint or Path(args.output_dir) / "candidate.pth")
        return
    manifest = audit(args.data_root, args.output_dir, args.seed)
    if args.mode == "train":
        train(manifest, args.output_dir, args.epochs, args.batch_size, args.workers)


if __name__ == "__main__":
    main()
