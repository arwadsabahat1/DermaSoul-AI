"""Offline, backed-up metadata cleanup. Dry run by default; stop uploads before --apply.

Backups require the current JWT_SECRET_KEY to restore: preserve that secret securely.
"""
import argparse
import hashlib
import json
import os
import secrets
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from PIL import Image

from app.config import settings
from app.services.image_storage_service import normalise_image_bytes

MAGIC = b"DERMASOUL-PRIVATE-BACKUP-1\n"


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def key(salt):
    return HKDF(algorithm=SHA256(), length=32, salt=salt, info=MAGIC).derive(settings.JWT_SECRET_KEY.encode())


def save_backup(entries, directory):
    """Encrypt names, originals and their hashes; verify before any replacement."""
    payload = BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, original, replacement in entries:
            archive.writestr(name, original)
        archive.writestr("manifest.json", json.dumps({name: {"before": fingerprint(original), "after": fingerprint(replacement)} for name, original, replacement in entries}))
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    encrypted = MAGIC + salt + nonce + AESGCM(key(salt)).encrypt(nonce, payload.getvalue(), MAGIC)
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4) + ".enc")
    with destination.open("xb") as handle:
        handle.write(encrypted)
        handle.flush()
        os.fsync(handle.fileno())
    if read_backup(destination) != payload.getvalue():
        raise RuntimeError("Backup verification failed; no files were changed.")
    return destination


def read_backup(path):
    content = path.read_bytes()
    if not content.startswith(MAGIC):
        raise ValueError("Unsupported backup format")
    offset = len(MAGIC)
    salt, nonce = content[offset:offset + 16], content[offset + 16:offset + 28]
    return AESGCM(key(salt)).decrypt(nonce, content[offset + 28:], MAGIC)


def replace_file(path, expected, replacement):
    if not path.is_file() or fingerprint(path.read_bytes()) != expected:
        raise RuntimeError("A file changed during maintenance. Stop uploads and retry.")
    temporary = path.parent / (".privacy-" + secrets.token_hex(12) + ".tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(replacement)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def migrate(root, backup_directory, apply=False):
    root = root.resolve()
    entries = []
    for path in sorted(root.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            continue
        original = path.read_bytes()
        with Image.open(BytesIO(original)) as image:
            metadata = bool(image.getexif()) or any(name not in {"jfif", "jfif_version", "jfif_unit", "jfif_density"} for name in image.info)
            if not metadata:
                continue
        # Offline maintenance also covers photos accepted before the current upload limit.
        # Keep a separate bounded limit without relaxing the public upload endpoint.
        replacement, extension = normalise_image_bytes(original, max_pixels=40_000_000)
        if path.suffix.lower().lstrip(".") not in {extension, "jpeg" if extension == "jpg" else extension}:
            raise ValueError("Unexpected image format; no files were changed.")
        entries.append((path.name, original, replacement))
    if not apply or not entries:
        return len(entries), None
    backup = save_backup(entries, backup_directory)
    for name, original, replacement in entries:
        replace_file(root / name, fingerprint(original), replacement)
    return len(entries), backup


def restore(root, backup):
    root = root.resolve()
    with zipfile.ZipFile(BytesIO(read_backup(backup))) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        entries = []
        for name, hashes in manifest.items():
            path = (root / name).resolve()
            if path.parent != root or path.is_symlink():
                raise ValueError("Unsafe backup path")
            original = archive.read(name)
            if fingerprint(original) != hashes["before"]:
                raise ValueError("Backup verification failed")
            current = fingerprint(path.read_bytes())
            if current not in {hashes["before"], hashes["after"]}:
                raise ValueError("File has changed since migration; refusing to overwrite")
            entries.append((path, current, original))
        for path, expected, original in entries:
            replace_file(path, expected, original)
    return len(entries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--apply", action="store_true")
    actions.add_argument("--restore", type=Path)
    arguments = parser.parse_args()
    root = Path(settings.UPLOAD_DIR)
    if arguments.restore:
        print("Restored files:", restore(root, arguments.restore))
    else:
        count, backup = migrate(root, Path(__file__).resolve().parents[2] / ".private-backups", arguments.apply)
        print("Files needing cleanup:" if not arguments.apply else "Files cleaned:", count)
        if backup:
            print("Verified encrypted backup:", backup)
