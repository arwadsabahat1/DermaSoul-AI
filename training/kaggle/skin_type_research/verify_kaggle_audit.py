"""Independently check the retrieved B1 audit and make a blinded review sample."""
from collections import Counter, defaultdict
import argparse
import hashlib
import io
import json
from pathlib import Path
import random
import zipfile

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/kaggle-candidate-audit-20261201"


def run(run_directory=RUN):
    from PIL import Image, ImageDraw, ImageOps
    run_directory = Path(run_directory)
    plan = json.loads((run_directory / "job/experiment-plan.json").read_text())
    listing = json.loads((HERE / "runs/kaggle-search-20261201/metadata-screen-v1" / plan["source_dataset"].replace("/", "__") / "file-list.json").read_text())
    expected = {row["path"]: row for row in listing["files"] if Path(row["path"]).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}}
    prior = json.loads((HERE / "runs/audit-20261129/extracted/audit/manifest.json").read_text())["rows"]
    archive_path = run_directory / "retrieved/b1-kaggle-candidate-audit.zip"
    out = run_directory / "verified"
    out.mkdir(exist_ok=False)
    with zipfile.ZipFile(archive_path) as archive:
        def read(name):
            return json.loads(archive.read(name))
        if "failure.json" in archive.namelist():
            raise RuntimeError("Kaggle audit reported " + read("failure.json")["error_type"])
        assert read("experiment-plan.json") == plan
        completion = read("completion.json")
        assert completion["complete"] and not completion["training_performed"] and not completion["torch_loaded"]
        for name, checksum in plan["source_hashes"].items():
            assert hashlib.sha256(archive.read("scripts/" + name)).hexdigest() == checksum
        rows = read("audit/index.json")["images"]
        summary = read("audit/summary.json")
        assert len(rows) == summary["images_attempted"] == len(expected) == plan["expected_images"]
        assert len({row["path"] for row in rows}) == len(rows)
        assert {row["path"] for row in rows} == set(expected)
        assert summary["inventory_complete"] and summary["count_matches_listing"]
        assert not summary["training_performed"] and not summary["application_changed"]
        assert not summary["clinical_labels_verified"] and not summary["ready_for_training"]
        for number, row in enumerate(rows):
            assert row["number"] == number
            assert row["bytes"] == expected[row["path"]]["bytes"]
            source_label = Path(row["path"]).parent.name.lower()
            options = plan.get("inventory_options", {})
            assert row["label"] == options.get("class_aliases", {}).get(source_label, source_label)
            if options.get("allow_unsplit_class_folders"):
                assert row["split"] == "unspecified" and row["source_label"] == source_label
            else:
                original_split = Path(row["path"]).parent.parent.name
                assert row["split"] == ("validation" if original_split == "valid" else original_split)
            assert len(row["sha256"]) == 64 and int(row["sha256"], 16) >= 0
        assert Counter(row["label"] for row in rows) == summary["class_counts"]
        assert Counter(row["split"] for row in rows) == summary["original_split_counts"]
        assert Counter(flag for row in rows for flag in row["flags"]) == summary["flag_counts"]
        groups_saved = read("audit/duplicate-groups.json")
        duplicate_counts = {}
        for key, category in [("sha256", "byte"), ("decoded_rgb_sha256", "decoded"), ("filename_family", "filename_candidates")]:
            groups = defaultdict(list)
            for row in rows:
                if row.get(key):
                    groups[row[key]].append(row)
            duplicates = [group for group in groups.values() if len(group) > 1]
            assert sorted(sorted(row["number"] for row in group) for group in duplicates) == sorted(sorted(group["numbers"]) for group in groups_saved[category])
            duplicate_counts[category] = {"groups": len(duplicates), "extra_copies": sum(len(group)-1 for group in duplicates),
                "cross_split_groups": sum(len({r["split"] for r in group}) > 1 for group in duplicates),
                "conflicting_label_groups": sum(len({r["label"] for r in group}) > 1 for group in duplicates)}
        saved_overlap = read("audit/prior-overlap.json")
        overlap_counts = {}
        for key in ("sha256", "decoded_rgb_sha256", "filename_family"):
            lookup = defaultdict(set)
            for row in prior:
                lookup[row[key]].add(row["path"])
            computed = {row["number"]: lookup[row[key]] for row in rows if row.get(key) in lookup}
            saved = {row["number"]: set(row["prior_paths"]) for row in saved_overlap if row["kind"] == key}
            assert computed == saved
            overlap_counts[key] = len(computed)
        prior_hashes = [(row["path"], int(row["dhash256"], 16)) for row in prior]
        perceptual = {}
        for row in rows:
            if "dhash256" not in row:
                continue
            value = int(row["dhash256"], 16)
            matched = {path for path, previous in prior_hashes if (value ^ previous).bit_count() <= 12}
            if matched:
                perceptual[row["number"]] = matched
        assert perceptual == {row["number"]: set(row["prior_paths"]) for row in saved_overlap if row["kind"] == "perceptual_review_candidate"}
        overlap_counts["perceptual_review_candidate"] = len(perceptual)
        # Blinded, deterministic sample: eight images per class, then content-overlap
        # and unmatched examples. This is explicitly a sample, not full visual review.
        rng = random.Random(42)
        selected = []
        for label in ["dry", "normal", "oily"] + sorted(set(summary["class_counts"]) - {"dry", "normal", "oily"}):
            pool = [row for row in rows if row["label"] == label and row.get("thumbnail")]
            selected.extend(rng.sample(pool, min(8, len(pool))))
        selected_numbers = {row["number"] for row in selected}
        for overlap in (True, False):
            pool = [row for row in rows if row.get("thumbnail") and row["number"] not in selected_numbers
                    and (row["number"] in perceptual) == overlap]
            additions = rng.sample(pool, min(8, len(pool)))
            selected.extend(additions)
            selected_numbers.update(row["number"] for row in additions)
        for page, start in enumerate(range(0, len(selected), 24)):
            sheet = Image.new("RGB", (1200, 800), "white")
            draw = ImageDraw.Draw(sheet)
            for position, row in enumerate(selected[start:start+24]):
                x, y = (position % 6) * 200, (position // 6) * 200
                with Image.open(io.BytesIO(archive.read("audit/thumbnails/" + row["thumbnail"]))) as original:
                    preview = ImageOps.contain(original.convert("RGB"), (190, 172))
                    sheet.paste(preview, (x + (200-preview.width)//2, y+20))
                draw.text((x+6, y+3), str(row["number"]), fill="black")
            sheet.save(out / f"blinded-sample-{page+1}.jpg", quality=92)
        (out / "sample-index.json").write_text(json.dumps({"sample_only": True, "clinical_labels_not_verified": True, "images": selected}, indent=2))
        report = {"verified": True, "all_candidate_paths_labels_sizes_accounted": True,
                  "all_image_overlap_counts_independently_recomputed": True,
                  "audit_source_hashes_verified": True, "images_audited": len(rows),
                  "duplicate_counts": duplicate_counts, "prior_overlap_counts": overlap_counts,
                  "summary": summary, "visual_sample_images": len(selected),
                  "visual_review_complete": False, "model_runtime_loaded": False,
                  "application_changed": False}
        (out / "verified-audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in report.items() if key != "summary"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, default=RUN)
    args = parser.parse_args()
    if not args.run.resolve().is_relative_to(HERE / "runs"):
        parser.error("Use an isolated research run directory")
    run(args.run)
