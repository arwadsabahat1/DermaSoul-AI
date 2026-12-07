"""Prepare a bounded private Kaggle B3 study on the already approved split."""
from dataclasses import asdict
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

import train_tuned

HERE = Path(__file__).resolve().parent


def build(destination):
    previous = HERE.parent / "runs/mixup-20261129/results/dermasoul-mixup-experiment"
    manifest = json.loads((previous / "control/manifest.json").read_text())
    config = json.loads((previous / "control/experiment.json").read_text())
    control = json.loads((previous / "control/best-validation.json").read_text())
    verified = json.loads((HERE.parent / "runs/mixup-20261129/verified-comparison.json").read_text())
    if not verified["same_approved_split_verified"] or not verified["reports_recomputed_from_all_predictions"]:
        raise ValueError("The control must be verified before tuning")
    signature = hashlib.sha256(json.dumps(manifest["samples"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    sources = {name: (HERE / name).read_text(encoding="utf-8") for name in
               ("train_candidate.py", "train_tuned.py", "diagnose_candidate.py")}
    if hashlib.sha256(sources["train_candidate.py"].encode()).hexdigest() != config["source_sha256"]:
        raise ValueError("Baseline trainer changed since the verified control")
    plan = {"architecture": "efficientnet_b3", "dataset": "aealemran/skin-disease-dataset-22-class",
            "split_signature": signature, "counts": {key: len(rows) for key, rows in manifest["samples"].items()},
            "labels": manifest["labels"], "seed": 42, "epochs": 24, "batch_size": 16, "workers": 2,
            "control_policy": asdict(train_tuned.Policy()),
            "trials": [{"name": name, "policy": asdict(policy)} for name, policy in train_tuned.trials()],
            "prior_control": control, "control_runtime": {key: config[key] for key in ("torch", "torchvision", "cuda")},
            "checkpoint_selection": "validation_macro_f1; identical to the verified control",
            "repeat_candidate_rule": "Higher accuracy, no lower macro F1 or Skin Cancer recall than the control; repeat control and candidate at a new seed before conclusions.",
            "requires_repeat_before_activation": True, "application_activation": False, "test_evaluation": False,
            "accuracy_target": .85, "target_guaranteed": False, "timeout_seconds": 21600,
            "source_sha256": {name: hashlib.sha256(content.encode()).hexdigest() for name, content in sources.items()}}
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    source = """# Private isolated study: same B3, same images, same labels and validation split.
from pathlib import Path
import base64
import gc
import hashlib
import json
import subprocess
import sys
import zipfile
import zlib

ROOT = Path('/kaggle/working/dermasoul-b3-tuning')
ROOT.mkdir(exist_ok=False)
SCRIPTS = ROOT / 'scripts'
SCRIPTS.mkdir()
"""
    source += "SOURCES = " + repr(sources) + "\nPLAN = " + repr(plan) + "\n"
    source += "MANIFEST_B85 = " + repr(base64.b85encode(zlib.compress(json.dumps(manifest).encode(), 9)).decode()) + "\n"
    source += """for name, content in SOURCES.items():
    if hashlib.sha256(content.encode()).hexdigest() != PLAN['source_sha256'][name]:
        raise RuntimeError('Trainer source mismatch')
    (SCRIPTS / name).write_text(content, encoding='utf-8')
sys.path.insert(0, str(SCRIPTS))
import train_candidate as baseline
import train_tuned as tuned
baseline.write_json(ROOT / 'experiment-plan.json', PLAN)

def package(stage):
    temporary = Path('/kaggle/working/dermasoul-b3-tuning.zip.tmp')
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as stored:
        for path in sorted(ROOT.rglob('*')):
            if path.is_file() and not path.name.endswith('.tmp'):
                stored.write(path, path.relative_to(ROOT))
    temporary.replace('/kaggle/working/dermasoul-b3-tuning.zip')
    print(json.dumps({'stage': stage, 'archive_preserved': True}), flush=True)

def preflight():
    import torch
    import torchvision
    from PIL import Image, ImageDraw
    if not torch.cuda.is_available():
        raise RuntimeError('Kaggle CUDA GPU required; never run locally')
    for key, value in {'torch': torch.__version__, 'torchvision': torchvision.__version__, 'cuda': torch.version.cuda}.items():
        if value != PLAN['control_runtime'][key]:
            raise RuntimeError('Runtime changed from the previous control; a fresh full control is needed: ' + key)
    for _, policy in tuned.trials():
        policy.validate()
        model = tuned.make_model(policy)
        assert model.classifier[0].p == policy.dropout
        model.eval()
        probe = Image.new('RGB', (420, 300), (140, 100, 70))
        x = tuned.training_transforms(policy)(probe)
        assert tuple(x.shape) == (3, 300, 300) and torch.isfinite(x).all()
        with torch.inference_mode():
            scores = model.to('cuda')(x.unsqueeze(0).to('cuda'))
        assert tuple(scores.shape) == (1, 22) and torch.isfinite(scores).all()
        del model, scores, x
    gc.collect(); torch.cuda.empty_cache()
    # Check the complete new default training path against the original trainer.
    # These generated images and arbitrary labels have no clinical meaning and
    # are never included in the real experiment or reported as model accuracy.
    scratch = Path('/kaggle/temp/dermasoul-b3-policy-preflight')
    scratch.mkdir(parents=True, exist_ok=False)
    samples = {'train': [], 'validation': [], 'test': []}
    for i, label in enumerate(baseline.LABELS):
        for j in range(3):
            name = str(i) + '-' + str(j) + '.png'
            image = Image.new('RGB', (144, 160), (30 + i*7, 70 + j*30, 90 + i*3))
            ImageDraw.Draw(image).ellipse((30, 35, 100, 120), fill=(220-i*5, 110, 50+j*20))
            image.save(scratch / name)
            split = 'train' if j < 2 else 'validation'
            samples[split].append({'path': name, 'label': label, 'label_index': i, 'split': split,
                                   'sha256': baseline.digest(scratch / name)})
    mini = {'dataset_root': str(scratch), 'seed': 42, 'labels': baseline.LABELS, 'samples': samples, 'quarantine': []}
    for name in ('original', 'new-default'):
        output = scratch / name
        output.mkdir()
        baseline.write_json(output / 'manifest.json', mini)
        print(json.dumps({'stage': 'synthetic_training_equivalence_preflight', 'implementation': name}), flush=True)
        if name == 'original':
            baseline.train(mini, output, epochs=3, batch_size=16, workers=0)
        else:
            tuned.train(mini, output, epochs=3, batch_size=16, workers=0)
        gc.collect(); torch.cuda.empty_cache()
    original = torch.load(scratch / 'original/candidate.pth', map_location='cpu', weights_only=True)
    new = torch.load(scratch / 'new-default/candidate.pth', map_location='cpu', weights_only=True)
    if original.keys() != new.keys() or any(not torch.equal(value, new[key]) for key, value in original.items()):
        raise RuntimeError('New default trainer does not reproduce the original synthetic preflight checkpoint')
    del original, new
    gc.collect(); torch.cuda.empty_cache()
    baseline.write_json(ROOT / 'gpu-preflight.json', {'passed': True, 'default_training_checkpoint_bitwise_equal': True,
         'all_four_policy_forward_and_transform_checks_passed': True, 'synthetic_preflight_only': True,
         'gpu': torch.cuda.get_device_name(0), 'torch': torch.__version__, 'torchvision': torchvision.__version__})

manifest = json.loads(zlib.decompress(base64.b85decode(MANIFEST_B85)))
manifest['dataset_root'] = str(baseline.find_dataset('/kaggle/input'))
signature = hashlib.sha256(json.dumps(manifest['samples'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
if signature != PLAN['split_signature'] or manifest['labels'] != PLAN['labels']:
    raise RuntimeError('Approved split or disease label order changed')
dataset = Path(manifest['dataset_root'])
verified_count = 0
for split, rows in manifest['samples'].items():
    for row in rows:
        path = (dataset / row['path']).resolve()
        if not path.is_relative_to(dataset) or baseline.digest(path) != row['sha256']:
            raise RuntimeError('Dataset file changed since the approved audit')
        verified_count += 1
baseline.write_json(ROOT / 'input-verification.json', {'images_hash_verified': verified_count,
                    'split_signature': signature, 'counts': PLAN['counts'], 'labels_unchanged': True,
                    'test_predictions_performed': False})
preflight()
baseline.write_json(ROOT / 'comparison.json', {'complete': False, 'trials': [], 'app_changed': False, 'test_evaluated': False})
results = []
control = PLAN['prior_control']
cancer = baseline.LABELS.index('Skin Cancer')
for trial in PLAN['trials']:
    name = trial['name']
    output = ROOT / name
    output.mkdir()
    baseline.write_json(output / 'manifest.json', manifest)
    print(json.dumps({'stage': 'trial_started', 'trial': name, 'policy': trial['policy']}), flush=True)
    try:
        tuned.train(manifest, output, policy=tuned.Policy(**trial['policy']), epochs=PLAN['epochs'],
                    batch_size=PLAN['batch_size'], workers=PLAN['workers'],
                    on_epoch=lambda epoch: package(name + '_epoch_' + str(epoch)) if epoch % 6 == 0 else None)
        gc.collect()
        import torch
        torch.cuda.empty_cache()
        subprocess.run([sys.executable, '-B', str(SCRIPTS / 'diagnose_candidate.py'), '--experiment', str(output),
                        '--output', str(ROOT / (name + '-diagnostics')), '--predict'], check=True)
        report = json.loads((output / 'best-validation.json').read_text())
        guarded_improvement = (report['accuracy'] > control['accuracy'] and report['macro_f1'] >= control['macro_f1']
                               and report['per_class'][cancer]['recall'] >= control['per_class'][cancer]['recall'])
        results.append({'name': name, 'accuracy': report['accuracy'], 'macro_f1': report['macro_f1'],
                        'skin_cancer_recall': report['per_class'][cancer]['recall'], 'best_epoch': report['epoch'],
                        'accuracy_gain_points': 100*(report['accuracy']-control['accuracy']),
                        'qualifies_for_independent_seed_repeat': guarded_improvement,
                        'target_85_reached': report['accuracy'] >= .85})
        baseline.write_json(ROOT / 'comparison.json', {'complete': len(results) == len(PLAN['trials']),
             'same_split': True, 'control_accuracy': control['accuracy'], 'control_macro_f1': control['macro_f1'],
             'trials': results, 'app_changed': False, 'test_evaluated': False,
             'repeat_required_before_activation': True,
             'limitations': ['Single-seed validation comparisons; no final test claim.',
                            'Repeated tuning can overfit validation; patient independence remains unverified.']})
        print('TRIAL_RESULT', json.dumps(results[-1]), flush=True)
    finally:
        package(name + '_files_preserved')
print('TUNING_COMPLETE', json.dumps(results), flush=True)
package('complete')
"""
    ast.parse(source)
    (destination / "tuning_job.py").write_text(source, encoding="utf-8")
    (destination / "experiment-plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    metadata = {"id": "arwadsabahat/dermasoul-b3-tuning-20261129", "title": "DermaSoul B3 Tuning 20261129",
                "code_file": "tuning_job.py", "language": "python", "kernel_type": "script", "is_private": True,
                "enable_gpu": True, "enable_tpu": False, "enable_internet": True,
                "dataset_sources": [plan["dataset"]], "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(destination)
    return source, plan
