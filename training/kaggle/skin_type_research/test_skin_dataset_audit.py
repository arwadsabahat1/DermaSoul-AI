import ast
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import audit_skin_dataset as audit
import build_audit_job as builder


class SkinAuditTests(unittest.TestCase):
    def dataset(self, base):
        from PIL import Image, ImageDraw
        for split_index, split in enumerate(("train", "valid", "test")):
            for label_index, label in enumerate(audit.LABELS):
                folder = base / split / label
                folder.mkdir(parents=True)
                for image_index in range(2):
                    number = split_index * 6 + label_index * 2 + image_index
                    image = Image.new("RGB", (140, 144), (number * 11, 35, 230-number * 7))
                    ImageDraw.Draw(image).rectangle((5+number, 20, 70, 80+number), fill=(20, 220-number * 9, 50))
                    image.save(folder / (str(number) + ".png"))
        return base

    def test_content_conflicts_corruption_and_source_preservation(self):
        from PIL import Image, PngImagePlugin
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = self.dataset(root / "dataset")
            shutil.copyfile(data / "train/dry/0.png", data / "test/normal/14.png")
            with Image.open(data / "train/oily/4.png") as image:
                metadata = PngImagePlugin.PngInfo()
                metadata.add_text("description", "Different bytes, identical RGB pixels")
                image.save(data / "valid/oily/10.png", pnginfo=metadata)
            (data / "train/dry/corrupt.png").write_bytes(b"invalid image")
            before = {path.relative_to(data).as_posix(): audit.digest(path) for path in data.rglob("*") if path.is_file()}
            with contextlib.redirect_stdout(io.StringIO()):
                result = audit.run(data, root / "output", expected_count=19)
            self.assertTrue(result["complete"])
            self.assertEqual(result["images_attempted"], 19)
            self.assertEqual(result["images_fingerprinted"], 18)
            self.assertEqual(result["rejected_images"], 1)
            self.assertGreaterEqual(result["conflicting_label_byte_groups"], 1)
            self.assertGreaterEqual(result["cross_split_decoded_groups"], 2)
            after = {path.relative_to(data).as_posix(): audit.digest(path) for path in data.rglob("*") if path.is_file()}
            self.assertEqual(before, after)
            self.assertFalse(result["training_performed"])
            self.assertNotIn("torch", sys.modules)

    def test_root_class_and_output_guards(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = self.dataset(root / "dataset")
            self.assertEqual(audit.find_root(root), data.resolve())
            with self.assertRaises(ValueError):
                audit.run(data, data / "bad-output", expected_count=18)
            (data / "train/unexpected").mkdir()
            with self.assertRaises(ValueError):
                audit.list_images(data)
        self.assertEqual(audit.family_key("test/dry/face_jpg.rf.abcdef123.jpg"), "face_jpg")

    def test_job_is_private_cpu_only_and_contains_no_inference_entrypoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "job"
            source = builder.build(path)
            ast.parse(source)
            metadata = json.loads((path / "kernel-metadata.json").read_text())
            self.assertTrue(metadata["is_private"])
            self.assertFalse(metadata["enable_gpu"])
            self.assertFalse(metadata["enable_internet"])
            self.assertEqual(metadata["dataset_sources"], ["shakyadissanayake/oily-dry-and-normal-skin-types-dataset"])
            self.assertNotIn("torch", sys.modules)


if __name__ == "__main__":
    unittest.main()
