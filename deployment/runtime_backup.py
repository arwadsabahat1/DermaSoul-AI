"""Offline encrypted PostgreSQL + upload backups; restore only to a NEW empty recovery database.

Use a separate 32-byte base64 key in DERMASOUL_BACKUP_KEY_B64, retained securely off-host.
The caller must stop API and worker writes before --maintenance-confirmed. This is not an online snapshot.
No automatic retention, deletion, database creation, or in-place restore is performed.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

MAGIC = b"DERMASOUL-RUNTIME-BACKUP-1\n"
CHUNK = 1024 * 1024


def digest(handle):
    return hashlib.file_digest(handle, "sha256").hexdigest()


def pg_environment(database_url):
    url = make_url(database_url)
    if url.drivername not in {"postgresql", "postgresql+psycopg2"} or not url.database:
        raise ValueError("A PostgreSQL database is required.")
    env = {k:v for k,v in os.environ.items() if not k.startswith("PG")}
    env.update(PGHOST=url.host or "localhost", PGPORT=str(url.port or 5432),
        PGUSER=url.username or "", PGPASSWORD=url.password or "", PGDATABASE=url.database,
        PGCONNECT_TIMEOUT="10", PGOPTIONS="-c statement_timeout=120000 -c lock_timeout=5000")
    for name, value in url.query.items():
        if name not in {"sslmode", "sslrootcert", "sslcert", "sslkey", "channel_binding"} or not isinstance(value, str):
            raise ValueError("Unsupported PostgreSQL backup connection option.")
        env["PG" + name.upper()] = value
    return env


def pg_command(binary, args, database_url):
    result = subprocess.run([str(binary), *map(str, args)], env=pg_environment(database_url),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("PostgreSQL backup/recovery command failed; inspect the isolated database before retrying.")


def create_backup(database_url, uploads, destination, key, pg_dump, *, maintenance_confirmed=False):
    if not maintenance_confirmed:
        raise ValueError("Stop API and worker writes and confirm maintenance before an offline backup.")
    if len(key) != 32:
        raise ValueError("A separate 32-byte backup key is required.")
    original_uploads = Path(uploads)
    if original_uploads.is_symlink() or getattr(original_uploads, "is_junction", lambda:False)():
        raise ValueError("Uploads root must not be a symlink or junction.")
    uploads, destination = original_uploads.resolve(), Path(destination).resolve()
    if not uploads.is_dir() or destination.is_relative_to(uploads):
        raise ValueError("A real uploads directory and a separate backup destination are required.")
    if any(part.lower() in {"public", "dist", "uploads"} for part in destination.parent.parts):
        raise ValueError("Backups must be outside publicly served/upload directories.")
    if destination.exists():
        raise FileExistsError("Backups are immutable; choose a new destination.")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Plaintext uses the OS user's private temp area, never the backup/web directory.
    with tempfile.TemporaryDirectory(prefix="dermasoul-backup-") as temp:
        temporary = Path(temp)
        dump = temporary / "database.dump"
        pg_command(pg_dump, ["--format=custom", "--no-owner", "--no-acl", "--file", dump], database_url)
        manifest = {"format":1, "created_at":datetime.now(timezone.utc).isoformat(), "maintenance_confirmed":True, "files":{}}
        bundle = temporary / "bundle.zip"
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(dump, "database.dump")
            with dump.open("rb") as handle: manifest["files"]["database.dump"] = digest(handle)
            for folder, directories, files in os.walk(uploads, followlinks=False):
                for name in directories + files:
                    candidate = Path(folder) / name
                    if candidate.is_symlink() or getattr(candidate, "is_junction", lambda:False)():
                        raise ValueError("Symlinks/junctions in upload backups are not supported.")
                directories[:] = [name for name in directories if name != ".thumbnails"]
                for name in sorted(files):
                    path = Path(folder) / name
                    if name.startswith(".") or not path.is_file(): continue
                    member = "uploads/" + path.relative_to(uploads).as_posix()
                    first = path.stat()
                    archive.write(path, member)
                    with path.open("rb") as handle: manifest["files"][member] = digest(handle)
                    last = path.stat()
                    if (first.st_size, first.st_mtime_ns) != (last.st_size, last.st_mtime_ns):
                        raise RuntimeError("An upload changed during backup; stop all writers before retrying.")
            archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
        nonce = secrets.token_bytes(12)
        encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
        encryptor.authenticate_additional_data(MAGIC)
        created = False
        try:
            with destination.open("xb") as output, bundle.open("rb") as source:
                created = True
                os.chmod(destination, 0o600)
                output.write(MAGIC + nonce)
                while data := source.read(CHUNK): output.write(encryptor.update(data))
                output.write(encryptor.finalize()); output.write(encryptor.tag)
                output.flush(); os.fsync(output.fileno())
            with verified_archive(destination, key): pass
        except BaseException:
            if created: destination.unlink(missing_ok=True)
            raise
    return manifest


@contextmanager
def verified_archive(path, key):
    if len(key) != 32: raise ValueError("A 32-byte backup key is required.")
    path = Path(path)
    # Decrypted intermediate stays in a private temporary directory; no unauthenticated extraction.
    with tempfile.TemporaryDirectory(prefix="dermasoul-verify-") as temp:
        bundle = Path(temp) / "bundle.zip"
        with path.open("rb") as source:
            if source.read(len(MAGIC)) != MAGIC: raise ValueError("Unsupported backup format.")
            nonce = source.read(12)
            remaining = path.stat().st_size - len(MAGIC) - 12 - 16
            if remaining < 0: raise ValueError("Truncated backup.")
            source.seek(-16, os.SEEK_END); tag = source.read(16); source.seek(len(MAGIC) + 12)
            decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC)
            with bundle.open("xb") as output:
                while remaining:
                    content = source.read(min(CHUNK, remaining))
                    if not content: raise ValueError("Truncated backup.")
                    output.write(decryptor.update(content)); remaining -= len(content)
                output.write(decryptor.finalize())
        with zipfile.ZipFile(bundle) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            names = archive.namelist()
            if (manifest.get("format") != 1 or "database.dump" not in manifest.get("files", {})
                    or len(names) != len(set(names)) or set(names) != {"manifest.json", *manifest["files"]}):
                raise ValueError("Invalid backup manifest.")
            for name, expected in manifest["files"].items():
                if name != "database.dump":
                    relative = name.removeprefix("uploads/")
                    parts = PurePosixPath(relative)
                    if (not name.startswith("uploads/") or not relative or parts.is_absolute()
                            or parts.as_posix() != relative or ".." in parts.parts or "\\" in name or ":" in name):
                        raise ValueError("Unsafe backup member.")
                with archive.open(name) as handle:
                    if digest(handle) != expected: raise ValueError("Backup checksum mismatch.")
            yield archive, manifest


def restore_to_empty(database_url, destination, backup, key, pg_restore):
    pg_environment(database_url)
    url = make_url(database_url)
    if not re.fullmatch(r"dermasoul_restore_[a-f0-9]{12}", url.database or ""):
        raise ValueError("Recovery target must be a separately created dermasoul_restore_<12 hex> database.")
    destination = Path(destination).resolve()
    if destination.exists(): raise FileExistsError("Recovery uploads destination must be new.")
    engine = create_engine(database_url, hide_parameters=True, connect_args={"connect_timeout":10})
    try:
        with engine.connect() as connection:
            if connection.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%' AND c.relkind IN ('r','p','v','m','S','f')")):
                raise ValueError("Recovery database is not empty; existing data will never be replaced.")
        with verified_archive(backup, key) as (archive, manifest):
            with tempfile.TemporaryDirectory(prefix="dermasoul-restore-") as temp:
                dump = Path(temp) / "database.dump"
                with archive.open("database.dump") as source, dump.open("xb") as output: shutil.copyfileobj(source, output, CHUNK)
                pg_command(pg_restore, ["--single-transaction", "--exit-on-error", "--no-owner", "--no-acl", "--dbname", url.database, dump], database_url)
            # Restoring old session/reset records must not resurrect previously revoked credentials.
            # This operates only on the separately named, initially empty recovery database.
            with engine.begin() as connection:
                inspector = inspect(connection)
                quote = connection.dialect.identifier_preparer.quote
                for schema in inspector.get_schema_names():
                    if schema in {"pg_catalog", "information_schema"} or schema.startswith("pg_"): continue
                    for table in ("auth_sessions", "auth_challenges"):
                        if inspector.has_table(table, schema=schema):
                            connection.execute(text(f"DELETE FROM {quote(schema)}.{quote(table)}"))
            destination.mkdir(parents=True, mode=0o700)
            for name in manifest["files"]:
                if not name.startswith("uploads/"): continue
                target = destination / name.removeprefix("uploads/")
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.open(name) as source, target.open("xb") as output: shutil.copyfileobj(source, output, CHUNK)
        return manifest
    finally:
        engine.dispose()


def main():
    import base64
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["create", "verify", "restore"])
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--uploads", type=Path)
    parser.add_argument("--pg-bin", type=Path, default=Path("/usr/bin"))
    parser.add_argument("--maintenance-confirmed", action="store_true")
    args = parser.parse_args()
    key = base64.b64decode(os.environ.get("DERMASOUL_BACKUP_KEY_B64", ""), validate=True)
    if args.mode == "verify":
        with verified_archive(args.backup, key) as (_, manifest): pass
    else:
        if not args.uploads: parser.error("--uploads is required")
        suffix = ".exe" if os.name == "nt" else ""
        url = os.environ["DATABASE_URL"]
        if args.mode == "create":
            manifest = create_backup(url, args.uploads, args.backup, key, args.pg_bin / ("pg_dump"+suffix), maintenance_confirmed=args.maintenance_confirmed)
        else:
            manifest = restore_to_empty(url, args.uploads, args.backup, key, args.pg_bin / ("pg_restore"+suffix))
    print(json.dumps({"verified":True, "file_count":len(manifest["files"]), "mode":args.mode}))


if __name__ == "__main__":
    try: main()
    except Exception as error:
        # Never print connection credentials, plaintext file names, or raw driver errors.
        raise SystemExit("Backup/recovery failed (" + type(error).__name__ + "). Existing application data was not overwritten.") from None
