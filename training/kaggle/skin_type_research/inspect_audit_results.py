"""Safely unpack audit reports/thumbnails and prepare sample contact sheets."""
import json
from pathlib import Path, PurePosixPath
import re
import zipfile


def prepare(run):
    from PIL import Image, ImageDraw, ImageFont
    run = Path(run)
    archive = run / "results/dermasoul-b1-dataset-audit.zip"
    output = run / "extracted"
    output.mkdir(exist_ok=False)
    with zipfile.ZipFile(archive) as stored:
        entries = stored.infolist()
        if len(entries) > 1000 or sum(row.file_size for row in entries) > 100 * 1024 * 1024:
            raise ValueError("Unexpected audit archive size")
        for row in entries:
            path = PurePosixPath(row.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in row.filename:
                raise ValueError("Unsafe audit archive path")
            # Preserve reports and bounded thumbnails only. Never extract or
            # execute Python sources included in a remote archive.
            if not row.filename.startswith("audit/") or path.suffix not in {".json", ".jpg"}:
                continue
            if row.file_size > (15 * 1024 * 1024 if path.suffix == ".json" else 512 * 1024):
                raise ValueError("Unexpected report or thumbnail size")
            target = output.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with stored.open(row) as source, target.open("xb") as destination:
                while block := source.read(65536):
                    destination.write(block)
    source = output / "audit/sample-review"
    index = json.loads((source / "index.json").read_text())
    sheets = run / "sample-sheets"
    sheets.mkdir(exist_ok=False)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
    for start in range(0, len(index["images"]), 12):
        members = index["images"][start:start+12]
        sheet = Image.new("RGB", (1020, 370 * ((len(members)+2)//3)), "white")
        draw = ImageDraw.Draw(sheet)
        for slot, row in enumerate(members):
            name = row["thumbnail"]
            if not re.fullmatch(r"\d{3}\.jpg", name):
                raise ValueError("Unexpected thumbnail name")
            left, top = (slot % 3) * 340, (slot // 3) * 370
            draw.text((left+8, top+5), f"{start+slot:03d}: {row['label']} | {row['split']}", fill="black", font=font)
            with Image.open(source / name) as photo:
                photo.thumbnail((320, 320))
                sheet.paste(photo, (left+10+(320-photo.width)//2, top+32))
        sheet.save(sheets / f"samples-{start:03d}-{start+len(members)-1:03d}.jpg", quality=92)
    print(json.dumps(json.loads((output / "audit/audit-summary.json").read_text()), indent=2))


if __name__ == "__main__":
    prepare(Path(__file__).resolve().parent / "runs/audit-20261129")
