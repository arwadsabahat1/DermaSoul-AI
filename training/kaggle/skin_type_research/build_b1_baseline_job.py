"""Build a private Kaggle GPU job from the verified frozen B1 research split."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import re
import zlib

HERE = Path(__file__).resolve().parent
CLEAN = HERE / "runs/clean-v1-20261129"


def build(destination, *, run_id="arwadsabahat/dermasoul-b1-baseline-20261129"):
    if not re.fullmatch(r"arwadsabahat/dermasoul-b1-[a-z0-9-]+", run_id):
        raise ValueError("Use a dedicated private DermaSoul B1 experiment identifier")
    manifest_bytes = (CLEAN / "frozen-manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    verified = json.loads((CLEAN / "independent-verification.json").read_text(encoding="utf-8-sig"))
    signature = hashlib.sha256(manifest_bytes).hexdigest()
    if (signature != verified["frozen_manifest_sha256"] or not verified["verified"]
            or not verified["active_model_unchanged"] or not verified["all_selected_representatives_reviewed"]):
        raise ValueError("The frozen research split must pass verification first")
    if manifest["labels"] != ["dry", "normal", "oily"]:
        raise ValueError("B1 app label contract changed")
    reference = json.loads((HERE / "original-checkpoint-reference.json").read_text(encoding="utf-8-sig"))
    with (HERE.parents[2] / reference["path"]).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != reference["sha256"]:
            raise ValueError("Active B1 changed from the recorded original")
    trainer = (HERE / "train_b1_baseline.py").read_text(encoding="utf-8")
    ast.parse(trainer)
    plan = {"id": run_id, "private": True,
            "dataset": manifest["source_dataset"], "frozen_manifest_sha256": signature,
            "trainer_sha256": hashlib.sha256(trainer.encode()).hexdigest(),
            "counts": {name: len(rows) for name, rows in manifest["partitions"].items()},
            "labels": manifest["labels"], "maximum_epochs": 30, "timeout_seconds": 7200,
            "checkpoint_selection": "validation macro F1; tie-break lower validation cross entropy",
            "heldout_test_policy": "One evaluation only after the validation-selected checkpoint is locked",
            "original_app_checkpoint_sha256": reference["sha256"],
            "application_weights_uploaded": False, "application_activation": False,
            "mixed_precision": False,
            "accuracy_target": .85, "target_guaranteed": False,
            "limitations": manifest["limitations"]}
    source = """# Private isolated B1 research job. Never runs on the user's PC.
import base64
import hashlib
import json
from pathlib import Path
import signal
import sys
import traceback
import zipfile
import zlib

if not Path('/kaggle/input').is_dir() or not Path('/kaggle/working').is_dir():
    raise RuntimeError('This job runs only inside Kaggle; never execute locally')
ROOT = Path('/kaggle/working/dermasoul-b1-baseline')
ROOT.mkdir(exist_ok=False)
"""
    source += "TRAINER = " + repr(trainer) + "\nPLAN = " + repr(plan) + "\n"
    source += "MANIFEST_B85 = " + repr(base64.b85encode(zlib.compress(manifest_bytes, 9)).decode()) + "\n"
    source += """if hashlib.sha256(TRAINER.encode()).hexdigest() != PLAN['trainer_sha256']:
    raise RuntimeError('Trainer source hash changed')
scripts = ROOT / 'scripts'
scripts.mkdir()
(scripts / 'train_b1_baseline.py').write_text(TRAINER, encoding='utf-8')
manifest_bytes = zlib.decompress(base64.b85decode(MANIFEST_B85))
if hashlib.sha256(manifest_bytes).hexdigest() != PLAN['frozen_manifest_sha256']:
    raise RuntimeError('Frozen manifest changed')
(ROOT / 'frozen-manifest.json').write_bytes(manifest_bytes)
manifest = json.loads(manifest_bytes)
sys.path.insert(0, str(scripts))
import train_b1_baseline as trainer
trainer.write_json(ROOT / 'experiment-plan.json', PLAN)
trainer.write_json(ROOT / 'training-policy.json', trainer.POLICY)

def package(stage):
    trainer.write_json(ROOT / 'progress.json', {'stage': stage, 'app_changed': False,
                       'frozen_manifest_sha256': PLAN['frozen_manifest_sha256']})
    temporary = Path('/kaggle/working/dermasoul-b1-baseline.zip.tmp')
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(ROOT.rglob('*')):
            if path.is_file() and not path.name.endswith('.tmp') and '__pycache__' not in path.parts:
                archive.write(path, path.relative_to(ROOT))
    temporary.replace('/kaggle/working/dermasoul-b1-baseline.zip')

def terminated(signum, frame):
    raise SystemExit('Kaggle termination signal ' + str(signum))

signal.signal(signal.SIGTERM, terminated)
stage = 'failed'
try:
    roots = sorted({p.parent.resolve() for p in Path('/kaggle/input').rglob('train')
                    if p.is_dir() and (p.parent/'test').is_dir() and (p.parent/'valid').is_dir()})
    if len(roots) != 1:
        raise RuntimeError('Attach only the audited dry/normal/oily dataset')
    verification = trainer.verify_inputs(manifest, roots[0], PLAN['frozen_manifest_sha256'], ROOT/'frozen-manifest.json')
    trainer.write_json(ROOT / 'input-verification.json', verification)
    package('inputs_verified')
    print(json.dumps({'stage': 'inputs_verified', **verification}), flush=True)
    trainer.train(manifest, roots[0], ROOT, package)
    stage = 'complete'
except BaseException as exc:
    trainer.write_json(ROOT / 'failure.json', {'type': type(exc).__name__, 'message': str(exc),
                       'app_changed': False, 'note': 'Partial history and best candidate are retained if available.'})
    traceback.print_exc()
    raise
finally:
    package(stage)
    print(json.dumps({'stage': stage, 'archive': '/kaggle/working/dermasoul-b1-baseline.zip',
                      'activated_in_application': False}), flush=True)
"""
    ast.parse(source)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "baseline_job.py").write_text(source, encoding="utf-8")
    metadata = {"id": plan["id"], "title": "DermaSoul B1 " + run_id.rsplit("/", 1)[-1].removeprefix("dermasoul-b1-").replace("-", " "),
                "code_file": "baseline_job.py", "language": "python", "kernel_type": "script",
                "is_private": True, "enable_gpu": True, "enable_tpu": False, "enable_internet": True,
                "dataset_sources": [manifest["source_dataset"]], "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (destination / "experiment-plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", type=Path, default=HERE / "runs/baseline-20261129/job")
    parser.add_argument("--run-id", default="arwadsabahat/dermasoul-b1-baseline-20261129")
    args = parser.parse_args()
    print(json.dumps(build(args.destination, run_id=args.run_id), indent=2))
