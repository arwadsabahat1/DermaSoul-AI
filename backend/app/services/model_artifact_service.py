"""Fingerprint the same open checkpoint that is deserialized, without importing AI libraries."""
import hashlib
import os
import stat


def _digest(stream):
    digest = hashlib.sha256()
    stream.seek(0)
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def load_verified_checkpoint(path, reader):
    """Keep identity stable across atomic path replacement; reject in-place writes.

    Production model files must be immutable for the lifetime of a release. Hashing
    happens only on model load, never on a health check or on each prediction.
    """
    with open(path, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size == 0:
            raise ValueError("A nonempty regular model checkpoint is required.")
        fingerprint = _digest(stream)
        stream.seek(0)
        checkpoint = reader(stream)
        after = os.fstat(stream.fileno())
        if (before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
                or fingerprint != _digest(stream)):
            raise ValueError("Model checkpoint changed during loading; restart with an immutable release.")
    return checkpoint, {"sha256": fingerprint, "size_bytes": before.st_size}
