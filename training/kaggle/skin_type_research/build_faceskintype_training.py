"""Build exactly one private GPU experiment against the sealed new B1 split."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

from curate_faceskintype import HERE, RUN, sha, save
from freeze_faceskintype import verify

DESTINATION = HERE / "runs/faceskintype-baseline-20261201"


def build(destination=DESTINATION / "job"):
    raw = (RUN / "frozen-manifest.json").read_bytes()
    manifest = json.loads(raw)
    verified = json.loads((RUN / "independent-verification.json").read_text())
    assert verified["frozen_manifest_sha256"] == hashlib.sha256(raw).hexdigest()
    assert verified["verified"] and verified["all_selected_representatives_reviewed"]
    assert verify(manifest, json.loads((RUN / "curation-draft-v2.json").read_text()))["counts"] == verified["counts"]
    assert manifest["visual_review_sha256"] == sha(RUN / "visual-review.json")
    reference = json.loads((HERE / "original-checkpoint-reference.json").read_text(encoding="utf-8-sig"))
    assert sha(HERE.parents[2] / reference["path"]) == reference["sha256"]
    trainer = (HERE / "train_b1_baseline.py").read_text(encoding="utf-8")
    ast.parse(trainer)
    plan = {"id": "arwadsabahat/dermasoul-b1-faceskintype-train-20261201",
        "source_dataset": manifest["source_dataset"], "private": True, "gpu": "NvidiaTeslaT4",
        "frozen_manifest_sha256": hashlib.sha256(raw).hexdigest(), "trainer_sha256": hashlib.sha256(trainer.encode()).hexdigest(),
        "counts": manifest["expected_counts"], "maximum_epochs": 30, "timeout_seconds": 7200,
        "precision": "float32", "checkpoint_selection": "validation macro F1, tie lower cross entropy",
        "test_policy": "One evaluation attempt after selected checkpoint SHA lock; no retry or test-based reselection",
        "original_app_checkpoint_sha256": reference["sha256"], "application_activation": False,
        "clinical_accuracy_claim": False, "target_guaranteed": False, "limitations": manifest["limitations"]}
    source = 'import base64,hashlib,json,signal,sys,traceback,zipfile,zlib\nfrom pathlib import Path\n'
    source += 'PLAN=' + repr(plan) + '\nTRAINER=' + repr(trainer) + '\n'
    source += 'MANIFEST=' + repr(base64.b85encode(zlib.compress(raw,9)).decode()) + '\n'
    source += '''if not Path('/kaggle/input').is_dir():raise RuntimeError('Kaggle GPU only; never execute locally')
ROOT=Path('/kaggle/working/dermasoul-b1-baseline');ROOT.mkdir(exist_ok=False)
assert hashlib.sha256(TRAINER.encode()).hexdigest()==PLAN['trainer_sha256']
scripts=ROOT/'scripts';scripts.mkdir();(scripts/'train_b1_baseline.py').write_text(TRAINER,encoding='utf-8')
raw=zlib.decompress(base64.b85decode(MANIFEST))
assert hashlib.sha256(raw).hexdigest()==PLAN['frozen_manifest_sha256']
(ROOT/'frozen-manifest.json').write_bytes(raw);manifest=json.loads(raw)
sys.path.insert(0,str(scripts));import train_b1_baseline as trainer
trainer.write_json(ROOT/'experiment-plan.json',PLAN)
trainer.write_json(ROOT/'training-policy.json',trainer.POLICY)
def package(stage):
    trainer.write_json(ROOT/'progress.json',{'stage':stage,'application_changed':False,'manifest_sha256':PLAN['frozen_manifest_sha256']})
    temp=Path('/kaggle/working/dermasoul-b1-baseline.zip.tmp')
    with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_STORED) as z:
        for p in sorted(ROOT.rglob('*')):
            if p.is_file() and not p.name.endswith('.tmp') and '__pycache__' not in p.parts:z.write(p,p.relative_to(ROOT))
    temp.replace('/kaggle/working/dermasoul-b1-baseline.zip')
def terminate(signum,frame):raise SystemExit('Kaggle termination '+str(signum))
signal.signal(signal.SIGTERM,terminate)
stage='failed'
try:
    roots={p.parent.resolve() for p in Path('/kaggle/input').rglob('face skin type') if p.is_dir()}
    assert len(roots)==1
    dataset=roots.pop()
    checks=trainer.verify_inputs(manifest,dataset,PLAN['frozen_manifest_sha256'],ROOT/'frozen-manifest.json',expected_counts=PLAN['counts'])
    trainer.write_json(ROOT/'input-verification.json',checks)
    package('inputs_verified');print(json.dumps({'stage':'inputs_verified',**checks}),flush=True)
    trainer.train(manifest,dataset,ROOT,package)
    stage='complete'
except BaseException as error:
    trainer.write_json(ROOT/'failure.json',{'type':type(error).__name__,'message':str(error),'application_changed':False})
    traceback.print_exc();raise
finally:
    package(stage)
    print(json.dumps({'stage':stage,'archive':'/kaggle/working/dermasoul-b1-baseline.zip','application_changed':False}),flush=True)
'''
    ast.parse(source)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "baseline_job.py").write_text(source, encoding="utf-8")
    save(destination / "experiment-plan.json", plan)
    save(destination / "kernel-metadata.json", {"id": plan["id"],
        "title": "DermaSoul B1 FaceSkinType Train 20261201", "code_file": "baseline_job.py",
        "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": True, "enable_tpu": False, "enable_internet": True,
        "dataset_sources": [plan["source_dataset"]], "kernel_sources": [], "competition_sources": []})
    return plan


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
