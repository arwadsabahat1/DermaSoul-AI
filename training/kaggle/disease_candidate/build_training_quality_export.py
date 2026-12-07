"""Export only bounded training previews from the completed private CPU audit."""
from collections import Counter
import ast
import base64
import hashlib
import json
from pathlib import Path
import random
import zlib

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
RUN = BASE / "runs/b3-quality-finetune-20261201"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build():
    index_path = BASE / "runs/b3-suitability-20261201/retrieved-20261201/b3-suitability-review/index.json"
    inventory = json.loads(index_path.read_text())
    predictions_path = BASE / "runs/b3-seed-repeat-20261201/retrieved-20261201/dermasoul-b3-seed-repeat/learning_rate-diagnostics/validation-predictions.jsonl"
    predictions = [json.loads(line) for line in predictions_path.read_text().splitlines()]
    assert len(predictions) == 2021 and sum(row["correct"] for row in predictions) == 1560
    pairs = Counter((r["actual"], r["predicted"]) for r in predictions if not r["correct"])
    focus = list(dict.fromkeys(label for pair, _ in pairs.most_common(6) for label in pair))
    train = [r for r in inventory["images"] if r["split"] == "train"]
    selected = {r["number"]: {**r, "selection_reason": "numeric_quality_flag"} for r in train if r["flags"]}
    assert len(selected) == 433
    rng = random.Random(20261201)
    for label in focus:
        candidates = [r for r in train if r["label"] == label and r["number"] not in selected]
        for r in rng.sample(candidates, min(16, len(candidates))):
            selected[r["number"]] = {**r, "selection_reason": "random_training_sample_from_confused_class"}
    selected = sorted(selected.values(), key=lambda r: r["number"])
    assert all(r["split"] == "train" and r["thumbnail"] for r in selected)
    plan = {"id": "arwadsabahat/dermasoul-b3-training-review-20261201",
        "index_sha256": sha(index_path), "split_signature": inventory["split_signature"],
        "selected_training_images": len(selected), "flagged_training_images": 433,
        "confusion_focus_classes": focus, "random_training_examples_per_focus_class": 16,
        "selection_uses_individual_validation_images": False,
        "selection_uses_test_predictions": False, "cpu_only": True,
        "predeclared_suitability_rules": [
            "Retain difficult, rare and valid skin photographs, including images triggering numeric flags.",
            "Quarantine unmistakable diagrams, textual layouts and clearly incompatible non-photographic modalities; do not infer clinical diagnoses.",
            "Quarantine visible diagnostic-label text, substantial screenshot UI or advertising/watermarks that provide shortcuts.",
            "Quarantine only visibly insufficient relevant detail or definite obstruction/application; do not infer a defect from skin colour or model confidence.",
            "Do not guess corrections to clinical labels; record unresolved label or scope concerns separately.",
            "Unknown/Normal's intended non-skin/normal coverage is ambiguous; preserve object photographs pending an explicit scope decision.",
            "Preserve all original files and the entire 2021-image validation and 1415-image historical test memberships."
        ], "training_performed": False, "application_changed": False}
    raw = json.dumps(selected).encode()
    source = 'import base64,hashlib,json,sys,zipfile,zlib\nfrom pathlib import Path\n'
    source += 'PLAN=' + repr(plan) + '\nPAYLOAD=' + repr(base64.b85encode(zlib.compress(raw,9)).decode()) + '\n'
    source += '''if not Path('/kaggle/input').is_dir():raise RuntimeError('Kaggle CPU only')
from PIL import Image
roots=[p for p in Path('/kaggle/input').rglob('index.json') if p.parent.name=='b3-suitability-review']
assert len(roots)==1
index=roots[0];assert hashlib.sha256(index.read_bytes()).hexdigest()==PLAN['index_sha256']
all_rows=json.loads(index.read_text())['images']
rows=json.loads(zlib.decompress(base64.b85decode(PAYLOAD)))
out=Path('/kaggle/working/b3-training-review');out.mkdir(exist_ok=False)
for r in rows:
    original=all_rows[r['number']]
    assert r['split']=='train' and all(r[k]==original[k] for k in original)
    p=(index.parent/'thumbnails'/r['thumbnail']).resolve();assert p.is_relative_to(index.parent.resolve())
    assert p.stat().st_size<=512*1024
    with Image.open(p) as im:assert im.width<=320 and im.height<=320
    raw=p.read_bytes();(out/r['thumbnail']).write_bytes(raw)
    r['thumbnail_sha256']=hashlib.sha256(raw).hexdigest()
assert 'torch' not in sys.modules
(out/'index.json').write_text(json.dumps({'plan':PLAN,'rows':rows,'complete':True,'torch_loaded':False},indent=2))
with zipfile.ZipFile('/kaggle/working/b3-training-review.zip','x',compression=zipfile.ZIP_STORED) as z:
    for p in sorted(out.iterdir()):z.write(p,p.name)
print(json.dumps({'complete':True,'training_images':len(rows),'application_changed':False}),flush=True)
'''
    ast.parse(source)
    job = RUN / "review-job"
    job.mkdir(parents=True, exist_ok=False)
    (job / "export_review.py").write_text(source, encoding="utf-8")
    (job / "experiment-plan.json").write_text(json.dumps(plan,indent=2))
    (job / "kernel-metadata.json").write_text(json.dumps({"id":plan["id"],
        "title":"DermaSoul B3 Training Review 20261201", "code_file":"export_review.py",
        "language":"python", "kernel_type":"script", "is_private":True,
        "enable_gpu":False, "enable_tpu":False, "enable_internet":False,
        "dataset_sources":[], "kernel_sources":["arwadsabahat/dermasoul-b3-suitability-20261201"], "competition_sources":[]},indent=2))
    (RUN / "review-selection.json").write_text(json.dumps({"plan":plan,"rows":selected},indent=2))
    print(json.dumps(plan,indent=2))


if __name__ == "__main__":
    build()
