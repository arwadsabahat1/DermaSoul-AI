"""Bounded extraction of a completed research result; never unpickles weights."""
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import stat
import zipfile

from curate_faceskintype import HERE, save

RUN = HERE / "runs/faceskintype-baseline-20261201"


def extract():
    archive_path = RUN / "downloaded/dermasoul-b1-baseline.zip"
    destination = RUN / "retrieved/dermasoul-b1-baseline"
    if destination.exists():
        raise FileExistsError("Preserve prior results")
    assert archive_path.stat().st_size <= 100 * 1024 * 1024
    with archive_path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    with zipfile.ZipFile(archive_path) as z:
        infos, names = z.infolist(), set()
        assert len(infos) < 100 and sum(i.file_size for i in infos) < 100 * 1024 * 1024
        for i in infos:
            path = PurePosixPath(i.filename)
            mode = i.external_attr >> 16
            if (path.is_absolute() or ".." in path.parts or "\\" in i.filename or ":" in i.filename
                    or i.filename.casefold() in names or i.flag_bits & 1 or stat.S_ISLNK(mode)
                    or i.is_dir() or i.file_size > 40 * 1024 * 1024
                    or path.suffix not in {".json", ".csv", ".py", ".pth"}):
                raise ValueError("Unexpected result ZIP entry")
            names.add(i.filename.casefold())
        assert z.testzip() is None
        destination.mkdir(parents=True)
        for i in infos:
            target = (destination / i.filename).resolve()
            assert target.is_relative_to(destination.resolve())
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output, length=1024*1024)
    save(RUN / "download-receipt.json", {"archive_sha256": checksum,
         "archive_bytes": archive_path.stat().st_size, "entries": len(infos),
         "crcs_verified": True, "checkpoint_deserialized": False, "application_changed": False})
    print("Research artifacts safely extracted; model not loaded or activated.")


if __name__ == "__main__":
    extract()
