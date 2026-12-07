"""Persist a resumable research handoff without modifying application settings."""
from datetime import datetime, timezone
import json
from pathlib import Path

from curate_faceskintype import HERE, RUN, sha, save


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", choices=["QUEUED", "RUNNING", "COMPLETE", "ERROR"], required=True)
    args = parser.parse_args()
    run = HERE / "runs/faceskintype-baseline-20261201"
    verification = json.loads((RUN / "independent-verification.json").read_text())
    resume_path = HERE.parent / "resume-20261201.json"
    resume = json.loads(resume_path.read_text(encoding="utf-8-sig"))
    result_path = run / "verified-results.json"
    progress = {"updated_at_utc": datetime.now(timezone.utc).isoformat(), "status": args.status,
        "job": "arwadsabahat/dermasoul-b1-faceskintype-train-20261201",
        "url": "https://www.kaggle.com/code/arwadsabahat/dermasoul-b1-faceskintype-train-20261201",
        "dataset": "muttaqin1113/faceskintype", "research_only": True,
        "complete_representative_visual_review": True, "reviewed_representatives": 1248,
        "quality_excluded_review_representatives": 363,
        "all_2813_source_files_accounted_once": True,
        "frozen_manifest_sha256": verification["frozen_manifest_sha256"],
        "counts": verification["counts"], "class_counts": verification["class_counts"],
        "checks_passed_before_submission": 25, "submission_source_and_private_t4_verified": True,
        "checkpoint_selection": "validation macro F1, tie lower cross entropy",
        "test_policy": "one attempt after checkpoint lock; no test-driven tuning",
        "clinical_labels_verified": False, "patient_independence_verified": False,
        "local_model_runtime_loaded": False, "application_models_changed": False,
        "source_images_deleted": 0, "result_verification_complete": result_path.exists(),
        "next_action": "Check Kaggle job status; when complete fetch only dermasoul-b1-baseline.zip, safely extract, and run verify_faceskintype_result.py. Do not submit another run or activate app weights."}
    if result_path.exists():
        results = json.loads(result_path.read_text())
        assert results["verified"]
        progress["verified_validation_accuracy"] = results["metrics"]["validation"]["accuracy"]
        progress["verified_test_accuracy"] = results["metrics"]["test"]["accuracy"]
        progress["next_action"] = "Report exploratory verified results and limitations. Keep app weights unchanged; no test-based retuning."
    save(run / "progress.json", progress)
    resume["updated_at_utc"] = progress["updated_at_utc"]
    resume["b1"]["faceskintype_experiment"] = progress
    alternative = resume["b1"]["alternative_dataset_research"]
    alternative.update({"status": "CURATED_SPLITS_FROZEN_GPU_JOB_" + args.status,
        "retraining_started": args.status in {"RUNNING", "COMPLETE"},
        "gpu_job_submitted": True, "full_selected_representative_review_complete": True,
        "highres_target_followup_complete": True,
        "curation_verification": str((RUN / "independent-verification.json").relative_to(HERE.parents[2])),
        "next_step": progress["next_action"]})
    resume["b3"]["quality_error_diagnostics"] = {
        "path": "training/kaggle/runs/b3-seed-repeat-20261201/quality-error-overlap-20261201.json",
        "flagged_validation_images": 63, "correct_on_flagged_images": 60,
        "validation_errors_on_unflagged_images": 458, "total_validation_errors": 461,
        "additional_correct_for_80_percent": 57, "images_removed": 0,
        "blind_removal_not_supported": True}
    resume["next_steps"] = [progress["next_action"],
        "B3: review training-only quality candidates with outcome-independent rules; keep the full validation benchmark, test a bounded schedule change against the 1e-4 control.",
        "No clinical accuracy or guaranteed 80/85-percent claim; no source deletion, clinical relabelling or app-model replacement."]
    save(resume_path, resume)
    print(json.dumps(progress, indent=2))


if __name__ == "__main__":
    main()
