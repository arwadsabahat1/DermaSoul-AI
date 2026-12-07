"""Remove only sealed, reviewed training defects; evaluation membership is immutable."""
from collections import Counter
import copy
import hashlib
import json

from build_training_quality_export import BASE, RUN, sha


def signature(rows):
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def clean_manifest(original, reviewed_rows, review, links):
    assert review["all_selected_images_reviewed"] and review["reviewed_training_images"] == len(reviewed_rows)
    lookup = {r["path"]:r for r in original["samples"]["train"]}
    quarantined = {}
    for decision in review["exclusions"]:
        row = lookup[decision["path"]]
        assert row["sha256"] == decision["sha256"]
        quarantined[row["path"]] = {"path":row["path"],"sha256":row["sha256"],"reason":decision["reason"],"review_number":decision["review_number"]}
    for pair in links["decisions"]:
        if not pair["strict_photo_composition_match"]:
            continue
        a,b = (reviewed_rows[pair[k]] for k in ["a","b"])
        assert a["split"] == b["split"] == "train"
        assert lookup[a["path"]]["sha256"] == a["sha256"] and lookup[b["path"]]["sha256"] == b["sha256"]
        # No class voting: both copies are quarantined if supplied labels conflict.
        remove = [a,b] if a["label"] != b["label"] else [b]
        for r in remove:
            quarantined.setdefault(r["path"],{"path":r["path"],"sha256":r["sha256"],
                "reason":"conflicting_source_labels" if len(remove)==2 else "reviewed_strict_matching_photo_variant",
                "review_number":r["review_number"],"source_partner":a["path"] if r is b else b["path"]})
    assert not links["exact_pixel_duplicate_groups"]  # independently checked over all current partitions
    cleaned = copy.deepcopy(original)
    cleaned["samples"]["train"] = [r for r in original["samples"]["train"] if r["path"] not in quarantined]
    assert cleaned["samples"]["validation"] == original["samples"]["validation"]
    assert cleaned["samples"]["test"] == original["samples"]["test"]
    cleaned["training_quality_policy"] = "Only hash-bound visual training defects and strict reviewed photo variants excluded. Evaluation data unchanged; no clinical relabelling."
    for label in original["labels"]:
        assert sum(r["label"]==label for r in cleaned["samples"]["train"]) > 0
    return cleaned, list(quarantined.values())


def main():
    target = RUN / "cleaned-training-manifest.json"
    if target.exists():
        raise FileExistsError("Do not overwrite a frozen training selection")
    original_path = BASE / "runs/data-audit-20261129-v2/approved-manifest.json"
    original = json.loads(original_path.read_text())
    review = json.loads((RUN / "training-visual-review.json").read_text())
    index = json.loads((RUN / "review/index.json").read_text())
    links = json.loads((RUN / "confirmed-training-links-v2.json").read_text())
    assert review["review_index_sha256"] == sha(RUN / "review/index.json")
    assert links["visual_review_sha256"] == sha(RUN / "training-visual-review.json")
    for page in index["pages"]:
        assert sha(RUN / "review" / page["file"]) == page["sha256"]
    cleaned, quarantine = clean_manifest(original,index["rows"],review,links)
    target.write_text(json.dumps(cleaned,indent=2))
    (RUN / "training-quarantine.json").write_text(json.dumps({"source_images_modified":False,
        "evaluation_images_removed":0,"clinical_labels_changed":0,"rows":quarantine},indent=2))
    profile = {}
    all_inventory = json.loads((BASE / "runs/b3-suitability-20261201/retrieved-20261201/b3-suitability-review/index.json").read_text())["images"]
    for label in original["labels"]:
        rows = [r for r in all_inventory if r["split"]=="train" and r["label"]==label]
        profile[label] = {"original_training_images":len(rows),
            "numeric_quality_flags":sum(bool(r["flags"]) for r in rows),
            "training_previews_reviewed":sum(r["label"]==label for r in index["rows"]),
            "retained_training_images":sum(r["label"]==label for r in cleaned["samples"]["train"])}
    verification = {"verified":True,"original_manifest_sha256":sha(original_path),
        "cleaned_manifest_sha256":sha(target),"visual_review_sha256":sha(RUN / "training-visual-review.json"),
        "link_evidence_sha256":sha(RUN / "confirmed-training-links-v2.json"),
        "original_split_signature":signature(original["samples"]),
        "original_counts":{s:len(rows) for s,rows in original["samples"].items()},
        "cleaned_counts":{s:len(rows) for s,rows in cleaned["samples"].items()},
        "unchanged_validation_signature":signature(original["samples"]["validation"]),
        "unchanged_test_signature":signature(original["samples"]["test"]),
        "training_removals":len(quarantine),"quarantine_reasons":dict(Counter(r["reason"] for r in quarantine)),
        "class_profile":profile,"all_training_images_visually_reviewed":False,
        "selected_training_images_reviewed":561,"all_current_exact_pixel_groups_checked":True,
        "source_files_deleted":0,"clinical_labels_verified":False,"patient_independence_verified":False,
        "evaluation_membership_changed":False,"application_changed":False,
        "known_validation_diagnostic_text_examples_preserved":["train/Vitiligo/Image437.jpeg","train/Vitiligo/Image5.jpeg"],
        "evaluation_caveat":"The full unchanged validation benchmark contains known text/graphic shortcuts, and the historical test has been examined previously; neither establishes independent clinical performance."}
    assert verification["original_split_signature"] == "1401f13ea0cef42fbe0ae09a1b9f401655d3697bb3cc33394f52ed3460d41959"
    (RUN / "cleaning-verification.json").write_text(json.dumps(verification,indent=2))
    print(json.dumps({k:v for k,v in verification.items() if k!="class_profile"},indent=2))


if __name__ == "__main__":
    main()
