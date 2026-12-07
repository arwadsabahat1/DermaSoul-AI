"""Hash-bound training-only suitability decisions, without clinical relabelling."""
import json
from build_training_quality_export import RUN, sha

EXCLUSIONS = {
    "textual_graphic_diagnostic_label_or_stock_layout": [36,43,50,51,53,65,66,68,93],
    "incompatible_specimen_or_nonphotographic_modality": [12,35],
    "visibly_insufficient_relevant_detail": [72],
}
# Matching source-photo composition only; these are not person-identification decisions.
RELATED = [[36,50], [61,79], [63,64,74,97]]
RELATED += [[115,132], [122,124], [180,209], [185,186], [189,193], [197,198], [205,211], [207,213]]
RELATED += [[201,254], [197,223,239,303], [220,244], [219,278,285],
            [200,261], [205,307], [218,265,294], [234,282], [202,253],
            [240,279,288], [273,342], [232,352], [268,358], [302,326]]
EXCLUSIONS["textual_graphic_diagnostic_label_or_stock_layout"] += [515,516,517,519,523,528,537]
RELATED += [[332,447], [455,460], [197,453,466], [200,456,458], [219,446,472],
            [181,481], [264,483], [477,482], [268,502], [218,349,362],
            [518,521], [520,529], [546,560]]
PAGES = list(range(16))


def record():
    index_path = RUN / "review/index.json"
    index = json.loads(index_path.read_text())
    rows = index["rows"]
    viewed = {n for page in PAGES for n in index["pages"][page]["numbers"]}
    excluded = {}
    for reason, numbers in EXCLUSIONS.items():
        for number in numbers:
            assert number in viewed and number not in excluded
            row = rows[number]
            assert row["split"] == "train"
            excluded[number] = {"review_number":number,"path":row["path"],"sha256":row["sha256"],"reason":reason}
    for page in PAGES:
        entry = index["pages"][page]
        assert sha(RUN / "review" / entry["file"]) == entry["sha256"]
    report = {"review_index_sha256":sha(index_path),"reviewed_pages":PAGES,
        "reviewed_training_images":len(viewed),"total_selected_training_images":len(rows),
        "all_selected_images_reviewed":len(viewed)==len(rows),
        "exclusions":[excluded[n] for n in sorted(excluded)], "matching_photo_groups":RELATED,
        "clinical_labels_changed":0,"clinical_labels_verified":False,
        "selection_or_exclusion_used_individual_validation_outcome":False,
        "source_images_deleted":0,"evaluation_membership_changed":False,
        "larger_preview_clarifications":[{"review_number":3,"decision":"retain",
            "reason":"Larger preview confirms a small non-diagnostic copyright footer; skin remains visible."}],
        "retention_notes":[
            "Small non-diagnostic medical-source copyright marks are retained when the skin remains visible; a source watermark alone does not prove label leakage.",
            "Difficult or severe clinical photographs and varied skin tones are retained; no diagnosis is inferred from a preview.",
            "Ordinary object photographs in Unknown/Normal are retained because the class intentionally combines unknown and normal examples; they do not establish healthy-skin accuracy.",
            "Only explicit defects or matching photograph composition trigger quarantine or deduplication; low numeric quality alone is not enough."
        ]}
    (RUN / "training-visual-review.json").write_text(json.dumps(report,indent=2))
    print(json.dumps({"reviewed":len(viewed),"total":len(rows),"explicit_defects":len(excluded)}))


if __name__ == "__main__":
    record()
