"""Read recorded Kaggle outputs without executing notebook code or loading models."""
import argparse
import ast
import hashlib
import html
import json
from pathlib import Path


def notebook_evidence(path):
    notebook = json.loads(Path(path).read_text(encoding="utf-8"))
    epochs, audits, embedded, messages = [], [], [], []
    for cell in notebook["cells"]:
        source = "".join(cell.get("source", []))
        if "TRAINER_SOURCE = " in source:
            for node in ast.parse(source).body:
                if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "TRAINER_SOURCE"
                    for target in node.targets
                ):
                    embedded.append(ast.literal_eval(node.value))
        for output in cell.get("outputs", []):
            text = output.get("text", [])
            text = "".join(text) if isinstance(text, list) else text
            for line in text.splitlines():
                try:
                    record = json.loads(line)
                except (ValueError, TypeError):
                    if "Candidate saved and reloaded successfully" in line:
                        messages.append(line)
                    continue
                if isinstance(record, dict) and record.get("stage") == "epoch_complete":
                    epochs.append(record)
                if isinstance(record, dict) and record.get("stage") == "audit_complete":
                    audits.append(record)
    if len(embedded) != 1 or len(audits) != 1 or not epochs:
        raise ValueError("Expected one embedded trainer, one audit and recorded epoch outputs")
    numbers = [row["epoch"] for row in epochs]
    if numbers != list(range(1, len(epochs) + 1)):
        raise ValueError("Epoch outputs are duplicated, missing or out of order")
    return embedded[0], audits[0], epochs, messages


def analyse(path, trainer):
    embedded, audit, epochs, messages = notebook_evidence(path)
    actual_source = Path(trainer).read_text(encoding="utf-8")
    best = max(epochs, key=lambda row: row["validation_macro_f1"])
    n = audit["counts"]["validation"]
    correct = round(best["validation_accuracy"] * n)
    target_correct = __import__("math").ceil(0.85 * n)
    counts = audit["per_class"]["train"]
    window = epochs[-5:]
    return {
        "source_notebook": str(Path(path).resolve()),
        "source_notebook_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "embedded_trainer_matches_local": embedded == actual_source,
        "embedded_trainer_sha256": hashlib.sha256(embedded.encode()).hexdigest(),
        "evidence_type": "recorded notebook logs, not independent inference reproduction",
        "epochs": epochs, "audit": audit, "completion_messages": messages,
        "best_recorded_epoch_by_macro_f1": best,
        "validation_images": n, "correct": correct, "incorrect": n - correct,
        "correct_needed_for_85_percent": target_correct,
        "additional_correct_needed": target_correct - correct,
        "fraction_current_errors_to_correct": (target_correct - correct) / (n - correct),
        "last_five_epoch_accuracy_gain_points": 100 * (
            window[-1]["validation_accuracy"] - window[0]["validation_accuracy"]),
        "class_imbalance_ratio": max(counts.values()) / min(counts.values()),
        "per_class_results_available": False,
        "limitations": [
            "Kaggle session-output API returned 404 for latest and version 1.",
            "No class-level report, individual predictions, checkpoint or source images retrieved.",
            "No class confusions, image-label errors, near-duplicate results or overfitting diagnosis claimed.",
            "Historical test set not evaluated; recorded validation score is not a clinical accuracy claim.",
        ],
        "review_findings": [
            {"finding": "Accuracy improved through the final epoch; a plateau is not established.",
             "status": "observed", "action": "Test a longer schedule as a controlled experiment, not a promised fix."},
            {"finding": "Fine-tuning uses 3e-5 for both pretrained backbone and newly trained classifier.",
             "status": "code verified; performance effect untested",
             "action": "Compare a modest higher rate and separate head/backbone rates, one experiment at a time."},
            {"finding": "All images are stretched to 300x300; validation and app preprocessing agree.",
             "status": "code verified; not a train/app mismatch",
             "action": "Compare aspect-preserving padding; crops can remove a lesion. Requires separate deployment compatibility work if selected."},
            {"finding": "Inverse-square-root class weights and label smoothing 0.05 are enabled.",
             "status": "code verified; accuracy tradeoff unmeasured",
             "action": "Compare weighted vs unweighted loss on the same split; retain macro F1 and serious-class recall alongside accuracy."},
            {"finding": "No per-image validation predictions or clean training accuracy/loss are exported.",
             "status": "code verified",
             "action": "Export validation errors and deterministic training-subset metrics before claiming overfitting or underfitting."},
            {"finding": "Only byte-identical files are deduplicated; no patient identifiers are available.",
             "status": "code verified",
             "action": "Audit decoded-pixel duplicates and perceptual candidates. Do not automatically relabel or delete similar images."},
            {"finding": "Class ordering, normalization, frozen warmup BatchNorm, eval mode and held-out test handling appear consistent.",
             "status": "static review; checkpoint not independently loaded locally",
             "action": "Preserve these controls; no demonstrated catastrophic training bug found."},
        ],
        "experiment_order": [
            "Recover original output folder and run diagnostics; preserve original checkpoint and manifest.",
            "Review duplicate candidates before experiments. If grouping changes splits, establish a new baseline and do not compare scores as the same benchmark.",
            "Same B3/data/seed/augmentation: compare longer 40-epoch schedule against original 24-epoch run; record schedule change.",
            "On the selected schedule, compare fine-tune LR 3e-5 vs 1e-4; stop on non-finite loss. No improvement guaranteed.",
            "Then ablate class weighting; compare accuracy, macro F1 and class-level recall rather than selecting on accuracy alone.",
            "Only then compare aspect-preserving input or another pretrained architecture under an explicit preprocessing contract.",
            "Confirm promising candidates on additional seeds; reserve historical test evaluation for the selected candidate, disclose prior historical use.",
        ],
        "references": ["https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.efficientnet_b3.html",
                       "https://docs.pytorch.org/tutorials/beginner/transfer_learning_tutorial.html"],
    }


def render(result):
    escape = html.escape
    rows = "".join(f"<tr><td>{r['epoch']}</td><td>{r['validation_accuracy']:.2%}</td>"
                   f"<td>{r['validation_macro_f1']:.2%}</td><td>{r['training_loss']:.4f}</td></tr>"
                   for r in result["epochs"])
    curves = []
    for key, color in [("validation_accuracy", "#136a70"), ("validation_macro_f1", "#8d4591")]:
        points = " ".join(f"{50 + 700 * i / max(1, len(result['epochs']) - 1):.1f},"
                          f"{270 - r[key] * 250:.1f}" for i, r in enumerate(result["epochs"]))
        curves.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3"/>')
    findings = "".join(f"<li><strong>{escape(r['finding'])}</strong> {escape(r['action'])} "
                       f"<small>({escape(r['status'])})</small></li>" for r in result["review_findings"])
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Disease-model training review</title><style>body{{max-width:960px;margin:40px auto;padding:0 20px;font:17px/1.6 system-ui;color:#183438;background:#f7faf9}}table{{border-collapse:collapse;width:100%}}td,th{{padding:7px;text-align:left;border-bottom:1px solid #ccd}}li{{margin:14px 0}}svg{{width:100%;height:auto;background:white}}small{{color:#4b5961}}</style>
<h1>Disease-model training review</h1><p>Recorded Kaggle run: 25 November 2026. Review: 28 November 2026.</p>
<p><strong>Best recorded validation accuracy: {result['best_recorded_epoch_by_macro_f1']['validation_accuracy']:.2%}.</strong>
{result['correct']} correct and {result['incorrect']} incorrect out of {result['validation_images']} validation images.
Reaching 85% on these same images needs at least {result['additional_correct_needed']} additional correct predictions.</p>
<p>Learning curve: teal = accuracy; purple = macro F1. Vertical axis 0–100%; horizontal axis epochs 1–24.</p>
<svg viewBox="0 0 800 300" role="img" aria-label="Recorded validation accuracy and macro F1 across 24 epochs"><path d="M50 20V270H760" fill="none" stroke="#657"/><text x="5" y="25">100%</text><text x="15" y="270">0%</text>{''.join(curves)}<text x="45" y="295">1</text><text x="735" y="295">24</text></svg>
<p>Accuracy gained {result['last_five_epoch_accuracy_gain_points']:.2f} percentage points from epoch 20 to 24.
This does not establish a plateau or prove that more epochs will reach 85%.</p><h2>Code findings and next experiments</h2><ul>{findings}</ul>
<h2>Evidence gaps</h2><ul>{''.join('<li>' + escape(s) + '</li>' for s in result['limitations'])}</ul>
<h2>Experiment order</h2><ol>{''.join('<li>' + escape(s) + '</li>' for s in result['experiment_order'])}</ol>
<h2>Recorded epochs</h2><table><tr><th>Epoch</th><th>Validation accuracy</th><th>Macro F1</th><th>Augmented training loss</th></tr>{rows}</table>
<p>Training loss uses class weights and smoothing on augmented images; it is not directly comparable to plain validation accuracy.</p>
<p>Sources: <a href="{result['references'][0]}">Torchvision B3 preprocessing</a>; <a href="{result['references'][1]}">PyTorch transfer learning</a>.
The ImageNet score in those references is not this model's skin-disease accuracy.</p></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notebook", required=True)
    parser.add_argument("--trainer", default=str(Path(__file__).with_name("train_candidate.py")))
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = analyse(args.notebook, args.trainer)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=False)
    (out / "review.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / "review.html").write_text(render(result), encoding="utf-8")
    print(json.dumps({key: result[key] for key in ["embedded_trainer_matches_local", "correct", "incorrect", "additional_correct_needed", "class_imbalance_ratio"]}))


if __name__ == "__main__":
    main()
