"""Export all selected B1 representatives for complete suitability review."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

HERE = Path(__file__).resolve().parent


def build(destination):
    manifest_path = HERE / "runs/clean-v1-20261129/draft-manifest.json"
    draft = json.loads(manifest_path.read_text())
    original = json.loads((HERE / "runs/audit-20261129/extracted/audit/manifest.json").read_text())
    payload = {"candidates": draft["review_candidates"],
               "verify_rows": [{"path": row["path"], "sha256": row["sha256"]} for row in original["rows"]],
               "draft_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest()}
    source = """# Private CPU export only. No training, relabelling or app/model access.
import base64
import hashlib
import json
from pathlib import Path
import zipfile
import zlib
from PIL import Image, ImageOps
"""
    source += "PAYLOAD = " + repr(base64.b85encode(zlib.compress(json.dumps(payload).encode(), 9)).decode()) + "\n"
    source += """data = json.loads(zlib.decompress(base64.b85decode(PAYLOAD)))
roots = sorted({p.parent.resolve() for p in Path('/kaggle/input').rglob('train') if p.is_dir() and (p.parent/'test').is_dir() and (p.parent/'valid').is_dir()})
if len(roots) != 1:
    raise RuntimeError('Ambiguous dataset mount')
root = roots[0]
for row in data['verify_rows']:
    path = (root / row['path']).resolve()
    if not path.is_relative_to(root):
        raise RuntimeError('Unsafe source path')
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            value.update(block)
    if value.hexdigest() != row['sha256']:
        raise RuntimeError('Dataset changed from audit')
output = Path('/kaggle/working/b1-complete-review')
output.mkdir(exist_ok=False)
for candidate in data['candidates']:
    row = candidate['representative']
    with Image.open(root / row['path']) as original:
        if original.width * original.height > 20000000:
            raise RuntimeError('Unexpected pixel count')
        image = ImageOps.exif_transpose(original).convert('RGB')
        image.thumbnail((360, 360), Image.Resampling.LANCZOS)
        clean = Image.frombytes('RGB', image.size, image.tobytes())
        name = str(candidate['review_number']).zfill(4) + '.jpg'
        clean.save(output / name, format='JPEG', quality=88)
        candidate['thumbnail'] = name
(output / 'index.json').write_text(json.dumps({'draft_sha256': data['draft_sha256'], 'all_original_image_hashes_verified': True,
        'all_representatives_exported': True, 'candidates': data['candidates']}, indent=2))
with zipfile.ZipFile('/kaggle/working/b1-complete-review.zip', 'w', compression=zipfile.ZIP_STORED) as archive:
    for path in sorted(output.iterdir()):
        archive.write(path, path.name)
print(json.dumps({'stage': 'complete', 'exported_representatives': len(data['candidates']), 'training_performed': False}), flush=True)
"""
    ast.parse(source)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "export_review.py").write_text(source, encoding="utf-8")
    metadata = {"id": "arwadsabahat/dermasoul-b1-complete-review-20261129", "title": "DermaSoul B1 Complete Review 20261129",
                "code_file": "export_review.py", "language": "python", "kernel_type": "script", "is_private": True,
                "enable_gpu": False, "enable_tpu": False, "enable_internet": False,
                "dataset_sources": [draft["source_dataset"]], "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
