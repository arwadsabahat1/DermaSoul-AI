"""Fetch one exact private research artifact, without downloading full source data."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import zipfile


def fetch(destination, kernel_slug="dermasoul-b1-kaggle-audit-20261201"):
    if kernel_slug not in {"dermasoul-b1-kaggle-audit-20261201", "dermasoul-b1-faceskintype-audit-20261201"}:
        raise ValueError("Only the two approved private dataset-audit artifacts may be fetched")
    import requests
    from kaggle.api.kaggle_api_extended import KaggleApi, ApiListKernelSessionOutputRequest
    api = KaggleApi()
    api.authenticate()
    target_name = "b1-kaggle-candidate-audit.zip"
    target = Path(destination)
    if target.exists():
        raise FileExistsError("Preserve an existing artifact")
    target.parent.mkdir(parents=True, exist_ok=True)
    page_token = None
    download_url = None
    for _ in range(30):
        request = ApiListKernelSessionOutputRequest()
        request.user_name = "arwadsabahat"
        request.kernel_slug = kernel_slug
        request.page_size = 200
        if page_token:
            request.page_token = page_token
        with api.build_kaggle_client() as client:
            response = client.kernels.kernels_api_client.list_kernel_session_output(request)
        for item in response.files:
            if item.file_name == target_name:
                download_url = item.url
                break
        if download_url or not response.next_page_token:
            break
        page_token = response.next_page_token
    if not download_url:
        print(json.dumps({"artifact_available": False}), flush=True)
        return False
    partial = target.with_suffix(".zip.partial")
    total = 0
    digest = hashlib.sha256()
    started = time.monotonic()
    with requests.get(download_url, stream=True, timeout=60) as response:
        response.raise_for_status()
        expected_length = response.headers.get("Content-Length")
        if expected_length and int(expected_length) > 256 * 1024 * 1024:
            raise ValueError("Report archive exceeds download bound")
        with partial.open("xb") as stream:
            for block in response.iter_content(1024 * 1024):
                if not block:
                    continue
                total += len(block)
                if total > 256 * 1024 * 1024 or time.monotonic() - started > 600:
                    raise ValueError("Report download exceeded resource bound")
                stream.write(block)
                digest.update(block)
        if expected_length and total != int(expected_length):
            raise ValueError("Incomplete report download")
    with zipfile.ZipFile(partial) as archive:
        entries = archive.infolist()
        if (len(entries) > 5000 or sum(item.file_size for item in entries) > 256 * 1024 * 1024
                or any(item.file_size > 16 * 1024 * 1024 for item in entries)):
            raise ValueError("Report ZIP exceeds decoded size bounds")
        if len(entries) > 4300 or sum(row.file_size for row in entries) > 256 * 1024 * 1024:
            raise ValueError("Unexpected report archive contents")
        names = set()
        for row in entries:
            name = row.filename
            path = Path(name)
            if (path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                    or name.casefold() in names or (row.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("Unsafe report archive entry")
            names.add(name.casefold())
        if archive.testzip() is not None:
            raise ValueError("Report archive CRC failure")
    partial.rename(target)
    receipt = {"artifact_available": True, "bytes": total, "sha256": digest.hexdigest(),
               "entry_count": len(entries), "all_entry_crcs_verified": True,
               "download_url_saved": False, "source_images_downloaded": False}
    target.with_suffix(".receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt), flush=True)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--kernel-slug", default="dermasoul-b1-kaggle-audit-20261201")
    args = parser.parse_args()
    if not args.destination.resolve().is_relative_to(Path(__file__).resolve().parent / "runs"):
        parser.error("Keep downloads in isolated research storage")
    fetch(args.destination, args.kernel_slug)
