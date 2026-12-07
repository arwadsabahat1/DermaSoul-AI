"""Bounded, read-only ZIP audit of the four-class B1 research candidate.

No application imports, model loading, training, relabelling or source extraction.
Near matches and filename matches are review candidates, never proven duplicates.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import warnings
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "disease_candidate"))
from audit_image_similarity import bands256, fingerprints

CLASSES = {"dry", "normal", "oily", "combination"}
APP_CLASSES = ["dry", "normal", "oily"]
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def family_key(path):
    return re.sub(r"\.rf\.[0-9a-f]+$", "", PurePosixPath(path).stem.lower())


def inventory(archive, *, class_aliases=None, allow_unsplit_class_folders=False):
    supported = {"dry": "dry", "normal": "normal", "oily": "oily", "combination": "combination",
                 "kering": "dry", "berminyak": "oily", "berjerawat": "acne"}
    aliases = class_aliases or {label: label for label in CLASSES}
    if any(supported.get(key) != value for key, value in aliases.items()):
        raise ValueError("Class mapping must preserve the established source-label meanings")
    members = archive.infolist()
    if len(members) > 15000 or sum(row.file_size for row in members) > MAX_TOTAL_BYTES:
        raise ValueError("ZIP exceeds this candidate audit's resource bounds")
    names = set()
    images = []
    flat_images = {}
    csv_members = []
    for member in members:
        name = member.filename
        path = PurePosixPath(name)
        folded = name.casefold()
        mode = (member.external_attr >> 16) & 0o170000
        if (path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                or "\x00" in name or folded in names
                or mode not in (0, stat.S_IFREG, stat.S_IFDIR) or member.flag_bits & 1):
            raise ValueError("Unsafe, duplicate or encrypted ZIP member")
        names.add(folded)
        if member.is_dir():
            continue
        if path.name.lower() in {"_classes.csv", "classes.csv"}:
            if member.file_size > 4 * 1024 * 1024:
                raise ValueError("Label CSV exceeds resource bound")
            csv_members.append(member)
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue  # Never execute accompanying scripts or parse untrusted instructions.
        if member.file_size > MAX_FILE_BYTES:
            raise ValueError("Image exceeds the per-file resource bound")
        positions = [i for i, part in enumerate(path.parts)
                     if part.lower() in {"train", "valid", "validation", "test"}]
        if not positions and allow_unsplit_class_folders and len(path.parts) >= 2:
            source_label = path.parts[-2].lower()
            if source_label not in aliases:
                raise ValueError("Unexpected source class folder")
            images.append({"path": name, "split": "unspecified", "label": aliases[source_label],
                           "source_label": source_label, "bytes": member.file_size,
                           "label_format": "unsplit_class_folder"})
            continue
        if len(positions) != 1:
            raise ValueError("Expected a classification export with train/valid/test")
        position = positions[0]
        split = path.parts[position].lower()
        split = "validation" if split in {"valid", "validation"} else split
        if len(path.parts) == position + 2:
            flat_images[name] = {"path": name, "split": split, "bytes": member.file_size}
            continue
        if len(path.parts) != position + 3:
            raise ValueError("Expected split/class/image classification layout")
        label = path.parts[position + 1].lower()
        if label not in aliases:
            raise ValueError("Unknown class; do not silently remap labels")
        images.append({"path": name, "split": split, "label": aliases[label], "source_label": label, "bytes": member.file_size,
                       "label_format": "class_folder"})
    if flat_images or csv_members:
        if images:
            raise ValueError("Mixed CSV and class-folder labels require explicit inspection")
        images = csv_inventory(archive, csv_members, flat_images)
    if {row["label"] for row in images} != set(aliases.values()):
        raise ValueError("Candidate classes differ from the explicit source-label contract")
    return sorted(images, key=lambda row: row["path"])


def csv_inventory(archive, csv_members, flat_images):
    """Parse Roboflow's documented binary-column export without guessing labels."""
    images, assigned = [], set()
    for member in sorted(csv_members, key=lambda item: item.filename):
        parent = PurePosixPath(member.filename).parent
        if parent.name.lower() not in {"train", "valid", "validation", "test"}:
            raise ValueError("Label CSV must be inside its own dataset split")
        raw = archive.read(member)
        label_hash = hashlib.sha256(raw).hexdigest()
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        header = [value.strip().lower() for value in next(reader, [])]
        if (len(header) != 5 or header[0] != "filename" or set(header[1:]) != CLASSES
                or len(set(header)) != len(header)):
            raise ValueError("CSV must contain filename and exactly the four known binary class columns")
        for line_number, values in enumerate(reader, 2):
            if not values:
                continue
            if len(values) != len(header):
                raise ValueError("CSV row width differs from the header")
            filename = values[0]
            path = PurePosixPath(filename)
            if (not filename or path.name != filename or "\\" in filename or ":" in filename
                    or "\x00" in filename or filename in {".", ".."}):
                raise ValueError("CSV image references must be safe basenames within their split")
            name = (parent / filename).as_posix()
            if name not in flat_images or name in assigned:
                raise ValueError("CSV references a missing or repeatedly labelled image")
            targets = [value.strip() for value in values[1:]]
            if any(value not in {"0", "1"} for value in targets):
                raise ValueError("CSV targets must be explicit zero/one values")
            active = [label for label, value in zip(header[1:], targets) if value == "1"]
            if len(active) != 1:
                raise ValueError("Image has zero or multiple labels; do not force it into single-label B1")
            assigned.add(name)
            images.append({**flat_images[name], "label": active[0], "label_format": "binary_column_csv",
                           "label_source": member.filename, "label_row": line_number,
                           "label_source_sha256": label_hash})
    if assigned != set(flat_images):
        raise ValueError("Every candidate image must have exactly one CSV label row")
    return images


def duplicate_groups(rows, key):
    indexed = defaultdict(list)
    for row in rows:
        if row.get(key):
            indexed[row[key]].append(row)
    return [{"numbers": [row["number"] for row in group],
             "cross_split": len({row["split"] for row in group}) > 1,
             "conflicting_labels": len({row["label"] for row in group}) > 1}
            for group in indexed.values() if len(group) > 1]


def audit(dataset_zip, reference_manifest, output, expected_count=4093, expected_reference_sha256=None,
          inventory_options=None):
    from PIL import Image, ImageOps, ImageStat
    source = Path(dataset_zip).resolve()
    if source.stat().st_size > MAX_TOTAL_BYTES:
        raise ValueError("ZIP exceeds this candidate audit's compressed size bound")
    reference_manifest = Path(reference_manifest).resolve()
    output = Path(output).resolve()
    if output == source or output == reference_manifest or output.is_file():
        raise ValueError("Output would overwrite an input")
    archive_hash = digest(source)
    reference_hash = digest(reference_manifest)
    if expected_reference_sha256 and reference_hash != expected_reference_sha256:
        raise ValueError("Previous audit manifest changed")
    reference = json.loads(reference_manifest.read_text(encoding="utf-8"))
    if reference["labels"] != APP_CLASSES:
        raise ValueError("Previous B1 class order changed")
    prior = reference["rows"]
    # All original rows are compared, including those previously excluded for suitability.
    indexes = {key: defaultdict(list) for key in ("sha256", "decoded_rgb_sha256", "filename_family")}
    near_index = defaultdict(set)
    for number, row in enumerate(prior):
        for key in indexes:
            indexes[key][row[key]].append(row)
        for band in bands256(int(row["dhash256"], 16)):
            near_index[band].add(number)
    rows, overlaps, near_pairs = [], [], []
    overlap_links = 0
    candidate_index = defaultdict(set)
    with zipfile.ZipFile(source) as archive:
        inputs = inventory(archive, **(inventory_options or {}))
        output.mkdir(parents=True, exist_ok=False)
        thumbnails = output / "thumbnails"
        thumbnails.mkdir()
        for number, record in enumerate(inputs):
            content = archive.read(record["path"])
            if len(content) != record["bytes"]:
                raise ValueError("ZIP member length differs from inventory")
            row = {**record, "number": number, "sha256": hashlib.sha256(content).hexdigest(),
                   "filename_family": family_key(record["path"]), "flags": []}
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(io.BytesIO(content)) as image:
                        if image.width * image.height > 4_000_000:
                            raise ValueError("Pixel bound exceeded")
                        image.verify()
                    features = fingerprints(io.BytesIO(content), max_pixels=4_000_000)
                    with Image.open(io.BytesIO(content)) as image:
                        orientation = image.getexif().get(274, 1)
                        preview = ImageOps.exif_transpose(image).convert("RGB")
                        preview.thumbnail((240, 240), Image.Resampling.LANCZOS)
                        grey = preview.convert("L")
                        deviation = ImageStat.Stat(grey).stddev[0]
                        entropy = grey.entropy()
                        preview.save(thumbnails / f"{number:05d}.jpg", quality=88)
                width, height = features["size"]
                row.update(width=width, height=height, decoded_rgb_sha256=features["pixels"],
                           dhash256=f"{features['dhash256']:064x}", exif_orientation=orientation,
                           luminance_stddev=deviation, entropy=entropy,
                           thumbnail=f"{number:05d}.jpg")
                if min(width, height) < 240:
                    row["flags"].append("below_existing_b1_input_resolution")
                if min(width, height) < 120:
                    row["flags"].append("low_resolution_review")
                if max(width, height) / min(width, height) > 4:
                    row["flags"].append("extreme_aspect_ratio_review")
                if deviation < 4 or entropy < 3:
                    row["flags"].append("low_information_review")
                if orientation != 1:
                    row["flags"].append("orientation_review")
                near_candidates = set()
                for band in bands256(features["dhash256"]):
                    near_candidates.update(near_index[band])
                near = [prior[i]["path"] for i in sorted(near_candidates)
                        if (features["dhash256"] ^ int(prior[i]["dhash256"], 16)).bit_count() <= 12]
                if near:
                    overlaps.append({"number": number, "kind": "perceptual_review_candidate", "prior_paths": near})
                    overlap_links += len(near)
                candidates = set()
                for band in bands256(features["dhash256"]):
                    candidates.update(candidate_index[band])
                for i in sorted(candidates):
                    previous = rows[i]
                    if previous["decoded_rgb_sha256"] == row["decoded_rgb_sha256"]:
                        continue
                    distance = (features["dhash256"] ^ int(previous["dhash256"], 16)).bit_count()
                    if distance <= 12:
                        near_pairs.append({"a": i, "b": number, "distance": distance,
                                           "confirmed_duplicate": False})
                for band in bands256(features["dhash256"]):
                    candidate_index[band].add(number)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
                row["flags"].append("decode_or_resource_failure")
                row["error_type"] = type(error).__name__
            for key, lookup in indexes.items():
                matches = lookup.get(row.get(key), [])
                if matches:
                    overlaps.append({"number": number, "kind": key,
                                     "prior_paths": [item["path"] for item in matches],
                                     "conflicting_prior_labels": sorted({item["label"] for item in matches
                                                                        if item["label"] != row["label"]})})
                    overlap_links += len(matches)
            rows.append(row)
            if len(rows) % 500 == 0:
                print(json.dumps({"stage": "candidate_audit_progress", "processed": len(rows),
                                  "total": len(inputs)}), flush=True)
            if len(near_pairs) > 100000 or overlap_links > 100000:
                raise RuntimeError("Pair bound exceeded; audit incomplete")
    if digest(source) != archive_hash:
        raise ValueError("Dataset ZIP changed during the audit")
    exact = duplicate_groups(rows, "sha256")
    decoded = duplicate_groups(rows, "decoded_rgb_sha256")
    families = duplicate_groups(rows, "filename_family")
    counted = Counter(row["label"] for row in rows)
    summary = {"inventory_complete": True, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
               "archive_sha256": archive_hash, "reference_manifest_sha256": reference_hash,
               "expected_images": expected_count, "images_attempted": len(rows),
               "count_matches_listing": len(rows) == expected_count,
               "class_counts": dict(counted), "original_split_counts": dict(Counter(row["split"] for row in rows)),
               "label_format_counts": dict(Counter(row["label_format"] for row in rows)),
               "three_class_raw_images": sum(counted[label] for label in APP_CLASSES),
               "combination_raw_images": counted["combination"],
               "other_target_incompatible_images": sum(count for label, count in counted.items()
                                                        if label not in set(APP_CLASSES) | {"combination"}),
               "decode_or_resource_failures": sum("decode_or_resource_failure" in row["flags"] for row in rows),
               "flag_counts": dict(Counter(flag for row in rows for flag in row["flags"])),
               "byte_duplicate_groups": len(exact), "cross_split_byte_groups": sum(g["cross_split"] for g in exact),
               "cross_label_byte_groups": sum(g["conflicting_labels"] for g in exact),
               "decoded_duplicate_groups": len(decoded),
               "cross_split_decoded_groups": sum(g["cross_split"] for g in decoded),
               "cross_label_decoded_groups": sum(g["conflicting_labels"] for g in decoded),
               "filename_family_groups_for_review": len(families),
               "perceptual_pairs_for_review": len(near_pairs),
               "prior_images_compared": len(prior),
               "images_matching_prior_bytes": len({r["number"] for r in overlaps if r["kind"] == "sha256"}),
               "images_matching_prior_decoded_pixels": len({r["number"] for r in overlaps if r["kind"] == "decoded_rgb_sha256"}),
               "images_with_prior_filename_candidates": len({r["number"] for r in overlaps if r["kind"] == "filename_family"}),
               "images_with_prior_perceptual_candidates": len({r["number"] for r in overlaps if r["kind"] == "perceptual_review_candidate"}),
               "automatic_exclusions": 0, "source_images_modified": False, "labels_changed": False,
               "application_changed": False, "training_performed": False, "model_loaded": False,
               "visual_review_complete": False, "clinical_labels_verified": False,
               "patient_independence_verified": False, "ready_for_training": False,
               "limitations": ["Numeric flags and filename/perceptual matches require review; do not add overlapping counts.",
                   "Exact byte/pixel matches establish image reuse, not which clinical label is correct.",
                   "Resize, crops and other transformations can escape detection; no patient identification is attempted.",
                   "Visual suitability cannot establish dry/normal/oily ground truth from a photograph alone.",
                   "Original B1 training provenance remains unknown; this is not a deployed-model accuracy measurement.",
                   "Combination is retained for auditing and must not be relabelled into the three-class experiment."]}
    values = {"summary.json": summary, "index.json": {"images": rows}, "prior-overlap.json": overlaps,
              "duplicate-groups.json": {"byte": exact, "decoded": decoded, "filename_candidates": families},
              "perceptual-pairs.json": near_pairs}
    for name, value in values.items():
        (output / name).write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=HERE / "runs/audit-20261129/extracted/audit/manifest.json")
    parser.add_argument("--reference-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to((HERE / "runs").resolve()):
        parser.error("Output must stay inside the isolated skin-type research runs directory")
    print(json.dumps(audit(args.zip, args.reference, args.output,
                           expected_reference_sha256=args.reference_sha256), indent=2))
