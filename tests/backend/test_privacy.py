import io
import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image, PngImagePlugin
from fastapi import HTTPException
from app.config import settings
from app.services.image_storage_service import normalise_image_bytes, save_uploaded_image_bytes
from app.services.image_validation_service import open_and_validate_image
from app.services.notification_service import send_high_risk_alert_email
from app.services.privacy_logging import PrivacyFormatter
from app.services.trace_service import log_trace_event


class PrivacyTests(unittest.TestCase):
    def test_jpeg_metadata_is_removed_and_orientation_is_preserved(self):
        image = Image.new("RGB", (160, 240), "teal")
        exif = Image.Exif(); exif[315] = "Private patient name"; exif[270] = "Private location"; exif[274] = 6
        source = io.BytesIO(); image.save(source, format="JPEG", exif=exif)
        clean, extension = normalise_image_bytes(source.getvalue())
        result = Image.open(io.BytesIO(clean))
        self.assertEqual(extension, "jpg"); self.assertEqual(result.size, (240, 160)); self.assertEqual(len(result.getexif()), 0)
        self.assertNotIn(b"Private", clean)
        self.assertEqual(open_and_validate_image(source.getvalue()).size, result.size)

    def test_png_text_is_removed_without_changing_pixels_or_dimensions(self):
        image = Image.new("RGB", (160, 160), (12, 104, 63))
        metadata = PngImagePlugin.PngInfo(); metadata.add_text("Patient", "Private name"); metadata.add_text("Location", "Private GPS")
        source = io.BytesIO(); image.save(source, format="PNG", pnginfo=metadata)
        clean, extension = normalise_image_bytes(source.getvalue())
        result = Image.open(io.BytesIO(clean))
        self.assertEqual(extension, "png"); self.assertEqual(result.tobytes(), image.tobytes()); self.assertFalse(result.info)

    def test_atomic_storage_uses_real_format_and_cleans_failed_files(self):
        source = io.BytesIO(); Image.new("RGB", (160, 160), "teal").save(source, format="PNG")
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(settings, "UPLOAD_DIR", directory):
            filename, stored = save_uploaded_image_bytes(source.getvalue(), "patient-private-name.jpg")
            self.assertTrue(filename.endswith(".png")); self.assertNotIn("patient", filename)
            self.assertEqual(Image.open(stored).format, "PNG")
            with mock.patch("app.services.image_storage_service.os.replace", side_effect=OSError("Disk full")):
                with self.assertRaises(OSError): save_uploaded_image_bytes(source.getvalue(), "photo.png")
            self.assertEqual([path.name for path in Path(directory).iterdir()], [filename])
            with self.assertRaises(HTTPException): save_uploaded_image_bytes(b"bad image", "photo.png")
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_clinical_email_contains_no_condition_or_risk(self):
        with mock.patch("app.services.notification_service.send_email", return_value=True) as mail:
            self.assertTrue(send_high_risk_alert_email("patient@example.org", "case-id", "PRIVATE-CONDITION", "PRIVATE-RISK"))
        arguments = mail.call_args.kwargs
        self.assertNotIn("PRIVATE", arguments["subject"] + arguments["body"])
        self.assertIn("/app/consultations/case-id", arguments["body"])

    def test_exception_formatter_drops_values_and_unsafe_cached_traceback(self):
        try: raise ValueError("Private symptoms and secret reset token")
        except ValueError:
            import sys
            record = logging.LogRecord("dermasoul", logging.ERROR, __file__, 1, "Request failed", (), sys.exc_info())
        record.exc_text = "Private cached traceback"
        rendered = PrivacyFormatter("%(message)s").format(record)
        self.assertNotIn("Private", rendered); self.assertNotIn("secret", rendered)
        self.assertIn("ValueError", rendered); self.assertIn("test_exception_formatter", rendered)

    def test_trace_payload_is_an_allowlist_of_operational_metrics(self):
        with mock.patch("app.services.trace_service.logger") as logger:
            log_trace_event("12345678-1234-1234-1234-123456789abc", "rag_assessment_completed", {"predicted_disease": "PRIVATE", "symptoms": "PRIVATE", "retrieval_confidence": .8})
            self.assertNotIn("PRIVATE", str(logger.info.call_args)); self.assertIn("0.8", str(logger.info.call_args))
            logger.reset_mock()
            log_trace_event("patient@example.org", "PRIVATE", {"retrieval_confidence": "PRIVATE"})
            logger.info.assert_not_called()


if __name__ == "__main__": unittest.main()
