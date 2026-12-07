"""Rebuild an experimental manifest from explicitly reviewed same-image groups.

Source images and labels are never changed. Conflicting-label and historical-test
overlap groups are quarantined in full. A changed split requires a fresh control.
"""
import copy
import hashlib
import json

import train_candidate as baseline


def apply_groups(manifest, reviewed_groups):
    if not reviewed_groups:
        return copy.deepcopy(manifest)
    rows = {row["path"]: {**row, "original_final_split": split}
            for split, members in manifest["samples"].items() for row in members}
    parent = {path: path for path in rows}

    def root(path):
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path

    touched = set()
    for group in reviewed_groups:
        if len(group) < 2 or len(set(group)) != len(group) or any(path not in rows for path in group):
            raise ValueError("Invalid reviewed same-image group")
        touched.update(group)
        for path in group[1:]:
            first, second = root(group[0]), root(path)
            parent[max(first, second)] = min(first, second)
    clusters = {}
    for path in touched:
        clusters.setdefault(root(path), []).append(path)
    quarantined, removed, replacements = [], set(), {}
    for members in clusters.values():
        members.sort()
        group_rows = [rows[path] for path in members]
        group_id = hashlib.sha256(json.dumps([(row["path"], row["sha256"]) for row in group_rows]).encode()).hexdigest()
        conflict = len({row["label"] for row in group_rows}) > 1
        test_overlap = any(row["original_final_split"] == "test" for row in group_rows)
        if conflict or test_overlap:
            reason = "reviewed_same_image_conflicting_labels" if conflict else "reviewed_same_image_historical_test_overlap"
            removed.update(members)
            quarantined.extend({**row, "reason": reason, "reviewed_image_group": group_id} for row in group_rows)
        else:
            # Retain a validation exemplar when available, removing its training
            # copies. No surviving image changes partition; reshuffling would
            # create new, unaudited cross-split pairs from old same-split pairs.
            exemplar = min(members, key=lambda path: (rows[path]["original_final_split"] != "validation", path))
            duplicates = [path for path in members if path != exemplar]
            replacements[exemplar] = group_id
            removed.update(duplicates)
            quarantined.extend({**rows[path], "reason": "reviewed_same_image_duplicate", "reviewed_image_group": group_id}
                               for path in duplicates)
    splits = {"train": [], "validation": [], "test": []}
    for path, original in rows.items():
        if path in removed:
            continue
        row = {key: value for key, value in original.items() if key != "original_final_split"}
        if path in replacements:
            row["reviewed_image_group"] = replacements[path]
        splits[original["original_final_split"]].append(row)
    for split, members in splits.items():
        if {row["label"] for row in members} != set(baseline.LABELS):
            raise ValueError("Grouping removed an entire class from a partition")
    return {**copy.deepcopy(manifest), "samples": splits,
            "quarantine": copy.deepcopy(manifest["quarantine"]) + quarantined,
            "reviewed_same_image_groups": [sorted(group) for group in reviewed_groups],
            "split_changed_requires_fresh_control": True,
            "preserved_surviving_split_assignments": True,
            "grouping_limitations": ["Only explicitly reviewed matches were grouped; other near-duplicates may remain.",
                                      "Patient independence is unverified. No clinical relabelling was performed."]}
