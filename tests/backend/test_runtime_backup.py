"""Encrypted backups reject tampering and unsafe recovery without touching real databases."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
from cryptography.exceptions import InvalidTag

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deployment import runtime_backup as backup


class RuntimeBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dermasoul-backup-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.uploads = self.root / "photos"; self.uploads.mkdir()
        (self.uploads / "synthetic.png").write_bytes(b"SYNTHETIC_PRIVATE_PHOTO" * 100)
        thumbnails = self.uploads / ".thumbnails"; thumbnails.mkdir()
        (thumbnails / "derived.jpg").write_bytes(b"derivative")
        self.target = self.root / "backups" / "recovery.enc"
        self.key = b"s" * 32
        def dump(_binary, args, _url):
            Path(args[-1]).write_bytes(b"SYNTHETIC_PRIVATE_DATABASE")
        self.pg = mock.patch.object(backup, "pg_command", side_effect=dump).start()
        self.addCleanup(mock.patch.stopall)

    def create(self, **changes):
        args = dict(database_url="postgresql://user:PRIVATE_PASSWORD@localhost/test", uploads=self.uploads,
            destination=self.target, key=self.key, pg_dump=Path("pg_dump"), maintenance_confirmed=True)
        return backup.create_backup(**(args | changes))

    def test_database_and_original_uploads_are_encrypted_and_verified(self):
        manifest = self.create()
        self.assertEqual(set(manifest["files"]), {"database.dump", "uploads/synthetic.png"})
        self.assertNotIn(b"SYNTHETIC_PRIVATE", self.target.read_bytes())
        with backup.verified_archive(self.target, self.key) as (archive, _):
            self.assertEqual(archive.read("uploads/synthetic.png"), (self.uploads / "synthetic.png").read_bytes())

    def test_wrong_key_and_tampering_are_detected(self):
        self.create()
        with self.assertRaises(InvalidTag), backup.verified_archive(self.target, b"x" * 32): pass
        content = bytearray(self.target.read_bytes()); content[-20] ^= 1; self.target.write_bytes(content)
        with self.assertRaises(InvalidTag), backup.verified_archive(self.target, self.key): pass

    def test_missing_maintenance_and_weak_key_do_not_start_a_dump(self):
        for changes in ({"maintenance_confirmed":False}, {"key":b"short"}):
            with self.subTest(changes=list(changes)), self.assertRaises(ValueError): self.create(**changes)
        self.pg.assert_not_called()

    def test_an_existing_backup_is_never_overwritten(self):
        self.create(); original = self.target.read_bytes()
        with self.assertRaises(FileExistsError): self.create()
        self.assertEqual(self.target.read_bytes(), original)

    def test_upload_directory_is_not_a_backup_destination(self):
        with self.assertRaises(ValueError): self.create(destination=self.uploads / "unsafe.enc")
        self.pg.assert_not_called()

    def test_restore_refuses_an_application_database_before_connecting(self):
        with mock.patch.object(backup, "create_engine") as engine:
            with self.assertRaises(ValueError):
                backup.restore_to_empty("postgresql://user@localhost/production", self.root / "restored", self.target, self.key, "pg_restore")
        engine.assert_not_called()

    def test_restore_refuses_nonempty_recovery_database(self):
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__.return_value.scalar.return_value = 1
        with mock.patch.object(backup, "create_engine", return_value=engine):
            with self.assertRaises(ValueError):
                backup.restore_to_empty("postgresql://user@localhost/dermasoul_restore_abcdef123456", self.root / "restored", self.target, self.key, "pg_restore")
        self.pg.assert_not_called()

    def test_database_passwords_are_not_placed_in_command_arguments_or_errors(self):
        mock.patch.stopall()
        with mock.patch.object(backup.subprocess, "run", return_value=SimpleNamespace(returncode=1, stderr=b"PRIVATE_PASSWORD")) as run:
            with self.assertRaises(RuntimeError) as error:
                backup.pg_command("pg_dump", ["--format=custom"], "postgresql://user:PRIVATE_PASSWORD@localhost/test")
        self.assertNotIn("PRIVATE", str(error.exception))
        self.assertNotIn("PRIVATE", str(run.call_args.args))
        self.assertEqual(run.call_args.kwargs["env"]["PGPASSWORD"], "PRIVATE_PASSWORD")

    def test_even_authenticated_archives_cannot_escape_the_upload_destination(self):
        import hashlib, io, json, zipfile
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        for name in ("uploads/../outside", "uploads//outside", "uploads/C:/outside", "uploads/./outside"):
            with self.subTest(member=name):
                payload = io.BytesIO()
                with zipfile.ZipFile(payload, "w") as archive:
                    files = {"database.dump":b"dump", name:b"photo"}
                    for member, data in files.items(): archive.writestr(member, data)
                    archive.writestr("manifest.json", json.dumps({"format":1,"files":{member:hashlib.sha256(data).hexdigest() for member,data in files.items()}}))
                nonce = b"n"*12
                cipher = Cipher(algorithms.AES(self.key), modes.GCM(nonce)).encryptor()
                cipher.authenticate_additional_data(backup.MAGIC)
                self.target.parent.mkdir(exist_ok=True)
                self.target.write_bytes(backup.MAGIC + nonce + cipher.update(payload.getvalue()) + cipher.finalize() + cipher.tag)
                with self.assertRaises(ValueError), backup.verified_archive(self.target, self.key): pass
