"""Reproducible, image-blind grouping and bounded-thumbnail visual-review preparation.

This module never loads Torch, changes sources, or decides clinical skin labels.
Perceptual links are conservatively grouped, not asserted to be duplicates.
"""
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path
import zipfile

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/faceskintype-curation-20261201"
AUDIT = HERE / "runs/faceskintype-audit-20261201"
LABELS = ["dry", "normal", "oily"]


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")


class Union:
    def __init__(self, keys):
        self.parent = {k: k for k in keys}

    def find(self, k):
        if self.parent[k] != k:
            self.parent[k] = self.find(self.parent[k])
        return self.parent[k]

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def prepare(*, transform_links=False):
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    destination = RUN / ("review-v2" if transform_links else "review")
    if destination.exists():
        raise FileExistsError("Do not overwrite a previous review")
    archive_path = AUDIT / "retrieved/b1-kaggle-candidate-audit.zip"
    assert sha(archive_path) == "3515781f9df78f09b74ad23cee6d34a24143e0bb417a122d7fa54528bbd75efd"
    supplement_path = RUN / "highres-results/b1-highres-audit.zip"
    with zipfile.ZipFile(archive_path) as archive, zipfile.ZipFile(supplement_path) as supplement:
        extra = json.loads(supplement.read("index.json"))
        assert extra["complete"] and not extra["torch_loaded"]
        plan = json.loads((RUN / "highres-job/experiment-plan.json").read_text())
        assert plan == extra["plan"]
        submitted = RUN / "highres-submission/dermasoul-b1-highres-audit-20261201.py"
        assert sha(submitted) == sha(RUN / "highres-job/highres_audit.py")
        metadata = json.loads((RUN / "highres-submission/kernel-metadata.json").read_text())
        assert metadata["is_private"] and not metadata["enable_gpu"] and not metadata["enable_internet"]
        assert metadata["dataset_sources"] == ["muttaqin1113/faceskintype"]
        for name, checksum in plan["source_hashes"].items():
            assert hashlib.sha256(supplement.read("scripts/" + name)).hexdigest() == checksum
        all_rows = json.loads(archive.read("audit/index.json"))["images"]
        patched = {row["number"]: row for row in extra["images"]}
        assert set(patched) == {1571, 2074}
        for number, updated in patched.items():
            assert all_rows[number]["sha256"] == updated["sha256"]
            assert all_rows[number]["path"] == updated["path"]
            all_rows[number] = updated
        rows = [r for r in all_rows if r["label"] in LABELS]
        assert len(rows) == 1945 and all(r.get("decoded_rgb_sha256") and r.get("thumbnail") for r in rows)
        prior_path = HERE / "runs/audit-20261129/extracted/audit/manifest.json"
        assert sha(prior_path) == "b381a159f531b47d08215f7fce2205ec57f050d9c3c6bdfecc0b61130025b500"
        prior = json.loads(prior_path.read_text())["rows"]
        current = {f"c:{r['number']:05d}": r for r in rows}
        previous = {"p:" + r["path"]: r for r in prior}
        nodes = {**current, **previous}
        union = Union(nodes)
        edges = []

        def link(a, b, kind):
            union.join(a, b)
            edges.append({"a": a, "b": b, "kind": kind})

        for field in ["sha256", "decoded_rgb_sha256", "filename_family"]:
            lookup = {}
            for key, row in nodes.items():
                value = row.get(field)
                if not value:
                    continue
                if value in lookup:
                    link(key, lookup[value], field)
                else:
                    lookup[value] = key
        # Reuse the prior audited source groups, including all excluded material.
        prior_draft = json.loads((HERE / "runs/clean-v1-20261129/draft-manifest.json").read_text())
        for group in prior_draft["quarantined_groups"] + prior_draft["review_candidates"]:
            paths = group.get("member_paths") or [r["path"] for r in group["members"]]
            members = ["p:" + path for path in paths]
            for member in members[1:]:
                link(members[0], member, "previous_audited_source_group")
        old_review = {g["review_number"]: g for g in prior_draft["review_candidates"]}
        additional = json.loads((HERE / "runs/clean-v1-20261129/additional-source-review.json").read_text())
        for decision in additional["decisions"]:
            if decision["verdict"] in {"confirmed_same_photo", "unresolved_photo_overlap"}:
                a = "p:" + old_review[decision["a"]]["representative"]["path"]
                b = "p:" + old_review[decision["b"]]["representative"]["path"]
                link(a, b, "previous_visual_" + decision["verdict"])
        # All candidate perceptual links are conservatively grouped. This can
        # over-group unrelated photos, but cannot put a known link in two splits.
        for pair in json.loads(archive.read("audit/perceptual-pairs.json")):
            a, b = f"c:{pair['a']:05d}", f"c:{pair['b']:05d}"
            if a in current and b in current:
                link(a, b, "conservative_perceptual_candidate_not_proven_duplicate")
        for match in json.loads(archive.read("audit/prior-overlap.json")):
            a = f"c:{match['number']:05d}"
            if a in current:
                for path in match["prior_paths"]:
                    link(a, "p:" + path, "prior_" + match["kind"])
        if transform_links:
            transformed = json.loads((RUN / "thumbnail-transform-links.json").read_text())
            assert transformed["draft_sha256"] == sha(RUN / "curation-draft.json")
            for pair in transformed["links"]:
                link(f"c:{pair['a']:05d}", f"c:{pair['b']:05d}", "conservative_D4_thumbnail_link")
        by_group = defaultdict(list)
        for key in nodes:
            by_group[union.find(key)].append(key)
        groups, quarantined = [], []
        for keys in by_group.values():
            members = [nodes[k] for k in keys if k.startswith("c:")]
            if not members:
                continue
            old = [nodes[k] for k in keys if k.startswith("p:")]
            labels = {r["label"] for r in members + old}
            members.sort(key=lambda r: (-min(r["width"], r["height"], 640), -min(r["width"] * r["height"], 640*640), r["sha256"], r["path"]))
            group = {"group_id": hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest(),
                     "representative": members[0], "members": members,
                     "member_paths": sorted(r["path"] for r in members),
                     "prior_paths": sorted(r["path"] for r in old),
                     "prior_dataset_linked": bool(old), "source_labels": sorted(labels)}
            if len(labels) != 1:
                group["reason"] = "conflicting_source_labels_no_clinical_relabelling"
                quarantined.append(group)
            else:
                groups.append(group)
        # Sorting does not use class labels or any model outcomes.
        groups.sort(key=lambda g: g["representative"]["number"])
        for number, group in enumerate(groups):
            group["review_number"] = number
        destination.mkdir()
        (destination / "thumbnails").mkdir()
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
        pages = []
        for start in range(0, len(groups), 48):
            sheet = Image.new("RGB", (1440, 1200), "#eef0f3")
            draw = ImageDraw.Draw(sheet)
            for position, group in enumerate(groups[start:start+48]):
                r = group["representative"]
                raw = supplement.read(r["thumbnail"]) if r["number"] in patched else archive.read("audit/thumbnails/" + r["thumbnail"])
                (destination / "thumbnails" / f"{group['review_number']:04d}.jpg").write_bytes(raw)
                with Image.open(io.BytesIO(raw)) as image:
                    assert image.width <= 240 and image.height <= 240
                    thumb = ImageOps.contain(image.convert("RGB"), (175, 170))
                x, y = (position % 8) * 180, (position // 8) * 200
                sheet.paste(thumb, (x + (180-thumb.width)//2, y+24))
                draw.text((x+6, y+2), f"{group['review_number']:04d}", font=font, fill="black")
            filename = f"sheet-{start//48:02d}.jpg"
            sheet.save(destination / filename, quality=94)
            pages.append({"file": filename, "sha256": sha(destination / filename),
                          "numbers": [g["review_number"] for g in groups[start:start+48]]})
        draft = {"status": "AWAITING_ALL_REPRESENTATIVE_REVIEW", "source_dataset": "muttaqin1113/faceskintype",
                 "labels": LABELS, "source_rows": all_rows, "groups": groups, "initial_quarantine": quarantined,
                 "links": edges, "pages": pages, "non_target_acne_images": 868,
                 "source_archive_sha256": sha(archive_path), "highres_archive_sha256": sha(supplement_path),
                 "grouping_note": "Conservative source-relatedness grouping, not person identification; patient independence unverified.",
                 "clinical_labels_verified": False, "source_images_modified": False}
        save(RUN / ("curation-draft-v2.json" if transform_links else "curation-draft.json"), draft)
        print(json.dumps({"target_raw_images": len(rows), "review_representatives": len(groups),
                          "initial_conflict_groups": len(quarantined), "pages": len(pages),
                          "review_class_counts": dict(Counter(g["representative"]["label"] for g in groups)),
                          "prior_linked_representatives": sum(g["prior_dataset_linked"] for g in groups)}))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--transform-links", action="store_true")
    prepare(transform_links=parser.parse_args().transform_links)
