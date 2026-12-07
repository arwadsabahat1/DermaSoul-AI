"""Verify a private training-only preview export and build blinded review sheets."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import zipfile

from build_training_quality_export import RUN, sha


def inspect():
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    out = RUN / "review"
    if out.exists():
        raise FileExistsError("Preserve previous visual-review material")
    source = RUN / "review-submission/dermasoul-b3-training-review-20261201.py"
    assert sha(source) == sha(RUN / "review-job/export_review.py")
    metadata = json.loads((RUN / "review-submission/kernel-metadata.json").read_text())
    assert metadata["is_private"] and not metadata["enable_gpu"] and not metadata["enable_internet"]
    assert metadata["kernel_sources"] == ["arwadsabahat/dermasoul-b3-suitability-20261201"]
    selection = json.loads((RUN / "review-selection.json").read_text())
    archive_path = RUN / "review-results/b3-training-review.zip"
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        assert len(members) <= 700 and sum(r.file_size for r in members) <= 64*1024*1024
        names = set()
        for r in members:
            p = PurePosixPath(r.filename)
            assert p.name == r.filename and ":" not in r.filename and "\\" not in r.filename
            assert r.filename.casefold() not in names and r.file_size <= 4*1024*1024
            assert (r.external_attr >> 16) & 0o170000 != 0o120000
            names.add(r.filename.casefold())
        assert archive.testzip() is None
        index = json.loads(archive.read("index.json"))
        assert index["complete"] and not index["torch_loaded"] and index["plan"] == selection["plan"]
        rows = index["rows"]
        assert len(rows) == 561 and len(rows) == len(selection["rows"])
        assert names == {"index.json"} | {r["thumbnail"].casefold() for r in rows}
        out.mkdir()
        (out / "thumbnails").mkdir()
        for number, (original, row) in enumerate(zip(selection["rows"], rows, strict=True)):
            assert all(row[k] == value for k, value in original.items()) and row["split"] == "train"
            raw = archive.read(row["thumbnail"])
            assert hashlib.sha256(raw).hexdigest() == row["thumbnail_sha256"]
            with Image.open(io.BytesIO(raw)) as im:
                assert im.width <= 320 and im.height <= 320
            (out / "thumbnails" / f"{number:04d}.jpg").write_bytes(raw)
            row["review_number"] = number
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
        pages = []
        for start in range(0, len(rows), 36):
            sheet = Image.new("RGB", (1320,1440), "#eef0f3")
            draw = ImageDraw.Draw(sheet)
            for i, row in enumerate(rows[start:start+36]):
                with Image.open(out / "thumbnails" / f"{row['review_number']:04d}.jpg") as image:
                    thumbnail = ImageOps.contain(image.convert("RGB"), (214,210))
                x, y = (i % 6)*220, (i//6)*240
                sheet.paste(thumbnail, (x+(220-thumbnail.width)//2,y+25))
                draw.text((x+5,y+3), f"{row['review_number']:04d}", fill="black", font=font)
            file = out / f"sheet-{start//36:02d}.jpg"
            sheet.save(file,quality=94)
            pages.append({"file":file.name,"sha256":sha(file),"numbers":[r["review_number"] for r in rows[start:start+36]]})
        (out / "index.json").write_text(json.dumps({"rows":rows,"pages":pages,"plan":index["plan"],
            "source_archive_sha256":sha(archive_path),"all_source_rows_training_only":True,
            "complete_visual_review":False,"application_changed":False},indent=2))
        print(json.dumps({"training_previews_verified":len(rows),"pages":len(pages),"models_loaded":False}))


if __name__ == "__main__":
    inspect()
