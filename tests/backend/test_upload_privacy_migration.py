import tempfile
import unittest
from unittest import mock
from fastapi import HTTPException
from io import BytesIO
from pathlib import Path
from PIL import Image, PngImagePlugin
from cryptography.exceptions import InvalidTag
from app.scripts.migrate_upload_privacy import migrate, read_backup, restore
from app.config import settings
from app.services.image_storage_service import normalise_image_bytes


class UploadPrivacyMigrationTests(unittest.TestCase):
    def test_dry_run_verified_encrypted_backup_idempotence_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "uploads"; root.mkdir()
            photo = root / "private-photo.png"
            metadata = PngImagePlugin.PngInfo(); metadata.add_text("comment", "private-location")
            Image.new("RGB", (8, 12), "red").save(photo, pnginfo=metadata)
            original = photo.read_bytes()
            self.assertEqual(migrate(root, Path(directory) / "backup"), (1, None))
            self.assertEqual(photo.read_bytes(), original)
            with mock.patch.object(settings, "MAX_IMAGE_PIXELS", 16):
                with self.assertRaises(HTTPException):
                    normalise_image_bytes(original)
                count, backup = migrate(root, Path(directory) / "backup", True)
            self.assertEqual(count, 1)
            self.assertNotIn(b"private-location", backup.read_bytes())
            self.assertNotIn(b"private-photo", backup.read_bytes())
            with Image.open(photo) as image:
                self.assertFalse(image.info)
                self.assertEqual(image.size, (8, 12))
            self.assertEqual(migrate(root, Path(directory) / "backup", True), (0, None))
            self.assertEqual(restore(root, backup), 1)
            self.assertEqual(photo.read_bytes(), original)
            tampered = bytearray(backup.read_bytes()); tampered[-1] ^= 1; backup.write_bytes(tampered)
            with self.assertRaises(InvalidTag):
                read_backup(backup)

    def test_restore_refuses_to_overwrite_a_newer_photo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "uploads"; root.mkdir()
            photo = root / "photo.png"
            metadata = PngImagePlugin.PngInfo(); metadata.add_text("comment", "private")
            Image.new("RGB", (8, 12), "red").save(photo, pnginfo=metadata)
            _, backup = migrate(root, Path(directory) / "backup", True)
            Image.new("RGB", (8, 12), "blue").save(photo)
            newer = photo.read_bytes()
            with self.assertRaises(ValueError):
                restore(root, backup)
            self.assertEqual(photo.read_bytes(), newer)
