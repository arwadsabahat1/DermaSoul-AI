"""Diagnostic association only: never filters or re-scores a reduced benchmark."""
from collections import Counter
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def main():
    inventory = HERE / "runs/b3-suitability-20261201/retrieved-20261201/b3-suitability-review/index.json"
    predictions = HERE / "runs/b3-seed-repeat-20261201/retrieved-20261201/dermasoul-b3-seed-repeat/learning_rate-diagnostics/validation-predictions.jsonl"
    out = HERE / "runs/b3-seed-repeat-20261201/quality-error-overlap-20261201.json"
    if out.exists():
        raise FileExistsError("Preserve diagnostic evidence")
    audit = json.loads(inventory.read_text())
    lookup = {r["path"]: r for r in audit["images"]}
    rows = [json.loads(line) for line in predictions.read_text().splitlines() if line.strip()]
    assert len(rows) == 2021 and len({r["path"] for r in rows}) == 2021
    for row in rows:
        source = lookup[row["path"]]
        assert source["sha256"] == row["sha256"] and source["label"] == row["actual"]
        assert source["split"] == "validation"
        assert row["correct"] == (row["actual"] == row["predicted"])
    cohorts = {}
    for flagged in [False, True]:
        chosen = [r for r in rows if bool(lookup[r["path"]]["flags"]) == flagged]
        correct = sum(r["correct"] for r in chosen)
        cohorts["flagged_review_candidates" if flagged else "unflagged"] = {
            "count": len(chosen), "correct": correct, "errors": len(chosen)-correct,
            "accuracy_diagnostic_only": correct / len(chosen),
            "flags_are_confirmed_defects": False}
    correct = sum(r["correct"] for r in rows)
    assert correct == 1560
    flags = [r for r in audit["images"] if r["flags"]]
    result = {"scope": "Association of outcome-independent numeric flags with existing validation errors; no test evaluation or source changes",
        "inventory_sha256": hashlib.sha256(inventory.read_bytes()).hexdigest(),
        "predictions_sha256": hashlib.sha256(predictions.read_bytes()).hexdigest(),
        "flagged_source_images": len(flags), "flagged_by_split": dict(Counter(r["split"] for r in flags)),
        "full_validation": {"count": len(rows), "correct": correct, "errors": len(rows)-correct,
                            "accuracy": correct/len(rows), "additional_correct_needed_for_80_percent": 57},
        "cohorts_for_error_analysis_only": cohorts,
        "benchmark_filtered": False, "images_removed": 0,
        "causal_improvement_established": False,
        "interpretation": "Numeric quality flags are imperfect review cues; cohort differences cannot establish a cleaning benefit. Never remove hard valid examples because of prediction errors.",
        "recommended_next_experiment": [
            "Review flagged training images using frozen, outcome-independent suitability rules. Preserve valid hard examples and all original files.",
            "Quarantine confirmed duplicates, unreadable/non-photographic content and explicit label text; do not guess clinical relabelling.",
            "Keep the existing validation benchmark intact for the main comparison; report any objective benchmark defects separately with both full and predeclared quality-cohort metrics.",
            "Use the verified 1e-4 B3 policy as control; test a bounded longer schedule or low-LR continuation, selecting by validation macro F1 and tracking skin-cancer recall.",
            "Do not repeatedly tune on the historical test folder; reserve final test assessment until the candidate and policies are locked.",
            "If reliable 80 percent is not reached, obtain better verified labels and independent examples instead of deleting valid difficult cases."
        ]}
    out.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
