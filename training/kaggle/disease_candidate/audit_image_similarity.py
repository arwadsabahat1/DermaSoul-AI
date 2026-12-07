"""Bounded-memory, cross-split similarity audit over a public dataset ZIP.

No model imports, training, test predictions, label edits, or source-file changes.
Byte hashes must match the preserved baseline manifest. Perceptual pairs remain
candidates for human review, even after stricter verification. Exact decoded-pixel
matches are reported separately. This does not establish patient independence.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import html
import json
import math
from pathlib import Path, PurePosixPath
import time
from types import SimpleNamespace
import zipfile

import train_candidate as trainer


class DirectorySource:
    """Read a Kaggle-mounted dataset using the same interface as a ZIP."""
    def __init__(self, root):
        self.root = Path(root).resolve()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def namelist(self):
        return [path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if path.is_file()]

    def path(self, name):
        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Dataset symlink escapes root")
        return path

    def open(self, name):
        return self.path(name).open("rb")

    def getinfo(self, name):
        return SimpleNamespace(file_size=self.path(name).stat().st_size)


def bands256(value, radius=12):
    if radius != 12:
        raise ValueError("This index is configured for a 12-bit search radius")
    # 13 disjoint bands cover 256 bits; <=12 flips leave one band unchanged.
    offset, bands = 0, []
    for index in range(13):
        width = 20 if index < 9 else 19
        bands.append((index, (value >> offset) & ((1 << width) - 1)))
        offset += width
    assert offset == 256
    return bands


def stream_digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(block)
    return result.hexdigest()


def fingerprints(stream, max_pixels=12_000_000):
    from PIL import Image
    with Image.open(stream) as source:
        if source.width * source.height > max_pixels:
            raise ValueError("Image exceeds this audit's bounded-memory pixel limit")
        image = source if source.mode == "RGB" else source.convert("RGB")
        width, height = image.size
        identity = hashlib.sha256(f"{width}x{height}:RGB:".encode())
        # Hash decoded pixels without allocating a second full-size byte array.
        for top in range(0, height, 32):
            identity.update(image.crop((0, top, width, min(height, top + 32))).tobytes())
        grey = image.convert("L")
        values = list(grey.resize((17, 16), Image.Resampling.LANCZOS).getdata())
        difference = 0
        for y in range(16):
            for x in range(16):
                difference = (difference << 1) | (values[y * 17 + x] > values[y * 17 + x + 1])
        return {"pixels": identity.hexdigest(), "dhash256": difference,
                "size": (width, height),
                "rgb": image.resize((16, 16), Image.Resampling.LANCZOS).tobytes(),
                "grey": grey.resize((32, 32), Image.Resampling.LANCZOS).tobytes()}


def verify_pair(first, second):
    a_ratio = first["size"][0] / first["size"][1]
    b_ratio = second["size"][0] / second["size"][1]
    aspect_difference = abs(math.log(a_ratio / b_ratio))
    distance = (first["dhash256"] ^ second["dhash256"]).bit_count()
    if aspect_difference > 0.03 or distance > 12:
        return None
    rgb_rmse = math.sqrt(sum((a - b) ** 2 for a, b in zip(first["rgb"], second["rgb"])) / len(first["rgb"]))
    if rgb_rmse > 8:
        return None
    first_values, second_values = first["grey"], second["grey"]
    first_mean, second_mean = sum(first_values) / len(first_values), sum(second_values) / len(second_values)
    variance_a = sum((value - first_mean) ** 2 for value in first_values)
    variance_b = sum((value - second_mean) ** 2 for value in second_values)
    covariance = sum((a - first_mean) * (b - second_mean) for a, b in zip(first_values, second_values))
    denominator = math.sqrt(variance_a * variance_b)
    correlation = covariance / denominator if denominator else (1.0 if first_values == second_values else 0.0)
    if correlation < 0.98:
        return None
    return {"dhash256_distance": distance, "rgb_thumbnail_rmse": rgb_rmse,
            "luminance_correlation": correlation, "log_aspect_ratio_difference": aspect_difference}


def find_prefix(archive, rows):
    names = archive.namelist()
    if len(names) != len(set(names)):
        raise ValueError("Dataset ZIP has duplicate member names")
    for name in names:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
            raise ValueError("Unsafe dataset ZIP member")
    relative = rows[0]["path"]
    prefixes = {name[:-len(relative)] for name in names if name == relative or name.endswith("/" + relative)}
    if len(prefixes) != 1:
        raise ValueError("Cannot uniquely match dataset ZIP to manifest")
    prefix = prefixes.pop()
    available = set(names)
    if any(prefix + row["path"] not in available for row in rows):
        raise ValueError("Dataset ZIP is missing manifest images")
    return prefix


def run(dataset_zip, manifest_path, output, max_pixels=12_000_000):
    if not 1 <= max_pixels <= 64_000_000:
        raise ValueError("Pixel limit must be bounded at 64 million or fewer")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["labels"] != trainer.LABELS:
        raise ValueError("Unexpected class order")
    rows = [{**row, "final_split": split} for split in ["train", "validation", "test"]
            for row in manifest["samples"][split]]
    for row in rows:
        path = PurePosixPath(row["path"])
        if path.is_absolute() or ".." in path.parts or ":" in row["path"] or "\\" in row["path"]:
            raise ValueError("Unsafe manifest path")
    exact_index, bands_index, seen, counts = defaultdict(list), defaultdict(list), [], Counter()
    near_pairs, exact_pairs, comparisons, processed = [], [], 0, 0
    started = time.monotonic()
    source = DirectorySource(dataset_zip) if Path(dataset_zip).is_dir() else zipfile.ZipFile(dataset_zip)
    with source as archive, (output / "fingerprints.jsonl").open("x", encoding="utf-8") as fingerprint_log:
        prefix = find_prefix(archive, rows)
        for row in rows:
            name = prefix + row["path"]
            if archive.getinfo(name).file_size > 32 * 1024 * 1024:
                raise ValueError("Unexpectedly large source file")
            with archive.open(name) as stream:
                if stream_digest(stream) != row["sha256"]:
                    raise ValueError("Dataset image does not match baseline manifest: " + row["path"])
            with archive.open(name) as stream:
                features = fingerprints(stream, max_pixels=max_pixels)
            index_candidates = set(exact_index[features["pixels"]])
            for band in bands256(features["dhash256"]):
                index_candidates.update(bands_index[band])
            for prior_index in sorted(index_candidates):
                previous, prior_features = seen[prior_index]
                if previous["final_split"] == row["final_split"]:
                    continue
                comparisons += 1
                identical = features["pixels"] == prior_features["pixels"]
                verification = None if identical else verify_pair(features, prior_features)
                if not identical and verification is None:
                    continue
                pair = {"a": previous["path"], "a_split": previous["final_split"], "a_label": previous["label"],
                        "b": row["path"], "b_split": row["final_split"], "b_label": row["label"],
                        "same_label": previous["label"] == row["label"],
                        "kind": "identical_decoded_pixels" if identical else "strict_perceptual_candidate",
                        "verification": verification}
                (exact_pairs if identical else near_pairs).append(pair)
            # No later cross-split image follows the last (test) partition.
            if row["final_split"] != "test":
                prior_index = len(seen)
                seen.append((row, features))
                exact_index[features["pixels"]].append(prior_index)
                for band in bands256(features["dhash256"]):
                    bands_index[band].append(prior_index)
            fingerprint_log.write(json.dumps({"path": row["path"], "split": row["final_split"],
                                              "sha256": row["sha256"], "decoded_rgb_sha256": features["pixels"],
                                              "dhash256": f"{features['dhash256']:064x}", "size": features["size"]}) + "\n")
            counts[row["final_split"]] += 1
            processed += 1
            if processed % 500 == 0 or processed == len(rows):
                progress = {"stage": "image_audit_progress", "processed": processed, "total": len(rows),
                            "exact_pairs": len(exact_pairs), "strict_candidates": len(near_pairs),
                            "elapsed_seconds": round(time.monotonic() - started, 1)}
                trainer.write_json(output / "progress.json", progress)
                print(json.dumps(progress), flush=True)
    result = {"complete": processed == len(rows), "images_verified": processed,
              "split_counts": dict(counts), "cross_split_candidates_examined": comparisons,
              "identical_decoded_pixel_pairs": exact_pairs, "strict_perceptual_candidates": near_pairs,
              "manifest_sha256": trainer.digest(manifest_path),
              "maximum_image_pixels": max_pixels,
              "method": "dHash256 radius12 indexed with13 disjoint bands; verify aspect ratio, RGB thumbnail RMSE<=8 and luminance correlation>=0.98. Decoded RGB SHA256 matches are separate.",
              "limitations": ["This is a complete scan under the stated similarity method, not proof that all near-duplicates are absent.",
                              "Crops, rotations, changed framing, lighting and other transforms can evade matching.",
                              "Perceptual candidates require visual review; no automatic removal or clinical relabelling.",
                              "Only cross-split pairs are audited; same-split near-duplicates and patient independence remain unverified.",
                              "No test predictions or performance-based test decisions were made."],
              "elapsed_seconds": round(time.monotonic() - started, 1)}
    trainer.write_json(output / "similarity-audit.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-zip", required=True, help="Dataset ZIP or the mounted train/test parent directory")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--max-pixels", type=int, default=12_000_000)
    args = parser.parse_args()
    result = run(args.dataset_zip, args.manifest, args.output, max_pixels=args.max_pixels)
    print(json.dumps({"complete": result["complete"], "images_verified": result["images_verified"],
                      "exact_pairs": len(result["identical_decoded_pixel_pairs"]),
                      "strict_candidates": len(result["strict_perceptual_candidates"])}), flush=True)


if __name__ == "__main__":
    main()
