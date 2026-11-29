import os
import re
import uuid
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageOps
from fastapi import HTTPException

from app.config import settings


def normalise_image_bytes(file_bytes: bytes, *, max_pixels: int | None = None) -> tuple[bytes, str]:
    """Preserve dimensions/orientation while dropping EXIF, GPS, comments and text chunks."""
    try:
        with Image.open(BytesIO(file_bytes)) as source:
            if source.format not in {"JPEG", "PNG"} or source.width * source.height > (max_pixels if max_pixels is not None else settings.MAX_IMAGE_PIXELS):
                raise ValueError("Unsupported image")
            image_format = source.format
            oriented = ImageOps.exif_transpose(source).convert("RGB")
            clean = Image.frombytes("RGB", oriented.size, oriented.tobytes())
            buffer = BytesIO()
            if image_format == "JPEG":
                clean.save(buffer, format="JPEG", quality=95, subsampling=0, optimize=True)
            else:
                clean.save(buffer, format="PNG", optimize=True)
            return buffer.getvalue(), "jpg" if image_format == "JPEG" else "png"
    except Exception as exc:
        raise HTTPException(400, "The uploaded image could not be stored safely.") from exc


def ensure_upload_directory() -> Path:
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def save_uploaded_image_bytes(file_bytes: bytes, original_filename: str | None, *, storage_key: str | None = None) -> tuple[str, str]:
    upload_dir = ensure_upload_directory()
    content, ext = normalise_image_bytes(file_bytes)
    if storage_key is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", storage_key):
        raise ValueError("Invalid internal storage key")
    stored_filename = f"{storage_key or uuid.uuid4().hex}.{ext}"
    file_path = upload_dir / stored_filename
    temporary = upload_dir / ("." + stored_filename + ".tmp")
    try:
        temporary.write_bytes(content)
        os.replace(temporary, file_path)
    finally:
        temporary.unlink(missing_ok=True)
    return stored_filename, str(file_path)


def delete_uploaded_image(stored_filename: str | None) -> None:
    if not stored_filename:
        return
    if "/" in stored_filename or "\\" in stored_filename or ".." in stored_filename:
        return
    upload_dir = ensure_upload_directory()
    file_path = (upload_dir / stored_filename).resolve()
    base = upload_dir.resolve()
    if file_path.parent != base:
        return
    if file_path.is_file():
        file_path.unlink()
    thumbnail = upload_dir / ".thumbnails" / (stored_filename + ".jpg")
    thumbnail.unlink(missing_ok=True)


def get_image_thumbnail(file_path: Path) -> Path:
    """Small private derivatives. Access is authorized by the caller before cache lookup."""
    if file_path.resolve().parent != Path(settings.UPLOAD_DIR).resolve():
        raise HTTPException(404, "Image not available.")
    directory = file_path.parent / ".thumbnails"
    directory.mkdir(exist_ok=True)
    target = directory / (file_path.name + ".jpg")
    if target.is_file() and target.stat().st_size > 0 and target.stat().st_mtime_ns >= file_path.stat().st_mtime_ns:
        return target
    temporary = directory / ("." + uuid.uuid4().hex + ".tmp")
    try:
        with Image.open(file_path) as source:
            if source.width * source.height > settings.MAX_IMAGE_PIXELS:
                raise ValueError("Image is too large")
            source.draft("RGB", (384, 384))
            oriented = ImageOps.exif_transpose(source).convert("RGB")
            oriented.thumbnail((384, 384), Image.Resampling.LANCZOS)
            clean = Image.frombytes("RGB", oriented.size, oriented.tobytes())
            clean.save(temporary, format="JPEG", quality=80, optimize=True)
        os.replace(temporary, target)
        return target
    except (OSError, ValueError) as exc:
        raise HTTPException(400, "The image preview is unavailable.") from exc
    finally:
        temporary.unlink(missing_ok=True)
