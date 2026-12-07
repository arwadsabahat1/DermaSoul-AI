import io
import hashlib
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
import zipfile

import audit_roboflow_candidate as audit


def picture(size=(224, 224), metadata=False):
    from PIL import Image, ImageDraw, PngImagePlugin
    image = Image.new("RGB", size, (118, 55, 32))
    draw = ImageDraw.Draw(image)
    for x in range(12, size[0], 17):
        draw.line((x, 0, size[0]-x, size[1]-1), fill=(x % 255, 210, 95), width=3)
    output = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    if metadata:
        info.add_text("note", "Same pixels, different file bytes")
    image.save(output, format="PNG", pnginfo=info)
    return output.getvalue()


class CandidateAuditTests(unittest.TestCase):
    def test_unsplit_source_labels_preserve_acne_as_a_separate_non_target(self):
        mapping = {"kering": "dry", "normal": "normal", "berminyak": "oily", "berjerawat": "acne"}
        with tempfile.TemporaryDirectory() as temporary:
            dataset = Path(temporary) / "candidate.zip"
            with zipfile.ZipFile(dataset, "w") as archive:
                for folder in mapping:
                    archive.writestr(f"face skin type/{folder}/example.png", picture())
            with zipfile.ZipFile(dataset) as archive:
                rows = audit.inventory(archive, class_aliases=mapping, allow_unsplit_class_folders=True)
            self.assertEqual({row["label"] for row in rows}, {"dry", "normal", "oily", "acne"})
            self.assertTrue(all(row["split"] == "unspecified" for row in rows))
            self.assertEqual(next(row for row in rows if row["source_label"] == "berjerawat")["label"], "acne")
            bad_mapping = {**mapping, "berjerawat": "oily"}
            with zipfile.ZipFile(dataset) as archive, self.assertRaises(ValueError):
                audit.inventory(archive, class_aliases=bad_mapping, allow_unsplit_class_folders=True)

    def test_csv_labels_preserve_mapping_and_bind_to_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            dataset = Path(temporary) / "candidate.zip"
            header = "filename,normal,combination,oily,dry\n"
            with zipfile.ZipFile(dataset, "w") as archive:
                archive.writestr("train/_classes.csv", header + "a.png,0,0,0,1\nb.png,1,0,0,0\n")
                archive.writestr("valid/_classes.csv", header + "c.png,0,0,1,0\n")
                archive.writestr("test/_classes.csv", header + "d.png,0,1,0,0\n")
                for split, filename in [("train", "a.png"), ("train", "b.png"),
                                        ("valid", "c.png"), ("test", "d.png")]:
                    archive.writestr(f"{split}/{filename}", picture())
            before = audit.digest(dataset)
            with zipfile.ZipFile(dataset) as archive:
                rows = audit.inventory(archive)
            self.assertEqual({r["path"]: r["label"] for r in rows}, {
                "train/a.png": "dry", "train/b.png": "normal", "valid/c.png": "oily", "test/d.png": "combination"})
            self.assertEqual(next(r for r in rows if r["path"] == "valid/c.png")["split"], "validation")
            self.assertTrue(all(len(r["label_source_sha256"]) == 64 for r in rows))
            self.assertEqual(audit.digest(dataset), before)

    def test_csv_rejects_ambiguous_labels_or_unmatched_image_references(self):
        good = "filename,dry,normal,oily,combination\na.png,1,0,0,0\nb.png,0,1,0,0\nc.png,0,0,1,0\nd.png,0,0,0,1\n"
        cases = [good.replace("a.png,1,0,0,0", "a.png,1,1,0,0"),
                 good.replace("a.png,1,0,0,0", "a.png,0,0,0,0"),
                 good.replace("a.png,1,0,0,0", "a.png,NaN,0,0,0"),
                 good.replace("a.png,1,0,0,0", "a.png,1,0,0"),
                 good.replace("a.png", "../a.png"), good.replace("a.png", "missing.png"),
                 good + "a.png,1,0,0,0\n", good.replace("d.png,0,0,0,1\n", ""),
                 good.replace("dry,normal", "dry,dry")]
        for content in cases:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as temporary:
                dataset = Path(temporary) / "candidate.zip"
                with zipfile.ZipFile(dataset, "w") as archive:
                    archive.writestr("train/_classes.csv", content)
                    for filename in ("a.png", "b.png", "c.png", "d.png"):
                        archive.writestr(f"train/{filename}", picture())
                with zipfile.ZipFile(dataset) as archive, self.assertRaises(ValueError):
                    audit.inventory(archive)

    def test_duplicate_conflicts_overlap_corruption_and_source_preservation(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            dataset = base / "candidate.zip"
            with zipfile.ZipFile(dataset, "w") as archive:
                archive.writestr("train/dry/photo.png", picture())
                archive.writestr("test/normal/photo.png", picture())
                archive.writestr("valid/oily/metadata.png", picture(metadata=True))
                archive.writestr("train/combination/other.png", picture((250, 251)))
                archive.writestr("train/dry/corrupt.png", b"not a photograph")
                archive.writestr("instructions.py", "raise RuntimeError('Never execute dataset scripts')")
            features = audit.fingerprints(io.BytesIO(picture((640, 640))))
            reference = base / "reference.json"
            reference.write_text(json.dumps({"labels": audit.APP_CLASSES, "rows": [{
                "path": "test/normal/photo.png", "label": "normal", "split": "test",
                "sha256": hashlib.sha256(picture()).hexdigest(),
                "decoded_rgb_sha256": features["pixels"], "filename_family": "photo",
                "dhash256": f"{features['dhash256']:064x}"}]}))
            before = audit.digest(dataset)
            summary = audit.audit(dataset, reference, base / "evidence", expected_count=5,
                                  expected_reference_sha256=audit.digest(reference))
            self.assertTrue(summary["inventory_complete"])
            self.assertEqual(summary["class_counts"], {"normal": 1, "dry": 2, "combination": 1, "oily": 1})
            self.assertEqual(summary["byte_duplicate_groups"], 1)
            self.assertEqual(summary["cross_label_byte_groups"], 1)
            self.assertEqual(summary["decoded_duplicate_groups"], 1)
            groups = json.loads((base / "evidence/duplicate-groups.json").read_text())
            self.assertEqual(len(groups["decoded"][0]["numbers"]), 3)
            self.assertEqual(summary["decode_or_resource_failures"], 1)
            self.assertEqual(summary["images_matching_prior_bytes"], 2)
            self.assertEqual(summary["three_class_raw_images"], 4)
            self.assertEqual(summary["combination_raw_images"], 1)
            self.assertFalse(summary["ready_for_training"])
            self.assertFalse(summary["clinical_labels_verified"])
            self.assertEqual(summary["automatic_exclusions"], 0)
            self.assertEqual(audit.digest(dataset), before)
            self.assertNotIn("torch", sys.modules)
            self.assertNotIn("app", sys.modules)
            self.assertFalse((base / "instructions.py").exists())

    def test_rejects_zip_traversal_case_collisions_and_symlinks_before_output(self):
        for names in [("../train/dry/a.png",), ("train/dry/a.png", "TRAIN/DRY/A.PNG"),
                      ("C:/train/dry/a.png",), ("train\\dry\\a.png",), ("symlink",)]:
            with self.subTest(names=names), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "candidate.zip"
                with zipfile.ZipFile(path, "w") as archive:
                    for name in names:
                        if name == "symlink":
                            info = zipfile.ZipInfo("train/dry/symlink.png")
                            info.create_system = 3
                            info.external_attr = (stat.S_IFLNK | 0o777) << 16
                            archive.writestr(info, "../../outside")
                        else:
                            archive.writestr(name, b"image")
                with zipfile.ZipFile(path) as archive, self.assertRaises(ValueError):
                    audit.inventory(archive)

    def test_rejects_unknown_labels_and_changed_reference(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            dataset = base / "candidate.zip"
            with zipfile.ZipFile(dataset, "w") as archive:
                archive.writestr("train/acne/example.png", picture())
            with zipfile.ZipFile(dataset) as archive, self.assertRaises(ValueError):
                audit.inventory(archive)
            reference = base / "reference.json"
            reference.write_text('{}')
            with self.assertRaisesRegex(ValueError, "manifest changed"):
                audit.audit(dataset, reference, base / "evidence", expected_reference_sha256="0" * 64)
            self.assertFalse((base / "evidence").exists())

    def test_resized_previous_photo_is_review_candidate_not_confirmed_duplicate(self):
        from PIL import Image
        original = Image.open(io.BytesIO(picture((640, 640)))).convert("RGB")
        resized = io.BytesIO()
        original.resize((224, 224), Image.Resampling.LANCZOS).save(resized, format="PNG")
        prior_features = audit.fingerprints(io.BytesIO(picture((640, 640))))
        candidate_features = audit.fingerprints(io.BytesIO(resized.getvalue()))
        self.assertNotEqual(prior_features["pixels"], candidate_features["pixels"])
        self.assertLessEqual((prior_features["dhash256"] ^ candidate_features["dhash256"]).bit_count(), 12)
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            reference = base / "reference.json"
            reference.write_text(json.dumps({"labels": audit.APP_CLASSES, "rows": [{
                "path": "train/dry/old.png", "label": "dry", "split": "train", "sha256": "0"*64,
                "decoded_rgb_sha256": prior_features["pixels"], "filename_family": "old",
                "dhash256": f"{prior_features['dhash256']:064x}"}]}))
            dataset = base / "candidate.zip"
            with zipfile.ZipFile(dataset, "w") as archive:
                for label in sorted(audit.CLASSES):
                    archive.writestr(f"train/{label}/new.png", resized.getvalue())
            summary = audit.audit(dataset, reference, base / "evidence", expected_count=4)
            self.assertEqual(summary["images_matching_prior_bytes"], 0)
            self.assertEqual(summary["images_matching_prior_decoded_pixels"], 0)
            self.assertEqual(summary["images_with_prior_perceptual_candidates"], 4)
            self.assertFalse(summary["patient_independence_verified"])


if __name__ == "__main__":
    unittest.main()
