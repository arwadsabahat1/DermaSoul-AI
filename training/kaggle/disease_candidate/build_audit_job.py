"""Prepare a private CPU Kaggle audit job, without submitting it."""
import hashlib
import json
import base64
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def split_signature(manifest):
    payload = json.dumps(manifest["samples"], sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def build(destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((ROOT.parent / "recovered-20261128T164900860072Z/experiment/manifest.json").read_text())
    sources = {name: (ROOT / name).read_text(encoding="utf-8")
               for name in ["train_candidate.py", "audit_image_similarity.py"]}
    source = """# Isolated, private CPU audit. Never imports the application or trains a model.
from pathlib import Path
import base64
import hashlib
import io
import json
import sys
import zipfile
import base64
import zlib
from PIL import Image

ROOT = Path('/kaggle/working/dermasoul-image-audit')
ROOT.mkdir(exist_ok=False)
SCRIPTS = ROOT / 'scripts'
SCRIPTS.mkdir()
"""
    source += "SOURCES = " + repr(sources) + "\n"
    source += "EXPECTED_SPLIT_SIGNATURE = " + repr(split_signature(manifest)) + "\n"
    source += "PRESERVED_MANIFEST_B85 = " + repr(base64.b85encode(zlib.compress(json.dumps(manifest).encode(), 9)).decode()) + "\n"
    source += """for name, content in SOURCES.items():
    (SCRIPTS / name).write_text(content, encoding='utf-8')
sys.path.insert(0, str(SCRIPTS))
import train_candidate as trainer
import audit_image_similarity as audit

dataset = trainer.find_dataset('/kaggle/input')
# Reuse the preserved manifest instead of regenerating the split. The similarity
# audit verifies every included source file's SHA256 before decoding it.
manifest = json.loads(zlib.decompress(base64.b85decode(PRESERVED_MANIFEST_B85)))
manifest['dataset_root'] = str(dataset)
(ROOT / 'baseline-audit').mkdir()
trainer.write_json(ROOT / 'baseline-audit/manifest.json', manifest)
signature = hashlib.sha256(json.dumps(manifest['samples'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
if signature != EXPECTED_SPLIT_SIGNATURE:
    raise RuntimeError('Image content or finalized split changed; audit stopped before comparisons.')
trainer.write_json(ROOT / 'split-identity.json', {'baseline_membership_matches': True,
                   'split_signature': signature, 'dataset_root': str(dataset)})
# This larger bound applies on Kaggle, not on the user's local machine.
# RGB pixels and temporary luminance buffers remain bounded to a few hundred MB.
result = audit.run(dataset, ROOT / 'baseline-audit/manifest.json', ROOT / 'similarity', max_pixels=64_000_000)
print(json.dumps({'complete': result['complete'], 'images_verified': result['images_verified'],
                  'exact_pairs': len(result['identical_decoded_pixel_pairs']),
                  'strict_candidates': len(result['strict_perceptual_candidates'])}), flush=True)

# Save bounded image pairs for human review. No candidate is automatically removed.
gallery = ROOT / 'pair-review'
gallery.mkdir()
pairs = result['identical_decoded_pixel_pairs'] + result['strict_perceptual_candidates']
index = []
for number, pair in enumerate(pairs[:100]):
    record = {'number': number, **pair}
    for side in ['a', 'b']:
        with Image.open(audit.DirectorySource(dataset).path(pair[side])) as original:
            image = original.convert('RGB')
            image.thumbnail((360, 360))
            name = f'{number:03d}-{side}.jpg'
            image.save(gallery / name, format='JPEG', quality=88)
            record[side + '_thumbnail'] = name
    index.append(record)
trainer.write_json(gallery / 'index.json', {'total_pairs': len(pairs), 'pairs_exported': len(index),
                   'all_pairs_exported': len(index) == len(pairs), 'pairs': index})
with zipfile.ZipFile('/kaggle/working/dermasoul-image-audit.zip', 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
    for path in ROOT.rglob('*'):
        if path.is_file():
            bundle.write(path, path.relative_to(ROOT))
print('Audit complete; outputs retained in the saved private Kaggle version. No GPU or test inference used.', flush=True)
"""
    (destination / "audit_job.py").write_text(source, encoding="utf-8")
    metadata = {"id": "arwadsabahat/dermasoul-data-audit-20261129",
                "title": "DermaSoul data audit 20261129", "code_file": "audit_job.py",
                "language": "python", "kernel_type": "script", "is_private": True,
                "enable_gpu": False, "enable_tpu": False, "enable_internet": False,
                "dataset_sources": ["aealemran/skin-disease-dataset-22-class"],
                "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    build(ROOT.parent / "runs/data-audit-20261129")
