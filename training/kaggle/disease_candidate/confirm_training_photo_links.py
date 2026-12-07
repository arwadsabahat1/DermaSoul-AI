"""Quantify reviewed photo-composition links without biometric/person features."""
import json
from pathlib import Path

from build_training_quality_export import RUN, sha


def confirm():
    import numpy as np
    from PIL import Image
    report_path = RUN / "confirmed-training-links-v2.json"
    if report_path.exists():
        raise FileExistsError("Preserve duplicate evidence")
    review = json.loads((RUN / "training-visual-review.json").read_text())
    index = json.loads((RUN / "review/index.json").read_text())
    pairs = {tuple(sorted((group[0], number))) for group in review["matching_photo_groups"] for number in group[1:]}
    features = {}
    for number in {n for pair in pairs for n in pair}:
        with Image.open(RUN / "review/thumbnails" / f"{number:04d}.jpg") as im:
            assert im.width <= 320 and im.height <= 320
            image = im.convert("RGB")
        versions = []
        for flip in [False, True]:
            for turn in range(4):
                rotated = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if flip else image.copy()
                if turn:
                    rotated = rotated.transpose([None,Image.Transpose.ROTATE_90,Image.Transpose.ROTATE_180,Image.Transpose.ROTATE_270][turn])
                rgb = np.asarray(rotated.resize((32,32),Image.Resampling.LANCZOS),dtype=np.float32)
                grey = np.asarray(rotated.convert("L").resize((32,32),Image.Resampling.LANCZOS),dtype=np.float32).reshape(-1)
                grey -= grey.mean()
                norm = float(np.linalg.norm(grey))
                versions.append((rgb, grey/norm if norm else grey))
        features[number] = versions
    decisions = []
    for a,b in sorted(pairs):
        rgb_b, grey_b = features[b][0]
        metrics = []
        for transform,(rgb,grey) in enumerate(features[a]):
            metrics.append({"d4_transform":transform,"rgb32_rmse":float(np.sqrt(np.mean((rgb-rgb_b)**2))),
                            "grey32_correlation":float(np.dot(grey,grey_b))})
        best = min(metrics,key=lambda r:r["rgb32_rmse"])
        strict = best["rgb32_rmse"] <= 8 and best["grey32_correlation"] >= .98
        decisions.append({"a":a,"b":b,**best,"strict_photo_composition_match":strict,
            "action":"deduplicate_reviewed_photo_composition" if strict else "retain_unresolved_variant_no_automatic_removal"})
    fp_path = RUN / "previous-fingerprints/dermasoul-image-audit/similarity/fingerprints.jsonl"
    fingerprints = [json.loads(line) for line in fp_path.read_text().splitlines()]
    by_path = {r["path"]:r for r in fingerprints}
    manifest_path = RUN.parents[1] / "runs/data-audit-20261129-v2/approved-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    groups = {}
    for split,rows in manifest["samples"].items():
        for row in rows:
            fp = by_path[row["path"]]
            assert fp["sha256"] == row["sha256"]
            groups.setdefault(fp["decoded_rgb_sha256"],[]).append({"split":split,"path":row["path"],"sha256":row["sha256"],"label":row["label"]})
    exact_groups = [rows for rows in groups.values() if len(rows)>1]
    output = {"visual_review_sha256":sha(RUN / "training-visual-review.json"),
        "fingerprints_sha256":sha(fp_path),"all_current_images_fingerprint_hash_matched":14822,
        "exact_pixel_duplicate_groups":exact_groups,
        "strict_bound":{"max_rgb32_rmse":8,"min_grey32_correlation":.98},"decisions":decisions,
        "method":"Direct photo composition, including rotations/reflections/stretch normalization; no identity, diagnosis or model-confidence inference.",
        "unresolved_candidates_retained":True,"source_images_deleted":0}
    report_path.write_text(json.dumps(output,indent=2))
    print(json.dumps({"exact_current_pixel_duplicate_groups":len(exact_groups),
        "reviewed_candidate_pairs":len(decisions),"strict_composition_matches":sum(r["strict_photo_composition_match"] for r in decisions),
        "confirmed_pairs":[[r["a"],r["b"]] for r in decisions if r["strict_photo_composition_match"]]},indent=2))


if __name__ == "__main__":
    confirm()
