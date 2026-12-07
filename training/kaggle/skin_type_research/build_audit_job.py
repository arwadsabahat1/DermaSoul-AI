"""Prepare a private CPU-only skin-type dataset audit on Kaggle."""
import ast
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build(destination):
    sources = {"audit_skin_dataset.py": (HERE / "audit_skin_dataset.py").read_text(),
               "audit_image_similarity.py": (HERE.parent / "disease_candidate/audit_image_similarity.py").read_text(),
               "train_candidate.py": (HERE.parent / "disease_candidate/train_candidate.py").read_text()}
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    source = """# Private CPU-only dataset audit. No app, model weights, training or inference.
from pathlib import Path
import hashlib
import json
import sys
import zipfile
ROOT = Path('/kaggle/working/dermasoul-b1-dataset-audit')
ROOT.mkdir(exist_ok=False)
SCRIPTS = ROOT / 'scripts'
SCRIPTS.mkdir()
"""
    source += "SOURCES = " + repr(sources) + "\n"
    source += "SOURCE_HASHES = " + repr({name: hashlib.sha256(content.encode()).hexdigest() for name, content in sources.items()}) + "\n"
    source += """for name, content in SOURCES.items():
    if hashlib.sha256(content.encode()).hexdigest() != SOURCE_HASHES[name]:
        raise RuntimeError('Audit source hash mismatch')
    (SCRIPTS / name).write_text(content, encoding='utf-8')
sys.path.insert(0, str(SCRIPTS))
import audit_skin_dataset as audit
try:
    audit.run('/kaggle/input', ROOT / 'audit', expected_count=3152)
finally:
    with zipfile.ZipFile('/kaggle/working/dermasoul-b1-dataset-audit.zip', 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob('*')):
            if path.is_file():
                archive.write(path, path.relative_to(ROOT))
    print('Audit files preserved. No app changes, training, or model predictions.', flush=True)
"""
    ast.parse(source)
    (destination / "audit_job.py").write_text(source, encoding="utf-8")
    metadata = {"id": "arwadsabahat/dermasoul-b1-dataset-audit-20261129", "title": "DermaSoul B1 Dataset Audit 20261129",
                "code_file": "audit_job.py", "language": "python", "kernel_type": "script",
                "is_private": True, "enable_gpu": False, "enable_tpu": False, "enable_internet": False,
                "dataset_sources": ["shakyadissanayake/oily-dry-and-normal-skin-types-dataset"],
                "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return source
