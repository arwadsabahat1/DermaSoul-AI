"""Find conservative transformed-photo links using bounded 240px previews only.

No biometric features, person identification, labels or model predictions are used.
These are grouping candidates, not claims that every match is a duplicate.
"""
import hashlib
import io
import json
from pathlib import Path
import zipfile

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/faceskintype-curation-20261201"


def main():
    import numpy as np
    from PIL import Image
    out = RUN / "thumbnail-transform-links.json"
    if out.exists():
        raise FileExistsError("Preserve previous transform audit")
    draft = json.loads((RUN / "curation-draft.json").read_text())
    rows = [r for r in draft["source_rows"] if r["label"] in {"dry", "normal", "oily"}]
    unique = {}
    for r in rows:
        unique.setdefault(r["sha256"], r)
    rows = list(unique.values())
    # Normalizing spatial size detects stretched exports without using colour as
    # a skin label or exclusion criterion. D4 transforms address rotations/flips.
    features = []
    with zipfile.ZipFile(HERE / "runs/faceskintype-audit-20261201/retrieved/b1-kaggle-candidate-audit.zip") as z, zipfile.ZipFile(RUN / "highres-results/b1-highres-audit.zip") as high:
        for r in rows:
            raw = high.read(r["thumbnail"]) if r["number"] in {1571, 2074} else z.read("audit/thumbnails/" + r["thumbnail"])
            with Image.open(io.BytesIO(raw)) as im:
                assert im.width <= 240 and im.height <= 240
                image = im.convert("RGB")
            variants = []
            for mirrored in [False, True]:
                for turn in range(4):
                    rotated = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirrored else image.copy()
                    if turn:
                        rotated = rotated.transpose([None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270][turn])
                    grey = rotated.convert("L")
                    pixels = list(grey.resize((17, 16), Image.Resampling.LANCZOS).getdata())
                    bits = 0
                    for y in range(16):
                        for x in range(16):
                            bits = (bits << 1) | (pixels[y*17+x] > pixels[y*17+x+1])
                    rgb = np.asarray(rotated.resize((16,16), Image.Resampling.LANCZOS), dtype=np.float32)
                    flat = np.asarray(grey.resize((16,16), Image.Resampling.LANCZOS), dtype=np.float32).reshape(-1)
                    flat -= flat.mean()
                    norm = float(np.linalg.norm(flat))
                    variants.append((bits, rgb, flat / norm if norm else flat))
            features.append(variants)
    links = []
    for i, transforms in enumerate(features):
        for j in range(i):
            target_hash, target_rgb, target_grey = features[j][0]
            for transformation, (bits, rgb, grey) in enumerate(transforms):
                distance = (bits ^ target_hash).bit_count()
                if distance > 20:
                    continue
                rmse = float(np.sqrt(np.mean((rgb-target_rgb)**2)))
                correlation = float(np.dot(grey, target_grey))
                if rmse <= 20 and correlation >= .95:
                    links.append({"a": rows[i]["number"], "b": rows[j]["number"],
                                  "d4_transform": transformation, "dhash256_distance": distance,
                                  "rgb16_rmse": rmse, "grey_correlation": correlation,
                                  "confirmed_duplicate": False})
                    break
    out.write_text(json.dumps({"method": "D4 spatial thumbnail similarity; conservative grouping only, no identity inference",
        "draft_sha256": hashlib.sha256((RUN/'curation-draft.json').read_bytes()).hexdigest(),
        "max_preview_pixels": 57600, "max_distance": 20, "max_rgb_rmse": 20,
        "min_grey_correlation": .95, "byte_distinct_target_images": len(rows), "links": links}, indent=2))
    print(json.dumps({"thumbnail_rows": len(rows), "conservative_links": len(links), "torch_loaded": False}))


if __name__ == "__main__":
    main()
