"""Isolated B3 experiment: preserve baseline settings and ablate MixUp only.

Training runs on Kaggle GPU. This module never imports the application, installs
packages, evaluates the historical test set, or activates an application model.
"""
from collections import Counter
import json
import math
from pathlib import Path
import random
import time

import train_candidate as baseline


def validate_parameters(epochs, batch_size, workers, alpha, probability):
    if epochs < 3 or batch_size < 1 or workers < 0:
        raise ValueError("Invalid baseline training parameters")
    if not math.isfinite(alpha) or not 0 < alpha <= 1:
        raise ValueError("MixUp alpha must be finite and in (0, 1]")
    if not math.isfinite(probability) or not 0 <= probability <= 1:
        raise ValueError("MixUp probability must be finite and in [0, 1]")


def mixup_decision(generator, alpha, probability, warmup):
    if warmup or generator.random() >= probability:
        return None
    return generator.betavariate(alpha, alpha)


def train(manifest, output_dir, epochs=24, batch_size=16, workers=2,
          mixup_alpha=0.2, mixup_probability=0.5):
    validate_parameters(epochs, batch_size, workers, mixup_alpha, mixup_probability)
    import platform
    import numpy as np
    import torch
    import torchvision

    if not torch.cuda.is_available():
        raise RuntimeError("Run this experiment on a Kaggle GPU")
    out = Path(output_dir)
    if (out / "candidate.pth").exists() or (out / "history.json").exists():
        raise FileExistsError("Experiment already contains training outputs")
    if json.loads((out / "manifest.json").read_text(encoding="utf-8")) != manifest:
        raise ValueError("Training manifest differs from the recorded experiment manifest")
    if manifest["labels"] != baseline.LABELS:
        raise ValueError("Unexpected class order")
    seed = manifest["seed"]
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    device = torch.device("cuda:0")
    model = baseline.make_model(pretrained=True).to(device)
    loaders = {split: baseline.loader_for(manifest, split, batch_size, workers)
               for split in ["train", "validation"]}
    counts = Counter(row["label_index"] for row in manifest["samples"]["train"])
    weights = torch.tensor([1 / math.sqrt(counts[i]) for i in range(len(baseline.LABELS))], device=device)
    weights /= weights.mean()
    criterion = torch.nn.CrossEntropyLoss(weight=weights, label_smoothing=0.05)
    scaler = torch.amp.GradScaler("cuda")
    # Separate generators avoid consuming the baseline's dropout RNG for mixing.
    mix_generator = random.Random(seed + 10000)
    permutation_generator = torch.Generator(device=device).manual_seed(seed + 20000)
    history, best, stale, scheduler = [], -1.0, 0, None
    started = time.monotonic()
    config = {"architecture": "efficientnet_b3", "labels": baseline.LABELS, "seed": seed,
              "epochs": epochs, "warmup_epochs": 2, "batch_size": batch_size, "workers": workers,
              "head_lr": 1e-3, "finetune_lr": 3e-5, "weight_decay": 1e-4,
              "label_smoothing": 0.05, "early_stopping_patience": 6,
              "selection_metric": "validation_macro_f1", "class_weighting": "inverse_square_root",
              "mixup": {"alpha": mixup_alpha, "probability": mixup_probability, "during_warmup": False},
              "single_changed_training_policy": "MixUp after head warmup" if mixup_probability else "Control; MixUp disabled",
              "pretraining": "torchvision IMAGENET1K_V1; fresh initialization, not the overfit baseline checkpoint",
              "preprocessing": {"resize": [300, 300], "mean": baseline.MEAN, "std": baseline.STD},
              "manifest_sha256": baseline.digest(out / "manifest.json"),
              "source_sha256": baseline.digest(__file__),
              "baseline_helpers_sha256": baseline.digest(baseline.__file__),
              "python": platform.python_version(), "torch": torch.__version__,
              "torchvision": torchvision.__version__, "cuda": torch.version.cuda,
              "gpu": torch.cuda.get_device_name(0), "gpus_used": 1,
              "limitations": baseline.LIMITATIONS}
    baseline.write_json(out / "experiment.json", config)
    for epoch in range(epochs):
        warmup = epoch < 2
        if epoch in (0, 2):
            for parameter in model.features.parameters():
                parameter.requires_grad_(not warmup)
            optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),
                                          lr=1e-3 if warmup else 3e-5, weight_decay=1e-4)
            if not warmup:
                scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs - 2, eta_min=1e-6)
                stale = 0
        model.train()
        if warmup:
            model.features.eval()
        total_loss, seen, mixed_batches = 0.0, 0, 0
        for images, labels in loaders["train"]:
            images, labels = images.to(device, non_blocking=True), labels.to(device, non_blocking=True)
            coefficient = mixup_decision(mix_generator, mixup_alpha, mixup_probability, warmup)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda"):
                if coefficient is None:
                    loss = criterion(model(images), labels)
                else:
                    permutation = torch.randperm(len(labels), device=device, generator=permutation_generator)
                    mixed_images = coefficient * images + (1 - coefficient) * images[permutation]
                    logits = model(mixed_images)
                    # Permuting labels preserves class-weight totals within a batch.
                    loss = coefficient * criterion(logits, labels) + (1 - coefficient) * criterion(logits, labels[permutation])
                    mixed_batches += 1
            if not torch.isfinite(loss):
                raise RuntimeError("Non-finite loss; candidate was not replaced")
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            scaler.step(optimizer)
            scaler.update()
            total_loss += loss.item() * len(labels)
            seen += len(labels)
        actual, predicted = baseline.predict(model, loaders["validation"], device)
        report = baseline.metrics(actual, predicted)
        record = {"epoch": epoch + 1, "phase": "head_warmup" if warmup else "finetune",
                  "training_loss": total_loss / seen, "validation_accuracy": report["accuracy"],
                  "validation_macro_f1": report["macro_f1"], "mixed_batches": mixed_batches,
                  "lr": optimizer.param_groups[0]["lr"], "elapsed_seconds": round(time.monotonic() - started, 2)}
        history.append(record)
        baseline.write_json(out / "history.json", history)
        if report["macro_f1"] > best:
            best, stale = report["macro_f1"], 0
            temporary = out / "candidate.pth.tmp"
            torch.save({key: value.detach().cpu() for key, value in model.state_dict().items()}, temporary)
            temporary.replace(out / "candidate.pth")
            baseline.write_json(out / "best-validation.json", {"epoch": epoch + 1, **report})
        elif not warmup:
            stale += 1
        print(json.dumps({"stage": "epoch_complete", **record}), flush=True)
        if scheduler is not None:
            scheduler.step()
        if not warmup and stale >= 6:
            break
    del model, optimizer, scaler
    torch.cuda.empty_cache()
    model = baseline.make_model().to(device)
    model.load_state_dict(torch.load(out / "candidate.pth", map_location="cpu", weights_only=True), strict=True)
    actual, predicted = baseline.predict(model, loaders["validation"], device)
    final_report = baseline.metrics(actual, predicted)
    saved = json.loads((out / "best-validation.json").read_text())
    if final_report["confusion_matrix"] != saved["confusion_matrix"]:
        raise RuntimeError("Selected checkpoint did not reproduce")
    baseline.write_json(out / "candidate-metadata.json", {**config,
                        "model_sha256": baseline.digest(out / "candidate.pth"),
                        "best_epoch": saved["epoch"], "validation": final_report,
                        "test_evaluated": False, "activated_in_application": False})
    print("MixUp experiment complete. Candidate preserved; app unchanged; test set unused.", flush=True)
