"""Record repeatable error priorities without changing any images or labels."""
from collections import Counter
import csv
import json
from pathlib import Path


def prepare(destination):
    source = Path(__file__).resolve().parents[1] / "runs/mixup-20261129/results/dermasoul-mixup-experiment"
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    predictions = {}
    for name in ("control", "mixup"):
        with (source / (name + "-diagnostics/validation-predictions.jsonl")).open(encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        predictions[name] = {row["path"]: row for row in rows}
        assert len(rows) == len(predictions[name]) == 2021
    assert predictions["control"].keys() == predictions["mixup"].keys()
    persistent = []
    for path, control in predictions["control"].items():
        mixup = predictions["mixup"][path]
        assert control["actual"] == mixup["actual"] and control["sha256"] == mixup["sha256"]
        if not control["correct"] and not mixup["correct"]:
            persistent.append({"path": path, "sha256": control["sha256"], "dataset_label": control["actual"],
                               "control_prediction": control["predicted"], "mixup_prediction": mixup["predicted"],
                               "control_confidence_uncalibrated": control["confidence_uncalibrated"],
                               "mixup_confidence_uncalibrated": mixup["confidence_uncalibrated"],
                               "same_wrong_prediction": control["predicted"] == mixup["predicted"]})
    assert len(persistent) == 513
    persistent.sort(key=lambda row: -max(row["control_confidence_uncalibrated"], row["mixup_confidence_uncalibrated"]))
    with (destination / "persistent-validation-errors.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(persistent[0]))
        writer.writeheader(); writer.writerows(persistent)
    confusion = Counter((row["dataset_label"], row["control_prediction"]) for row in persistent)
    summary = {"validation_images": 2021, "both_models_wrong": 513,
               "same_wrong_prediction": sum(row["same_wrong_prediction"] for row in persistent),
               "persistent_errors_by_dataset_label": dict(Counter(row["dataset_label"] for row in persistent).most_common()),
               "persistent_errors_with_either_uncalibrated_confidence_at_least_0_8": sum(
                   max(row["control_confidence_uncalibrated"], row["mixup_confidence_uncalibrated"]) >= .8 for row in persistent),
               "largest_control_confusions_in_persistent_errors": [
                   {"dataset_label": pair[0], "prediction": pair[1], "images": count} for pair, count in confusion.most_common(12)],
               "images_deleted": 0, "labels_changed": 0, "splits_changed": False,
               "interpretation": "These are review priorities, not established labelling errors. Single images may not contain sufficient diagnostic evidence.",
               "next_experiment_rationale": "Test overfitting controls and gentle training crops separately; preserve architecture, data, inference preprocessing and selection rules."}
    (destination / "error-review.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    prepare(Path(__file__).resolve().parents[1] / "runs/b3-tuning-20261129/error-review")
