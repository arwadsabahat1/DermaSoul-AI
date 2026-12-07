"""Reconcile B1 audit outputs and record completed visual review; no inference."""
from collections import Counter, defaultdict
import ast
import hashlib
import json
from pathlib import Path
import zipfile


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def verify():
    root = Path(__file__).resolve().parent
    run = root / "runs/audit-20261129"
    extracted = run / "extracted"
    audit = extracted / "audit"
    summary = read(audit / "audit-summary.json")
    manifest = read(audit / "manifest.json")
    rows = manifest["rows"]
    assert summary["complete"] is True
    assert len(rows) == summary["images_fingerprinted"] == summary["images_attempted"] == 3152
    assert manifest["rejected"] == []
    assert len({row["path"] for row in rows}) == len(rows)
    assert dict(Counter(row["split"] for row in rows)) == summary["original_split_counts"]
    assert dict(Counter(row["label"] for row in rows)) == summary["class_counts"]
    assert all((row["width"], row["height"]) == (640, 640) for row in rows)
    groups = defaultdict(list)
    for row in rows:
        groups[row["sha256"]].append(row)
    duplicates = [members for members in groups.values() if len(members) > 1]
    cross = [members for members in duplicates if len({row["split"] for row in members}) > 1]
    assert len(duplicates) == summary["byte_duplicate_groups"] == 424
    assert len(cross) == summary["cross_split_byte_groups"] == 33
    assert all(len({row["label"] for row in members}) == 1 for members in duplicates)
    candidates = read(audit / "perceptual-candidates.json")
    index = read(audit / "pair-review/index.json")
    assert index["all_pairs_exported"] is True and len(index["pairs"]) == len(candidates) == 28
    assert sum(not row["same_label"] for row in candidates) == summary["different_label_perceptual_candidate_pairs"] == 18
    assert sum(row["cross_split"] for row in candidates) == summary["cross_split_perceptual_candidate_pairs"] == 12
    expected_pairs = {tuple(sorted((row["a"], row["b"]))) for row in candidates}
    assert {tuple(sorted((row["a"], row["b"]))) for row in index["pairs"]} == expected_pairs
    archive = run / "results/dermasoul-b1-dataset-audit.zip"
    tree = ast.parse((run / "job/audit_job.py").read_text())
    sources = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                   and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "SOURCES")
    with zipfile.ZipFile(archive) as stored:
        assert len({row.filename for row in stored.infolist()}) == len(stored.infolist())
        for row in stored.infolist():
            value = hashlib.sha256()
            with stored.open(row) as stream:
                for block in iter(lambda: stream.read(65536), b""):
                    value.update(block)
            local = extracted / row.filename
            if local.is_file():
                assert digest(local) == value.hexdigest()
            if row.filename.startswith("scripts/") and Path(row.filename).suffix == ".py":
                name = Path(row.filename).name
                assert value.hexdigest() == hashlib.sha256(sources[name].encode()).hexdigest()
    downloaded_summary = run / "results/dermasoul-b1-dataset-audit/audit/audit-summary.json"
    assert digest(downloaded_summary) == digest(audit / "audit-summary.json")
    checkpoint = read(root / "original-checkpoint-reference.json")
    project = root.parents[2]
    assert digest(project / checkpoint["path"]) == checkpoint["sha256"]
    # Bind completed visual decisions to the exact exported pair list.
    # Every paired thumbnail/contact sheet was inspected before recording these.
    review = {"pair_index_sha256": digest(audit / "pair-review/index.json"), "complete": True,
              "decisions": [{"number": row["number"], "a": row["a"], "b": row["b"],
                             "a_label": row["a_label"], "b_label": row["b_label"],
                             "same_image": True,
                             "evidence": "Visual review confirms matching source photograph or diagram with minor encoding/resize variation; no medical label adjudication."}
                            for row in index["pairs"]]}
    parent = {row["path"]: row["path"] for row in rows}
    def find(path):
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path
    def union(paths):
        first = find(paths[0])
        for path in paths[1:]:
            parent[find(path)] = first
    for members in duplicates:
        union([row["path"] for row in members])
    for row in review["decisions"]:
        union([row["a"], row["b"]])
    connected = defaultdict(list)
    for row in rows:
        connected[find(row["path"])].append(row)
    conflicts = [members for members in connected.values() if len({row["label"] for row in members}) > 1]
    shared = {}
    for split in ("validation", "test"):
        shared[split + "_files_byte_identical_to_training"] = sum(
            sum(row["split"] == split for row in members)
            for members in duplicates if any(row["split"] == "train" for row in members))
    samples = read(audit / "sample-review/index.json")
    assert len(samples["images"]) == 54
    observations = {"sample_images_visually_reviewed": 54, "sample_only": True,
        "professional_skin_type_labels_verified": False,
        "observed_examples": [
            {"sample_numbers": [4, 8, 25, 28, 29, 30, 32, 35, 38, 40, 44, 50, 52],
             "finding": "Product/ad layouts, stock-watermark images, cosmetics or water application, or social-media screenshots introduce non-skin-type cues."},
            {"sample_numbers": [31, 46], "finding": "Graphics depict or discuss multiple skin types in a single image assigned one dataset label."},
            {"sample_numbers": [0, 3, 6, 9, 11, 12, 13, 14, 17],
             "finding": "Training examples visibly contain artificial speckle noise and/or rotated padded borders."}],
        "unresolved_sample_source_overlap": {"sample_numbers": [37, 42],
             "finding": "Possible overlapping source crops with different labels; unresolved and excluded from confirmed counts."},
        "interpretation": "These are observed suitability concerns, not diagnoses or proof that every original class label is wrong."}
    result = {"audit_status": "COMPLETE_AND_RECONCILED", "images_checked": len(rows),
        "all_images_readable_and_640_square": True,
        "byte_duplicate_groups": len(duplicates), "files_in_byte_duplicate_groups": sum(map(len, duplicates)),
        "extra_byte_duplicate_copies": sum(len(members)-1 for members in duplicates),
        "byte_unique_images": len(groups), "cross_split_byte_groups": len(cross),
        "files_in_cross_split_byte_groups": sum(map(len, cross)), **shared,
        "all_28_similarity_pairs_visually_confirmed": True,
        "different_label_confirmed_similarity_pairs": 18,
        "confirmed_conflicting_label_components_including_exact_copies": len(conflicts),
        "files_in_confirmed_conflicting_components": sum(map(len, conflicts)),
        "stratified_sample_review": observations,
        "archive_sha256": digest(archive), "archive_crc_and_source_hashes_verified": True,
        "active_b1_checkpoint_unchanged": True, "model_loaded_locally": False,
        "source_images_modified": False, "training_performed": False,
        "current_b1_accuracy_measured": False,
        "recommendation": "Do not use the supplied split as an independent accuracy benchmark. Resolve confirmed conflicts, group related images and review suitability before any training. Professional label verification and historical B1 training overlap remain unresolved."}
    for name, value in (("visual-pair-review.json", review), ("verified-audit-review.json", result),
                        ("confirmed-conflicting-components.json", conflicts)):
        target = run / name
        if target.exists():
            raise FileExistsError(target)
        target.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "stratified_sample_review"}, indent=2))


if __name__ == "__main__":
    verify()
