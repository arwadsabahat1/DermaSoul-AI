"""Controlled EfficientNet-B3 training ablations; never import the application."""
from collections import Counter
from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
import random
import time

import train_candidate as baseline


@dataclass(frozen=True)
class Policy:
    finetune_lr: float = 3e-5
    weight_decay: float = 1e-4
    dropout: float = .3
    training_crop: bool = False

    def validate(self):
        for name, lower, upper in (("finetune_lr", 1e-6, 1e-3),
                                   ("weight_decay", 0, .1), ("dropout", 0, .7)):
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value) or not lower <= value <= upper:
                raise ValueError("Invalid " + name)
        if type(self.training_crop) is not bool:
            raise ValueError("training_crop must be boolean")
        return self


def trials():
    control = Policy()
    return [("learning_rate", replace(control, finetune_lr=1e-4)),
            ("weight_decay", replace(control, weight_decay=1e-3)),
            ("dropout", replace(control, dropout=.5)),
            ("gentle_crop", replace(control, training_crop=True))]


def make_model(policy, pretrained=False):
    model = baseline.make_model(pretrained)
    # Dropout has no state-dict parameters; preserve the B3 architecture and head.
    model.classifier[0].p = policy.dropout
    return model


def training_transforms(policy):
    if not policy.training_crop:
        return baseline.transforms_for_app(True)
    from torchvision import transforms as T
    # Only the initial training resize changes. Evaluation always retains the
    # app's deterministic 300x300 resize and original normalization.
    return T.Compose([T.RandomResizedCrop(300, scale=(.85, 1.0), ratio=(.9, 1.1)),
                      T.RandomHorizontalFlip(), T.RandomRotation(15),
                      T.RandomAffine(0, translate=(.05, .05), scale=(.9, 1.1)),
                      T.ColorJitter(brightness=.1, contrast=.1, saturation=.05),
                      T.ToTensor(), T.Normalize(mean=baseline.MEAN, std=baseline.STD)])


def train_loader(manifest, policy, batch_size, workers):
    if not policy.training_crop:
        return baseline.loader_for(manifest, "train", batch_size, workers)
    import torch
    return torch.utils.data.DataLoader(
        baseline.ImageDataset(manifest["dataset_root"], manifest["samples"]["train"], training_transforms(policy)),
        batch_size=batch_size, shuffle=True, num_workers=workers, pin_memory=True,
        generator=torch.Generator().manual_seed(manifest["seed"]),
        worker_init_fn=baseline.seed_worker, persistent_workers=workers > 0)


def train(manifest, output_dir, policy=Policy(), epochs=24, batch_size=16, workers=2, on_epoch=None):
    policy.validate()
    if epochs < 3 or batch_size < 1 or workers < 0:
        raise ValueError("Invalid training parameters")
    out = Path(output_dir)
    if (out / "candidate.pth").exists() or (out / "history.json").exists():
        raise FileExistsError("Choose a new trial directory")
    if json.loads((out / "manifest.json").read_text()) != manifest:
        raise ValueError("Recorded manifest differs from training input")
    if manifest["labels"] != baseline.LABELS:
        raise ValueError("Disease label order changed")
    import platform
    import numpy as np
    import torch
    import torchvision
    if not torch.cuda.is_available():
        raise RuntimeError("This training runs only on a Kaggle GPU")
    seed = manifest["seed"]
    random.seed(seed); np.random.seed(seed)
    torch.manual_seed(seed); torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    device = torch.device("cuda:0")
    model = make_model(policy, pretrained=True).to(device)
    loaders = {"train": train_loader(manifest, policy, batch_size, workers),
               "validation": baseline.loader_for(manifest, "validation", batch_size, workers)}
    counts = Counter(row["label_index"] for row in manifest["samples"]["train"])
    weights = torch.tensor([1 / math.sqrt(counts[i]) for i in range(len(baseline.LABELS))], device=device)
    weights /= weights.mean()
    criterion = torch.nn.CrossEntropyLoss(weight=weights, label_smoothing=.05)
    scaler = torch.amp.GradScaler("cuda")
    history, best, stale, scheduler = [], -1.0, 0, None
    started = time.monotonic()
    config = {"architecture": "efficientnet_b3", "labels": baseline.LABELS, "seed": seed,
              "epochs": epochs, "warmup_epochs": 2, "batch_size": batch_size, "workers": workers,
              "head_lr": 1e-3, **asdict(policy), "label_smoothing": .05,
              "early_stopping_patience": 6, "selection_metric": "validation_macro_f1",
              "class_weighting": "inverse_square_root", "mixup_enabled": False,
              "pretraining": "torchvision IMAGENET1K_V1; fresh initialization",
              "preprocessing": {"resize": [300, 300], "mean": baseline.MEAN, "std": baseline.STD},
              "training_crop_parameters": {"scale": [.85, 1.0], "ratio": [.9, 1.1]} if policy.training_crop else None,
              "manifest_sha256": baseline.digest(out / "manifest.json"),
              "source_sha256": baseline.digest(__file__), "baseline_helpers_sha256": baseline.digest(baseline.__file__),
              "python": platform.python_version(), "torch": torch.__version__, "torchvision": torchvision.__version__,
              "cuda": torch.version.cuda, "gpu": torch.cuda.get_device_name(0), "gpus_used": 1,
              "limitations": manifest.get("grouping_limitations", []) + baseline.LIMITATIONS}
    baseline.write_json(out / "experiment.json", config)
    for epoch in range(epochs):
        warmup = epoch < 2
        if epoch in (0, 2):
            for parameter in model.features.parameters():
                parameter.requires_grad_(not warmup)
            optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),
                                          lr=1e-3 if warmup else policy.finetune_lr, weight_decay=policy.weight_decay)
            if not warmup:
                scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs - 2, eta_min=1e-6)
                stale = 0
        model.train()
        if warmup:
            model.features.eval()
        total_loss, seen = 0.0, 0
        for images, labels in loaders["train"]:
            images, labels = images.to(device, non_blocking=True), labels.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda"):
                loss = criterion(model(images), labels)
            if not torch.isfinite(loss):
                raise RuntimeError("Non-finite training loss")
            scaler.scale(loss).backward(); scaler.unscale_(optimizer)
            # GradScaler handles transient FP16 overflow by skipping a step and
            # reducing its scale, matching the original baseline implementation.
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            scaler.step(optimizer); scaler.update()
            total_loss += loss.item() * labels.size(0)
            seen += labels.size(0)
        actual, predicted = baseline.predict(model, loaders["validation"], device)
        report = baseline.metrics(actual, predicted)
        record = {"epoch": epoch + 1, "phase": "head_warmup" if warmup else "finetune",
                  "training_loss": total_loss / seen, "validation_accuracy": report["accuracy"],
                  "validation_macro_f1": report["macro_f1"], "lr": optimizer.param_groups[0]["lr"],
                  "elapsed_seconds": round(time.monotonic() - started, 2)}
        history.append(record); baseline.write_json(out / "history.json", history)
        if report["macro_f1"] > best:
            best, stale = report["macro_f1"], 0
            temporary = out / "candidate.pth.tmp"
            torch.save({key: value.detach().cpu() for key, value in model.state_dict().items()}, temporary)
            temporary.replace(out / "candidate.pth")
            baseline.write_json(out / "best-validation.json", {"epoch": epoch + 1, **report})
        elif not warmup:
            stale += 1
        print(json.dumps({"stage": "epoch_complete", **record}), flush=True)
        if on_epoch:
            on_epoch(epoch + 1)
        if scheduler is not None:
            scheduler.step()
        if not warmup and stale >= 6:
            break
    del model, optimizer, scaler, loss, images, labels
    torch.cuda.empty_cache()
    model = make_model(policy).to(device)
    model.load_state_dict(torch.load(out / "candidate.pth", map_location="cpu", weights_only=True), strict=True)
    actual, predicted = baseline.predict(model, loaders["validation"], device)
    final_report = baseline.metrics(actual, predicted)
    saved = json.loads((out / "best-validation.json").read_text())
    if final_report["confusion_matrix"] != saved["confusion_matrix"]:
        raise RuntimeError("Selected checkpoint predictions did not reproduce")
    baseline.write_json(out / "candidate-metadata.json", {**config, "model_sha256": baseline.digest(out / "candidate.pth"),
                        "best_epoch": saved["epoch"], "validation": final_report,
                        "test_evaluated": False, "activated_in_application": False})
    print("B3 trial complete; saved checkpoint verified; app model unchanged.", flush=True)
