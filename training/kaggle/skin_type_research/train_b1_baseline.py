"""Isolated GPU B1 research baseline. No application imports or active weights.

All Torch imports are inside GPU-only operations. Importing this module for
data-integrity tests does not load Torch or any model locally.
"""
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import time

LABELS = ["dry", "normal", "oily"]
MEAN, STD = [.485, .456, .406], [.229, .224, .225]
POLICY = {"architecture": "efficientnet_b1", "pretraining": "IMAGENET1K_V2",
          "seed": 42, "epochs": 30, "warmup_epochs": 3, "batch_size": 16, "workers": 2,
          "head_warmup_lr": .001, "backbone_lr": .0001, "classifier_lr": .0003,
          "minimum_lr": .000001, "weight_decay": .001, "label_smoothing": .05,
          "class_weighting": "inverse square root of training support, mean normalized",
          "augmentation": "square resize to 240; horizontal flip p=0.5; no colour jitter",
          "batchnorm_running_statistics": "frozen in warmup and finetuning",
          "selection": "highest validation macro F1; ties use lower validation cross entropy",
          "early_stopping_patience": 8, "gpus_used": 1, "test_evaluations": 1,
          "input_resize": [240, 240], "mean": MEAN, "std": STD,
          "mixed_precision": False,
          "precision_note": "Full float32 GPU training; retain strict non-finite checks after the original FP16 finetuning failure.",
          "labels": LABELS, "application_activation": False}


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def verify_inputs(manifest, root, expected_hash, manifest_path, *, expected_counts=None):
    """Verify frozen membership and every selected original image before GPU use."""
    root = Path(root).resolve()
    if digest(manifest_path) != expected_hash or manifest["status"] != "FROZEN_RESEARCH_SPLIT":
        raise ValueError("Frozen split changed or is not frozen")
    if manifest["labels"] != LABELS or manifest["seed"] != POLICY["seed"]:
        raise ValueError("Label order or seed changed")
    if expected_counts is None:
        expected_counts = {"train": 450, "validation": 56, "test": 56}
    if (set(expected_counts) != {"train", "validation", "test"}
            or any(type(value) is not int or value < 1 for value in expected_counts.values())):
        raise ValueError("Expected counts must explicitly bind all three partitions")
    if set(manifest["partitions"]) != set(expected_counts):
        raise ValueError("Unexpected partitions")
    paths, hashes, groups, aliases = set(), set(), set(), set()
    verified = 0
    for partition, rows in manifest["partitions"].items():
        if len(rows) != expected_counts[partition]:
            raise ValueError("Frozen partition count changed")
        for candidate in rows:
            row = candidate["representative"]
            if row["label_index"] not in range(3) or LABELS[row["label_index"]] != row["label"]:
                raise ValueError("Invalid label mapping")
            path = (root / row["path"]).resolve()
            if not path.is_relative_to(root) or path == root:
                raise ValueError("Image path leaves the dataset")
            if row["path"] in paths or row["sha256"] in hashes or candidate["group_id"] in groups:
                raise ValueError("Repeated path, exact photo or source group")
            if row["path"] not in candidate["member_paths"]:
                raise ValueError("Representative is outside its source group")
            if any(alias in aliases for alias in candidate["member_paths"]):
                raise ValueError("Related source group appears twice")
            paths.add(row["path"]); hashes.add(row["sha256"]); groups.add(candidate["group_id"])
            aliases.update(candidate["member_paths"])
            if digest(path) != row["sha256"]:
                raise ValueError("Source photo changed since audit")
            verified += 1
    if any(Counter(c["representative"]["label"] for c in rows)[label] == 0
           for rows in manifest["partitions"].values() for label in LABELS):
        raise ValueError("Missing class in a partition")
    return {"selected_images_hash_verified": verified, "counts": expected_counts,
            "labels": LABELS, "manifest_sha256": expected_hash,
            "test_predictions_performed": False}


def classification_metrics(actual, predicted):
    if len(actual) != len(predicted) or not actual:
        raise ValueError("Metrics need nonempty matching prediction arrays")
    matrix = [[0] * 3 for _ in LABELS]
    for truth, guess in zip(actual, predicted, strict=True):
        if truth not in range(3) or guess not in range(3):
            raise ValueError("Unexpected class index")
        matrix[truth][guess] += 1
    per_class = {}
    for i, label in enumerate(LABELS):
        tp = matrix[i][i]
        support = sum(matrix[i])
        predicted_count = sum(row[i] for row in matrix)
        precision = tp / predicted_count if predicted_count else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1, "support": support}
    correct = sum(matrix[i][i] for i in range(3))
    return {"count": len(actual), "correct": correct, "accuracy": correct / len(actual),
            "macro_f1": sum(row["f1"] for row in per_class.values()) / 3,
            "balanced_accuracy": sum(row["recall"] for row in per_class.values()) / 3,
            "confusion_matrix_rows_actual_columns_predicted": matrix,
            "class_order": LABELS, "per_class": per_class}


def wilson_interval(correct, count):
    if count < 1 or correct < 0 or correct > count:
        raise ValueError("Invalid binomial counts")
    z = 1.959963984540054
    p = correct / count
    denominator = 1 + z * z / count
    center = (p + z * z / (2 * count)) / denominator
    half = z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / denominator
    return [max(0., center - half), min(1., center + half)]


def transform_for(training=False):
    from torchvision import transforms as T
    operations = [T.Resize((240, 240))]
    if training:
        operations.append(T.RandomHorizontalFlip(p=.5))
    return T.Compose(operations + [T.ToTensor(), T.Normalize(MEAN, STD)])


class ImageRows:
    def __init__(self, root, candidates, training=False):
        self.root, self.rows = Path(root), candidates
        self.transform = transform_for(training)

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        from PIL import Image
        row = self.rows[index]["representative"]
        with Image.open(self.root / row["path"]) as original:
            if original.width * original.height > 20_000_000:
                raise ValueError("Unexpected source image size")
            # The application resizes RGB input without ImageNet center-crop.
            image = original.convert("RGB")
            return self.transform(image), row["label_index"]


def seed_worker(_):
    import numpy as np
    import torch
    seed = torch.initial_seed() % 2**32
    random.seed(seed); np.random.seed(seed)


def loader(root, rows, training=False, workers=None):
    import torch
    if workers is None:
        workers = POLICY["workers"]
    return torch.utils.data.DataLoader(
        ImageRows(root, rows, training), batch_size=POLICY["batch_size"], shuffle=training,
        num_workers=workers, pin_memory=True, worker_init_fn=seed_worker,
        generator=torch.Generator().manual_seed(POLICY["seed"]),
        persistent_workers=workers > 0)


def make_model(pretrained=False):
    import torch
    from torchvision.models import EfficientNet_B1_Weights, efficientnet_b1
    model = efficientnet_b1(weights=EfficientNet_B1_Weights.IMAGENET1K_V2 if pretrained else None)
    model.classifier[1] = torch.nn.Linear(model.classifier[1].in_features, 3)
    return model


def training_phase(model, warmup):
    import torch
    for parameter in model.features.parameters():
        parameter.requires_grad_(not warmup)
    model.train()
    if warmup:
        model.features.eval()
    # Small data: do not overwrite pretrained batchnorm running statistics.
    for module in model.modules():
        if isinstance(module, torch.nn.modules.batchnorm._BatchNorm):
            module.eval()


def save_weights(model, path):
    import torch
    temporary = Path(str(path) + ".tmp")
    torch.save({name: value.detach().cpu().clone() for name, value in model.state_dict().items()}, temporary)
    temporary.replace(path)


def predict(model, batches):
    import torch
    import torch.nn.functional as F
    model.eval()
    actual, predicted, probabilities = [], [], []
    loss_sum = 0.0
    with torch.inference_mode():
        for images, labels in batches:
            logits = model(images.to("cuda:0", non_blocking=True))  # FP32 evaluation
            if not torch.isfinite(logits).all():
                raise RuntimeError("Non-finite evaluation logits")
            loss_sum += F.cross_entropy(logits, labels.to("cuda:0"), reduction="sum").item()
            actual.extend(labels.tolist())
            predicted.extend(logits.argmax(1).cpu().tolist())
            probabilities.extend(logits.softmax(1).cpu().tolist())
    report = classification_metrics(actual, predicted)
    report["cross_entropy"] = loss_sum / len(actual)
    return report, actual, predicted, probabilities


def write_predictions(path, rows, actual, guesses, probabilities):
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["path", "sha256", "source_group", "actual_label", "predicted_label", "correct",
                         "probability_dry", "probability_normal", "probability_oily"])
        for candidate, truth, guess, scores in zip(rows, actual, guesses, probabilities, strict=True):
            row = candidate["representative"]
            if truth != row["label_index"] or len(scores) != 3:
                raise ValueError("Prediction order or labels changed")
            writer.writerow([row["path"], row["sha256"], candidate["group_id"], LABELS[truth], LABELS[guess], truth == guess, *scores])


def gpu_preflight(out):
    """Synthetic engineering check, never reported as dataset model accuracy."""
    import gc
    import torch
    from PIL import Image
    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle GPU is required; local model loading is prohibited")
    model = make_model(False).to("cuda:0")
    probe = transform_for(False)(Image.new("RGB", (640, 640), (140, 105, 85)))
    manual = torch.tensor([(140 / 255 - MEAN[0]) / STD[0],
                           (105 / 255 - MEAN[1]) / STD[1], (85 / 255 - MEAN[2]) / STD[2]])
    if tuple(probe.shape) != (3, 240, 240) or not torch.allclose(probe[:, 120, 120], manual):
        raise RuntimeError("App preprocessing contract failed")
    images = probe.unsqueeze(0).repeat(2, 1, 1, 1).to("cuda:0")
    labels = torch.tensor([0, 2], device="cuda:0")
    bn = {n: b.clone() for n, b in model.named_buffers() if "running_" in n or "num_batches_tracked" in n}
    for warmup in (True, False):
        training_phase(model, warmup)
        optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=.001)
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", enabled=POLICY["mixed_precision"]):
            if torch.is_autocast_enabled("cuda"):
                raise RuntimeError("B1 recovery requires full float32 precision")
            loss = torch.nn.functional.cross_entropy(model(images), labels)
        if not torch.isfinite(loss):
            raise RuntimeError("Preflight loss is non-finite")
        scaler = torch.amp.GradScaler("cuda", enabled=POLICY["mixed_precision"])
        scaler.scale(loss).backward()
        if warmup and any(p.grad is not None for p in model.features.parameters()):
            raise RuntimeError("Warmup updated frozen backbone")
        if not warmup and not any(p.grad is not None for p in model.features.parameters()):
            raise RuntimeError("Finetuning has no backbone gradients")
        scaler.unscale_(optimizer)
        if not all(torch.isfinite(p.grad).all() for p in model.parameters() if p.grad is not None):
            raise RuntimeError("Preflight gradients are not finite")
        scaler.step(optimizer); scaler.update()
    if any(not torch.equal(value, dict(model.named_buffers())[name]) for name, value in bn.items()):
        raise RuntimeError("Frozen batchnorm statistics changed")
    path = out / "synthetic-preflight.pth"
    save_weights(model, path)
    from torchvision.models import efficientnet_b1
    reloaded = efficientnet_b1(weights=None, num_classes=3).to("cuda:0")
    reloaded.load_state_dict(torch.load(path, weights_only=True, map_location="cpu"), strict=True)
    model.eval(); reloaded.eval()
    with torch.inference_mode():
        if not torch.allclose(model(images), reloaded(images), atol=1e-6, rtol=1e-5):
            raise RuntimeError("Strict app-compatible checkpoint reload failed")
    # Only this generated probe file is removed. No dataset or app paths touched.
    path.unlink()
    write_json(out / "gpu-preflight.json", {"passed": True, "synthetic_only": True,
               "preprocessing_shape_and_normalization_verified": True,
               "warmup_and_finetuning_gradients_verified": True, "batchnorm_statistics_frozen": True,
               "strict_app_architecture_reload_verified": True, "dataset_accuracy_measured": False,
               "mixed_precision": POLICY["mixed_precision"], "full_precision_recovery_verified": True})
    del model, reloaded, optimizer, scaler, images, labels, probe, bn, loss
    gc.collect(); torch.cuda.empty_cache()


def train(manifest, root, out, package=lambda stage: None):
    import gc
    import platform
    import numpy as np
    import torch
    import torchvision
    if not torch.cuda.is_available():
        raise RuntimeError("Private Kaggle GPU required; never train locally")
    if (out / "candidate.pth").exists() or (out / "history.json").exists():
        raise FileExistsError("Use a new experiment output directory")
    random.seed(POLICY["seed"]); np.random.seed(POLICY["seed"])
    torch.manual_seed(POLICY["seed"]); torch.cuda.manual_seed_all(POLICY["seed"])
    torch.set_num_threads(2)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    # Synthetic preflight consumes no selected dataset images or labels.
    gpu_preflight(out)
    torch.manual_seed(POLICY["seed"]); torch.cuda.manual_seed_all(POLICY["seed"])
    model = make_model(True).to("cuda:0")
    config = {**POLICY, "python": platform.python_version(), "torch": torch.__version__,
              "torchvision": torchvision.__version__, "cuda": torch.version.cuda,
              "gpu": torch.cuda.get_device_name(0), "gpu_count_available": torch.cuda.device_count(),
              "source_sha256": digest(__file__), "manifest_sha256": digest(out / "frozen-manifest.json"),
              "limitations": manifest["limitations"]}
    write_json(out / "experiment.json", config)
    training = loader(root, manifest["partitions"]["train"], training=True)
    validation = loader(root, manifest["partitions"]["validation"])
    counts = Counter(c["representative"]["label_index"] for c in manifest["partitions"]["train"])
    weights = torch.tensor([1 / math.sqrt(counts[i]) for i in range(3)], device="cuda:0")
    weights /= weights.mean()
    criterion = torch.nn.CrossEntropyLoss(weight=weights, label_smoothing=POLICY["label_smoothing"])
    scaler = torch.amp.GradScaler("cuda", enabled=POLICY["mixed_precision"])
    best_key, stale, history, scheduler = (-1.0, -float("inf")), 0, [], None
    started = time.monotonic()
    for epoch in range(POLICY["epochs"]):
        warmup = epoch < POLICY["warmup_epochs"]
        training_phase(model, warmup)
        if epoch == 0:
            optimizer = torch.optim.AdamW(model.classifier.parameters(), lr=POLICY["head_warmup_lr"], weight_decay=POLICY["weight_decay"])
        elif epoch == POLICY["warmup_epochs"]:
            optimizer = torch.optim.AdamW([
                {"params": model.features.parameters(), "lr": POLICY["backbone_lr"]},
                {"params": model.classifier.parameters(), "lr": POLICY["classifier_lr"]}], weight_decay=POLICY["weight_decay"])
            scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,
                T_max=POLICY["epochs"] - POLICY["warmup_epochs"], eta_min=POLICY["minimum_lr"])
            stale = 0
        total_loss, seen = 0.0, 0
        for images, labels in training:
            images, labels = images.to("cuda:0", non_blocking=True), labels.to("cuda:0", non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", enabled=POLICY["mixed_precision"]):
                loss = criterion(model(images), labels)
            if not torch.isfinite(loss):
                raise RuntimeError("Non-finite training loss")
            scaler.scale(loss).backward(); scaler.unscale_(optimizer)
            norm = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0, error_if_nonfinite=True)
            scaler.step(optimizer); scaler.update()
            total_loss += loss.item() * labels.size(0); seen += labels.size(0)
        report, _, _, _ = predict(model, validation)
        key = (report["macro_f1"], -report["cross_entropy"])
        improved = key > best_key
        record = {"epoch": epoch + 1, "phase": "head_warmup" if warmup else "finetune",
                  "training_loss": total_loss / seen, "validation_accuracy": report["accuracy"],
                  "validation_macro_f1": report["macro_f1"], "validation_cross_entropy": report["cross_entropy"],
                  "lr": [group["lr"] for group in optimizer.param_groups], "checkpoint_improved": improved,
                  "elapsed_seconds": round(time.monotonic() - started, 2)}
        if improved:
            best_key, stale = key, 0
            save_weights(model, out / "candidate.pth")
            write_json(out / "best-validation.json", {"epoch": epoch + 1, **report})
        elif not warmup:
            stale += 1
        history.append(record); write_json(out / "history.json", history)
        print(json.dumps({"stage": "epoch_complete", **record}), flush=True)
        if improved or (epoch + 1) % 5 == 0:
            package("training_checkpoint_preserved")
        if scheduler is not None:
            scheduler.step()
        if not warmup and stale >= POLICY["early_stopping_patience"]:
            break
    # Lock selection before constructing a loader for test images.
    selected_hash = digest(out / "candidate.pth")
    selected_report = json.loads((out / "best-validation.json").read_text())
    write_json(out / "final-selection.json", {"model_sha256": selected_hash,
               "selected_epoch": selected_report["epoch"], "validation": selected_report,
               "test_evaluated": False, "selection_locked_before_test": True})
    del model, optimizer, scaler, training, loss, images, labels
    gc.collect(); torch.cuda.empty_cache()
    from torchvision.models import efficientnet_b1
    candidate = efficientnet_b1(weights=None, num_classes=3).to("cuda:0")
    candidate.load_state_dict(torch.load(out / "candidate.pth", weights_only=True, map_location="cpu"), strict=True)
    val_report, actual, guesses, probabilities = predict(candidate, validation)
    if abs(val_report["macro_f1"] - selected_report["macro_f1"]) > 1e-12 or val_report["confusion_matrix_rows_actual_columns_predicted"] != selected_report["confusion_matrix_rows_actual_columns_predicted"]:
        raise RuntimeError("Reloaded checkpoint does not reproduce selected validation result")
    write_json(out / "validation-report.json", val_report)
    write_predictions(out / "validation-predictions.csv", manifest["partitions"]["validation"], actual, guesses, probabilities)
    train_report, actual, guesses, probabilities = predict(candidate, loader(root, manifest["partitions"]["train"], workers=0))
    write_json(out / "training-set-report.json", train_report)
    write_predictions(out / "training-set-predictions.csv", manifest["partitions"]["train"], actual, guesses, probabilities)
    # One held-out evaluation. No tuning, retries or reselection from its score.
    test_path = out / "test-report.json"
    test_marker = out / "test-evaluation-started.json"
    if test_path.exists() or test_marker.exists():
        raise FileExistsError("Held-out test has already been evaluated")
    write_json(test_marker, {"checkpoint_sha256": selected_hash, "attempt": 1,
                            "selection_locked_before_test": True,
                            "note": "No automatic retry or reselection, including after an interrupted test attempt."})
    test_report, actual, guesses, probabilities = predict(candidate, loader(root, manifest["partitions"]["test"], workers=0))
    test_report["accuracy_95pct_wilson_interval_exploratory"] = wilson_interval(test_report["correct"], test_report["count"])
    test_report["interval_limitation"] = "Binomial interval does not account for unknown patient/source dependence or unverified labels."
    test_report["test_evaluations"] = 1
    write_json(test_path, test_report)
    write_predictions(out / "test-predictions.csv", manifest["partitions"]["test"], actual, guesses, probabilities)
    if digest(out / "candidate.pth") != selected_hash:
        raise RuntimeError("Checkpoint changed after selection")
    majority = max(range(3), key=lambda i: counts[i])
    majority_accuracy = sum(c["representative"]["label_index"] == majority for c in manifest["partitions"]["test"]) / len(manifest["partitions"]["test"])
    write_json(out / "candidate-metadata.json", {**config, "model_sha256": selected_hash,
               "best_epoch": selected_report["epoch"], "epochs_completed": len(history),
               "validation": val_report, "test": test_report, "training_set": train_report,
               "majority_training_class_test_baseline": {"label": LABELS[majority], "accuracy": majority_accuracy},
               "strict_app_architecture_reload_passed": True,
               "current_application_model_accuracy_measured": False,
               "activated_in_application": False, "clinical_accuracy_established": False,
               "accuracy_target": .85, "target_guaranteed": False,
               "duration_seconds": round(time.monotonic() - started, 2)})
    print(json.dumps({"stage": "complete", "validation_accuracy": val_report["accuracy"],
          "test_accuracy": test_report["accuracy"], "test_macro_f1": test_report["macro_f1"],
          "test_count": test_report["count"], "activated_in_application": False}), flush=True)
