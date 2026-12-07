"""Validate the isolated thumbnail export and prepare numbered review sheets."""
import hashlib
import json
from pathlib import Path
import re
import zipfile

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/clean-v1-20261129"


def prepare_sheets(archive_path):
    draft_bytes = (RUN / "draft-manifest.json").read_bytes()
    draft = json.loads(draft_bytes)
    expected = draft["review_candidates"]
    destination = RUN / "review-images"
    sheets = RUN / "review-sheets"
    if destination.exists() or sheets.exists():
        raise ValueError("Review output already exists; do not overwrite")
    with zipfile.ZipFile(archive_path) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        expected_names = {"index.json"} | {f"{c['review_number']:04d}.jpg" for c in expected}
        if len(names) != len(set(names)) or set(names) != expected_names:
            raise ValueError("Archive has missing, repeated or unexpected entries")
        if sum(info.file_size for info in infos) > 100 * 1024 * 1024:
            raise ValueError("Export exceeds review size budget")
        for info in infos:
            if info.file_size > (5 * 1024 * 1024 if info.filename == "index.json" else 512 * 1024):
                raise ValueError("Unexpectedly large entry")
        index = json.loads(archive.read("index.json"))
        if (index["draft_sha256"] != hashlib.sha256(draft_bytes).hexdigest()
                or index["all_original_image_hashes_verified"] is not True
                or index["all_representatives_exported"] is not True):
            raise ValueError("Export is not bound to this audited draft")
        candidates = index["candidates"]
        for original, exported in zip(expected, candidates, strict=True):
            if exported != {**original, "thumbnail": f"{original['review_number']:04d}.jpg"}:
                raise ValueError("Export changed a source representative")
        destination.mkdir()
        for info in infos:
            (destination / info.filename).write_bytes(archive.read(info))
    sheets.mkdir()
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
    for offset in range(0, len(expected), 30):
        canvas = Image.new("RGB", (1200, 1100), "#e5e7eb")
        draw = ImageDraw.Draw(canvas)
        for slot, candidate in enumerate(expected[offset:offset + 30]):
            number = candidate["review_number"]
            with Image.open(destination / f"{number:04d}.jpg") as thumb:
                if thumb.width > 360 or thumb.height > 360:
                    raise ValueError("Unexpected thumbnail dimensions")
                thumb.thumbnail((198, 198))
                x, y = (slot % 6) * 200, (slot // 6) * 220
                canvas.paste(thumb, (x + (200 - thumb.width) // 2, y))
                draw.text((x + 5, y + 198), f"{number:04d}", fill="black", font=font)
        canvas.save(sheets / f"{offset:04d}-{min(offset + 29, len(expected) - 1):04d}.jpg", quality=92)
    result = {"archive_sha256": hashlib.file_digest(Path(archive_path).open("rb"), "sha256").hexdigest(),
              "index_sha256": hashlib.sha256((destination / "index.json").read_bytes()).hexdigest(),
              "draft_sha256": index["draft_sha256"], "verified_representatives": len(expected),
              "sheets_created": (len(expected) + 29) // 30,
              "review_complete": False, "training_performed": False}
    (RUN / "export-verification.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    prepare_sheets(RUN / "review-export-results/b1-complete-review.zip")
