"""Seal a two-image, CPU-only follow-up; never decode large source images locally."""
import ast
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE / "runs/faceskintype-curation-20261201"


def build():
    rows = json.loads((HERE / "runs/faceskintype-audit-20261201/target-header-check/expected-inputs.json").read_text())["images"]
    assert {r["number"] for r in rows} == {1571, 2074}
    sources = {name: (HERE.parent / "disease_candidate" / name).read_text(encoding="utf-8")
               for name in ["audit_image_similarity.py", "train_candidate.py"]}
    plan = {"id": "arwadsabahat/dermasoul-b1-highres-audit-20261201", "images": rows,
            "source_dataset": "muttaqin1113/faceskintype", "max_pixels": 16_000_000,
            "source_hashes": {n: hashlib.sha256(s.encode()).hexdigest() for n, s in sources.items()},
            "cpu_only": True, "training_performed": False, "application_changed": False}
    script = 'import hashlib,json,sys,zipfile\nfrom pathlib import Path\n'
    script += 'PLAN=' + repr(plan) + '\nSOURCES=' + repr(sources) + '\n'
    script += '''if not Path('/kaggle/input').is_dir():raise RuntimeError('Kaggle only')
root=Path('/kaggle/working/b1-highres-audit');root.mkdir(exist_ok=False)
scripts=root/'scripts';scripts.mkdir()
for name,content in SOURCES.items():
    assert hashlib.sha256(content.encode()).hexdigest()==PLAN['source_hashes'][name]
    (scripts/name).write_text(content,encoding='utf-8')
sys.path.insert(0,str(scripts))
from audit_image_similarity import fingerprints
from PIL import Image,ImageOps
roots={p.parent.resolve() for p in Path('/kaggle/input').rglob('face skin type') if p.is_dir()}
assert len(roots)==1
dataset=roots.pop();rows=[]
for original in PLAN['images']:
    path=(dataset/original['path']).resolve();assert path.is_relative_to(dataset)
    with path.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==original['sha256']
    with path.open('rb') as stream:f=fingerprints(stream,max_pixels=PLAN['max_pixels'])
    row={**original,'width':f['size'][0],'height':f['size'][1],
         'decoded_rgb_sha256':f['pixels'],'dhash256':f"{f['dhash256']:064x}",
         'flags':[],'thumbnail':f"{original['number']:05d}.jpg"}
    row.pop('error_type',None)
    with Image.open(path) as image:
        thumb=ImageOps.contain(ImageOps.exif_transpose(image).convert('RGB'),(240,240))
        thumb.save(root/row['thumbnail'],quality=88)
    rows.append(row)
assert 'torch' not in sys.modules
(root/'index.json').write_text(json.dumps({'plan':PLAN,'images':rows,'complete':True,'torch_loaded':False},indent=2))
with zipfile.ZipFile('/kaggle/working/b1-highres-audit.zip','x',compression=zipfile.ZIP_STORED) as z:
    for p in sorted(root.rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts:z.write(p,p.relative_to(root))
print(json.dumps({'complete':True,'images':len(rows),'training_performed':False}),flush=True)
'''
    ast.parse(script)
    job = RUN / "highres-job"
    job.mkdir(parents=True, exist_ok=False)
    (job / "highres_audit.py").write_text(script, encoding="utf-8")
    (job / "experiment-plan.json").write_text(json.dumps(plan, indent=2))
    (job / "kernel-metadata.json").write_text(json.dumps({"id": plan["id"],
        "title": "DermaSoul B1 Highres Audit 20261201", "code_file": "highres_audit.py",
        "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": False, "enable_tpu": False, "enable_internet": False,
        "dataset_sources": [plan["source_dataset"]], "kernel_sources": [], "competition_sources": []}, indent=2))
    print(json.dumps({"job": str(job), "images": 2, "cpu_only": True}))


if __name__ == "__main__":
    build()
