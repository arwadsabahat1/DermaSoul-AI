"""Synthetic image-audit checks; no Torch or real dataset download."""
import hashlib
import json
from pathlib import Path
import random
import tempfile
import unittest
import zipfile

import audit_image_similarity as audit
import train_candidate as trainer


class SimilarityTests(unittest.TestCase):
    def test_index_covers_any_twelve_bit_change(self):
        generator = random.Random(7)
        for _ in range(100):
            value = generator.getrandbits(256)
            modified = value
            for bit in generator.sample(range(256), 12):
                modified ^= 1 << bit
            self.assertTrue(set(audit.bands256(value)) & set(audit.bands256(modified)))

    def test_secondary_verification_rejects_shape_and_colour_mismatches(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "image.png"
            image = Image.new("RGB", (32, 32))
            image.putdata([(x * 7, y * 7, (x + y) * 3) for y in range(32) for x in range(32)])
            image.save(path)
            with path.open("rb") as stream:
                features = audit.fingerprints(stream)
            with path.open("rb") as stream, self.assertRaises(ValueError):
                audit.fingerprints(stream, max_pixels=100)
            self.assertIsNotNone(audit.verify_pair(features, features))
            self.assertIsNone(audit.verify_pair(features, {**features, "size": (64, 32)}))
            self.assertIsNone(audit.verify_pair(features, {**features, "rgb": bytes([255] * len(features["rgb"]))}))

    def test_zip_and_directory_find_cross_split_decoded_matches_without_mutation(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            data = base / "data"
            paths = [data / "train/a.png", data / "train/b.bmp", data / "test/c.png"]
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
            image = Image.new("RGB", (32, 32))
            image.putdata([(x * 7, y * 7, (x + y) * 3) for y in range(32) for x in range(32)])
            for path in paths:
                image.save(path)
            rows = [{"path": path.relative_to(data).as_posix(), "sha256": trainer.digest(path),
                     "label": "Acne", "label_index": 0} for path in paths]
            manifest = {"labels": trainer.LABELS,
                        "samples": {"train": [rows[0]], "validation": [rows[1]], "test": [rows[2]]}}
            manifest_path = base / "manifest.json"
            trainer.write_json(manifest_path, manifest)
            before = [path.read_bytes() for path in paths]
            archive_path = base / "data.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for path in paths:
                    archive.write(path, "prefix/" + path.relative_to(data).as_posix())
            for source, output in [(data, base / "directory-results"), (archive_path, base / "zip-results")]:
                result = audit.run(source, manifest_path, output)
                self.assertTrue(result["complete"])
                self.assertEqual(result["images_verified"], 3)
                self.assertEqual(len(result["identical_decoded_pixel_pairs"]), 3)
                self.assertEqual(result["strict_perceptual_candidates"], [])
            self.assertEqual(before, [path.read_bytes() for path in paths])
            self.assertEqual(trainer.digest(manifest_path), hashlib.sha256(manifest_path.read_bytes()).hexdigest())
            rows[0]["sha256"] = "changed"
            trainer.write_json(manifest_path, manifest)
            with self.assertRaises(ValueError):
                audit.run(data, manifest_path, base / "bad-results")

    def test_archive_traversal_and_ambiguous_roots_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "bad.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("../escape.jpg", b"no")
            with zipfile.ZipFile(path) as archive, self.assertRaises(ValueError):
                audit.find_prefix(archive, [{"path": "train/a.jpg"}])


if __name__ == "__main__":
    unittest.main()
