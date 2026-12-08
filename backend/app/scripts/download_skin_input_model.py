"""Download only pinned local input-gate artifacts; no inference or app records.

Run from backend: python -m app.scripts.download_skin_input_model
Run before starting a worker from a release that requires this gate.
"""
import hashlib
from pathlib import Path
import urllib.request

from app.config import settings
from app.services.image_suitability_service import ARTIFACT_HASHES, MODEL_REPOSITORY, MODEL_REVISION


def download():
    directory = Path(settings.SKIN_INPUT_MODEL_PATH)
    directory.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener()
    for name, expected in ARTIFACT_HASHES.items():
        destination = directory/name
        if destination.is_file():
            digest = hashlib.sha256()
            with destination.open('rb') as source:
                for block in iter(lambda: source.read(1024*1024), b''):
                    digest.update(block)
            if digest.hexdigest() == expected:
                print(name+': verified, already present', flush=True)
                continue
        temporary = destination.with_suffix(destination.suffix+'.part')
        try:
            digest = hashlib.sha256()
            url = 'https://huggingface.co/'+MODEL_REPOSITORY+'/resolve/'+MODEL_REVISION+'/'+name
            with opener.open(url, timeout=120) as response, temporary.open('wb') as output:
                for block in iter(lambda: response.read(1024*1024), b''):
                    digest.update(block)
                    output.write(block)
            if digest.hexdigest() != expected:
                raise RuntimeError('Input-model artifact failed verification: '+name)
            temporary.replace(destination)
            print(name+': downloaded and verified', flush=True)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    download()
