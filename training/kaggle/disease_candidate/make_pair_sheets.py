"""Render analytical contact sheets of existing thumbnails for identity review."""
import json
from pathlib import Path
import re


def render(pair_directory, output_directory):
    from PIL import Image, ImageDraw, ImageFont
    source, output = Path(pair_directory), Path(output_directory)
    index = json.loads((source / "index.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 17)
    except OSError:
        font = ImageFont.load_default()
    pages = []
    pairs = index["pairs"]
    for start in range(0, len(pairs), 8):
        group = pairs[start:start + 8]
        sheet = Image.new("RGB", (1000, 240 * len(group)), "white")
        draw = ImageDraw.Draw(sheet)
        for slot, pair in enumerate(group):
            top = slot * 240
            draw.text((15, top + 5), f"Pair {pair['number']:03d}: {pair['a_label']} | {pair['a_split']} (left), {pair['b_split']} (right)",
                      fill="black", font=font)
            for side, left in [("a", 15), ("b", 515)]:
                name = pair[side + "_thumbnail"]
                if not re.fullmatch(r"\d{3}-[ab]\.jpg", name):
                    raise ValueError("Unexpected thumbnail name")
                with Image.open(source / name) as original:
                    image = original.convert("RGB")
                    image.thumbnail((470, 200))
                    sheet.paste(image, (left + (470 - image.width) // 2, top + 32))
            draw.line((0, top + 238, 1000, top + 238), fill="#bbbbbb")
        name = f"pairs-{group[0]['number']:03d}-{group[-1]['number']:03d}.jpg"
        sheet.save(output / name, quality=94)
        pages.append({"image": name, "pairs": [pair["number"] for pair in group]})
    (output / "sheets.json").write_text(json.dumps(pages, indent=2), encoding="utf-8")
    print(json.dumps(pages))
    return pages
