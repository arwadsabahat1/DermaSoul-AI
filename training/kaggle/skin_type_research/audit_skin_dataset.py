"""CPU-only audit of public dry/normal/oily images; no model or app imports."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import re
import time

from audit_image_similarity import bands256, fingerprints, verify_pair

LABELS = ["dry", "normal", "oily"]
EXTENSIONS = {".jpg", ".jpeg", ".png"}


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def find_root(base):
    base = Path(base).resolve()
    candidates = sorted({path.parent.resolve() for path in base.rglob("train")
                         if path.is_dir() and (path.parent / "test").is_dir()
                         and ((path.parent / "valid").is_dir() or (path.parent / "validation").is_dir())})
    if (base / "train").is_dir() and (base / "test").is_dir() and ((base / "valid").is_dir() or (base / "validation").is_dir()):
        candidates = sorted(set(candidates + [base]))
    if len(candidates) != 1:
        raise ValueError("Attach only one dry/normal/oily train/valid/test dataset")
    return candidates[0]


def list_images(root):
    rows = []
    for split, folder in (("train", "train"), ("validation", "valid" if (root / "valid").is_dir() else "validation"), ("test", "test")):
        classes = [path for path in sorted((root / folder).iterdir()) if path.is_dir()]
        if {path.name.lower() for path in classes} != set(LABELS) or len(classes) != 3:
            raise ValueError("Unexpected class folders")
        for directory in classes:
            for path in sorted(directory.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                    continue
                if not path.resolve().is_relative_to(root):
                    raise ValueError("Source symlink escapes dataset")
                rows.append({"path": path.relative_to(root).as_posix(), "split": split,
                             "label": directory.name.lower(), "label_index": LABELS.index(directory.name.lower())})
    if len({row["path"] for row in rows}) != len(rows):
        raise ValueError("Repeated source paths")
    return rows


def family_key(path):
    # This is a filename-based source-family hypothesis, never proof of a
    # duplicate, a person's identity, or correct clinical labels.
    return re.sub(r"\.rf\.[0-9a-f]+$", "", Path(path).stem.lower())


def duplicate_groups(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    return [{"members": members, "cross_split": len({row["split"] for row in members}) > 1,
             "conflicting_labels": len({row["label"] for row in members}) > 1}
            for _, members in sorted(groups.items()) if len(members) > 1]


def thumbnail(root, row, target):
    from PIL import Image, ImageOps
    with Image.open(root / row["path"]) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((320, 320), Image.Resampling.LANCZOS)
        clean = Image.frombytes("RGB", image.size, image.tobytes())
        clean.save(target, format="JPEG", quality=85)


def run(base, output, expected_count=3152):
    from PIL import Image
    root, output = find_root(base), Path(output).resolve()
    if output == root or output.is_relative_to(root):
        raise ValueError("Audit output must be outside source images")
    output.mkdir(parents=True, exist_ok=False)
    rows = list_images(root)
    if expected_count is not None and len(rows) != expected_count:
        raise ValueError("Image count differs from reviewed Kaggle metadata")
    started = time.monotonic()
    valid, rejected, seen, buckets, candidates = [], [], [], defaultdict(set), []
    comparisons = 0
    for number, row in enumerate(rows):
        path = root / row["path"]
        row["sha256"] = digest(path)
        if path.stat().st_size > 32 * 1024 * 1024:
            rejected.append({**row, "reason": "file_exceeds_32mb_guard"})
            continue
        try:
            with Image.open(path) as image:
                width, height = image.size
                source_format, mode = image.format, image.mode
                image.verify()
            # PNG EXIF access may load pixel data; verify must run on a fresh
            # decoder before that access.
            with Image.open(path) as image:
                orientation = image.getexif().get(274, 1)
            with path.open("rb") as stream:
                features = fingerprints(stream, max_pixels=20_000_000)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            rejected.append({**row, "reason": "unreadable_or_pixel_guard", "error_type": type(exc).__name__})
            continue
        row.update(width=width, height=height, format=source_format, mode=mode,
                   exif_orientation=orientation, decoded_rgb_sha256=features["pixels"],
                   filename_family=family_key(row["path"]),
                   dhash256=f"{features['dhash256']:064x}", too_small_for_128px_policy=min(width, height) < 128)
        indices = set()
        for band in bands256(features["dhash256"]):
            indices.update(buckets[band])
        for index in sorted(indices):
            previous, previous_features = seen[index]
            if features["pixels"] == previous_features["pixels"] or row["sha256"] == previous["sha256"]:
                continue
            comparisons += 1
            verification = verify_pair(features, previous_features)
            if verification:
                candidates.append({"a": previous["path"], "a_split": previous["split"], "a_label": previous["label"],
                                   "b": row["path"], "b_split": row["split"], "b_label": row["label"],
                                   "cross_split": row["split"] != previous["split"],
                                   "same_label": row["label"] == previous["label"], "verification": verification})
                if len(candidates) > 20000:
                    raise RuntimeError("Perceptual pair bound exceeded; audit incomplete")
        for band in bands256(features["dhash256"]):
            buckets[band].add(len(seen))
        seen.append((row, features)); valid.append(row)
        if (number + 1) % 400 == 0:
            print(json.dumps({"stage": "audit_progress", "processed": number + 1, "total": len(rows),
                              "perceptual_candidates": len(candidates), "elapsed_seconds": round(time.monotonic() - started, 1)}), flush=True)
    exact = duplicate_groups(valid, "sha256")
    decoded = duplicate_groups(valid, "decoded_rgb_sha256")
    families = duplicate_groups(valid, "filename_family")
    write(output / "manifest.json", {"dataset_root": str(root), "labels": LABELS, "rows": valid, "rejected": rejected})
    write(output / "byte-duplicate-groups.json", exact)
    write(output / "decoded-duplicate-groups.json", decoded)
    write(output / "filename-family-candidates.json", families)
    write(output / "perceptual-candidates.json", candidates)
    summary = {"complete": len(valid) + len(rejected) == len(rows), "expected_images": expected_count,
               "images_attempted": len(rows), "images_fingerprinted": len(valid), "rejected_images": len(rejected),
               "original_split_counts": dict(Counter(row["split"] for row in rows)),
               "class_counts": dict(Counter(row["label"] for row in rows)),
               "split_class_counts": dict(Counter(row["split"] + "/" + row["label"] for row in rows)),
               "byte_duplicate_groups": len(exact), "cross_split_byte_groups": sum(group["cross_split"] for group in exact),
               "conflicting_label_byte_groups": sum(group["conflicting_labels"] for group in exact),
               "decoded_duplicate_groups": len(decoded), "cross_split_decoded_groups": sum(group["cross_split"] for group in decoded),
               "conflicting_label_decoded_groups": sum(group["conflicting_labels"] for group in decoded),
               "filename_family_groups": len(families), "cross_split_filename_families": sum(group["cross_split"] for group in families),
               "strict_perceptual_candidate_pairs": len(candidates),
               "cross_split_perceptual_candidate_pairs": sum(row["cross_split"] for row in candidates),
               "different_label_perceptual_candidate_pairs": sum(not row["same_label"] for row in candidates),
               "images_smaller_than_128px": sum(row["too_small_for_128px_policy"] for row in valid),
               "non_default_orientation_images": sum(row["exif_orientation"] != 1 for row in valid),
               "dimension_counts": dict(Counter(str(row["width"]) + "x" + str(row["height"]) for row in valid).most_common(15)),
               "candidate_comparisons": comparisons, "elapsed_seconds": round(time.monotonic() - started, 1),
               "source_images_modified": False, "labels_changed": False, "training_performed": False,
               "test_predictions_performed": False, "current_b1_accuracy_measured": False,
               "limitations": ["Perceptual and filename matches need review; they are not established duplicates or label errors.",
                    "The stated hash method can miss crops, rotations, lighting changes and other altered copies.",
                    "No patient identifiers, professional label verification, or original B1 training provenance is available.",
                    "Visual suitability review is sampled and cannot clinically validate skin-type labels.",
                    "Dataset evaluation of the existing B1 may overlap its unknown historical training data."]}
    write(output / "audit-summary.json", summary)
    sample_dir = output / "sample-review"
    sample_dir.mkdir()
    samples = []
    for split in ("train", "validation", "test"):
        for label in LABELS:
            pool = [row for row in valid if row["split"] == split and row["label"] == label]
            for row in random.Random(42).sample(pool, min(6, len(pool))):
                target = f"{len(samples):03d}.jpg"
                thumbnail(root, row, sample_dir / target)
                samples.append({**row, "thumbnail": target})
    write(sample_dir / "index.json", {"sample_only": True, "images": samples})
    pair_dir = output / "pair-review"
    pair_dir.mkdir()
    lookup = {row["path"]: row for row in valid}
    # Prioritize cross-split and cross-label candidates, preserving the full list.
    selected = sorted(candidates, key=lambda row: (row["same_label"], not row["cross_split"], row["a"], row["b"]))[:120]
    pairs = []
    for pair in selected:
        number = len(pairs)
        record = {"number": number, **pair}
        for side in ("a", "b"):
            name = f"{number:03d}-{side}.jpg"
            thumbnail(root, lookup[pair[side]], pair_dir / name)
            record[side + "_thumbnail"] = name
        pairs.append(record)
    write(pair_dir / "index.json", {"pairs_exported": len(pairs), "total_pairs": len(candidates),
          "all_pairs_exported": len(pairs) == len(candidates), "pairs": pairs})
    print(json.dumps(summary), flush=True)
    return summary
