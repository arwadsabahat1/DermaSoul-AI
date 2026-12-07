"""Prepare a private CPU job exporting the remaining already-audited image pairs."""
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def build(destination, audit_path, start=100):
    audit = json.loads(Path(audit_path).read_text(encoding="utf-8"))
    if not audit["complete"]:
        raise ValueError("Audit is incomplete")
    pairs = audit["identical_decoded_pixel_pairs"] + audit["strict_perceptual_candidates"]
    if not 0 <= start < len(pairs):
        raise ValueError("Invalid remaining-pair range")
    manifest = json.loads((ROOT.parent / "recovered-20261128T164900860072Z/experiment/manifest.json").read_text())
    rows = {row["path"]: row for members in manifest["samples"].values() for row in members}
    wanted = {pair[side] for pair in pairs[start:] for side in ["a", "b"]}
    hashes = {path: rows[path]["sha256"] for path in wanted}
    source = """# Private CPU-only export. No model, label edits or test predictions.
from pathlib import Path
import hashlib
import json
import zipfile
from PIL import Image
"""
    source += "PAIRS = " + repr(pairs[start:]) + "\nHASHES = " + repr(hashes) + "\nSTART = " + repr(start) + "\n"
    source += "TOTAL = " + repr(len(pairs)) + "\nAUDIT_SHA256 = " + repr(hashlib.sha256(Path(audit_path).read_bytes()).hexdigest()) + "\n"
    source += """roots = {path.parent.resolve() for path in Path('/kaggle/input').rglob('train')
         if path.is_dir() and (path.parent / 'test').is_dir()}
if len(roots) != 1:
    raise RuntimeError('Ambiguous source dataset')
dataset = roots.pop()
output = Path('/kaggle/working/remaining-pairs')
output.mkdir(exist_ok=False)
index = []
for number, pair in enumerate(PAIRS, START):
    record = {'number': number, **pair}
    for side in ['a', 'b']:
        path = (dataset / pair[side]).resolve()
        if not path.is_relative_to(dataset):
            raise RuntimeError('Source path escapes dataset')
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1048576), b''):
                digest.update(block)
        if digest.hexdigest() != HASHES[pair[side]]:
            raise RuntimeError('Source image does not match preserved baseline')
        with Image.open(path) as original:
            image = original.convert('RGB')
            image.thumbnail((360, 360))
            name = f'{number:03d}-{side}.jpg'
            image.save(output / name, format='JPEG', quality=88)
            record[side + '_thumbnail'] = name
    index.append(record)
    print(json.dumps({'pair_exported': number, 'total_pairs': TOTAL}), flush=True)
(output / 'index.json').write_text(json.dumps({'audit_sha256': AUDIT_SHA256,
        'total_pairs': TOTAL, 'start': START, 'pairs_exported': len(index), 'pairs': index}, indent=2))
with zipfile.ZipFile('/kaggle/working/remaining-pairs.zip', 'w', compression=zipfile.ZIP_STORED) as archive:
    for path in output.iterdir():
        archive.write(path, path.name)
print('Remaining pair export complete; no GPU or model inference used.', flush=True)
"""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "export_pairs.py").write_text(source, encoding="utf-8")
    (destination / "kernel-metadata.json").write_text(json.dumps({
        "id": "arwadsabahat/dermasoul-remaining-pair-export-20261129", "title": "DermaSoul remaining pair export 20261129",
        "code_file": "export_pairs.py", "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": False, "enable_tpu": False, "enable_internet": False,
        "dataset_sources": ["aealemran/skin-disease-dataset-22-class"],
        "kernel_sources": [], "competition_sources": []}, indent=2), encoding="utf-8")
    return source
