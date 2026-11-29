"""Private preview generation uses temporary storage, never patient uploads."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image
from fastapi import HTTPException
from app.config import settings
from app.services.image_storage_service import delete_uploaded_image, get_image_thumbnail


class ThumbnailTests(unittest.TestCase):
    def test_thumbnail_drops_metadata_and_preserves_orientation(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(settings, "UPLOAD_DIR", directory):
            original = Path(directory) / "sample.jpg"
            exif = Image.Exif(); exif[274] = 6; exif[315] = "Private synthetic patient"
            Image.new("RGB", (800, 400), "teal").save(original, exif=exif)
            source = original.read_bytes()
            thumbnail = get_image_thumbnail(original)
            with Image.open(thumbnail) as image:
                self.assertEqual(image.size, (192, 384))
                self.assertFalse(image.getexif())
            self.assertNotIn(b"Private", thumbnail.read_bytes())
            self.assertEqual(original.read_bytes(), source)

    def test_thumbnail_is_small_cached_and_removed_with_original(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(settings, "UPLOAD_DIR", directory):
            original = Path(directory) / "sample.png"
            Image.new("RGB", (1600, 1200), "teal").save(original)
            original_bytes = original.read_bytes()
            thumbnail = get_image_thumbnail(original)
            with Image.open(thumbnail) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (384, 288))
                self.assertFalse(image.getexif())
            self.assertEqual(original.read_bytes(), original_bytes)
            stamp = thumbnail.stat().st_mtime_ns
            self.assertEqual(get_image_thumbnail(original).stat().st_mtime_ns, stamp)
            delete_uploaded_image(original.name)
            self.assertFalse(original.exists())
            self.assertFalse(thumbnail.exists())

    def test_outside_paths_invalid_images_and_failed_writes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(settings, "UPLOAD_DIR", directory):
            root = Path(directory)
            with self.assertRaises(HTTPException): get_image_thumbnail(root.parent / "outside.png")
            broken = root / "broken.png"; broken.write_bytes(b"invalid")
            with self.assertRaises(HTTPException): get_image_thumbnail(broken)
            original = root / "sample.png"
            Image.new("RGB", (800, 600), "teal").save(original)
            with mock.patch("app.services.image_storage_service.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(HTTPException): get_image_thumbnail(original)
            self.assertEqual(list((root / ".thumbnails").iterdir()), [])


if __name__ == "__main__": unittest.main()
