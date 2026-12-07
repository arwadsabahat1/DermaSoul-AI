"""Prepare a private GPU experiment after every similarity candidate is reviewed."""
import hashlib
import json
from pathlib import Path

from build_audit_job import split_signature


ROOT = Path(__file__).resolve().parent


def validate_review(audit, review):
    if not audit["complete"]:
        raise ValueError("Image audit is incomplete")
    pairs = audit["identical_decoded_pixel_pairs"] + audit["strict_perceptual_candidates"]
    expected = {tuple(sorted((row["a"], row["b"]))) for row in pairs}
    identical = {tuple(sorted((row["a"], row["b"]))) for row in audit["identical_decoded_pixel_pairs"]}
    decisions = {}
    groups = []
    for row in review["decisions"]:
        key = tuple(sorted((row["a"], row["b"])))
        if key not in expected or key in decisions or row["decision"] not in {"same_image", "different_image"}:
            raise ValueError("Review contains an unknown, repeated or unresolved pair")
        if key in identical and row["decision"] != "same_image":
            raise ValueError("Decoded-pixel identity cannot be dismissed as a different image")
        decisions[key] = row["decision"]
        if row["decision"] == "same_image":
            groups.append(list(key))
    if set(decisions) != expected:
        raise ValueError("Every candidate needs review before GPU training")
    return groups


def build(destination, audit_path, review_path):
    audit_path, review_path = Path(audit_path), Path(review_path)
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if review["audit_sha256"] != hashlib.sha256(audit_path.read_bytes()).hexdigest():
        raise ValueError("Decisions refer to a different audit")
    groups = validate_review(audit, review)
    old_manifest = json.loads((ROOT.parent / "recovered-20261128T164900860072Z/experiment/manifest.json").read_text())
    old_best = json.loads((ROOT.parent / "recovered-20261128T164900860072Z/experiment/best-validation.json").read_text())
    sources = {name: (ROOT / name).read_text(encoding="utf-8") for name in
               ["train_candidate.py", "train_regularized.py", "diagnose_candidate.py", "reviewed_groups.py"]}
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    plan = {"reviewed_groups": groups, "audit_sha256": review["audit_sha256"],
            "review_sha256": hashlib.sha256(review_path.read_bytes()).hexdigest(),
            "original_split_signature": split_signature(old_manifest),
            "fresh_control_required": bool(groups), "original_best_validation": old_best,
            "epochs": 24, "mixup_alpha": .2, "mixup_probability": .5,
            "application_activation": False, "test_evaluation": False,
            "accuracy_target": .85, "target_is_not_a_guarantee": True}
    source = """# Private isolated model experiment. No app imports or patient data.
from pathlib import Path
import gc
import hashlib
import json
import subprocess
import sys
import zipfile

ROOT = Path('/kaggle/working/dermasoul-mixup-experiment')
ROOT.mkdir(exist_ok=False)
SCRIPTS = ROOT / 'scripts'
SCRIPTS.mkdir()
"""
    source += "SOURCES = " + repr(sources) + "\nPLAN = " + repr(plan) + "\n"
    source += """for name, content in SOURCES.items():
    (SCRIPTS / name).write_text(content, encoding='utf-8')
(ROOT / 'experiment-plan.json').write_text(json.dumps(PLAN, indent=2))
sys.path.insert(0, str(SCRIPTS))
import train_candidate as baseline
import train_regularized as experiment
import reviewed_groups

def package(stage):
    temporary = Path('/kaggle/working/dermasoul-mixup-experiment.zip.tmp')
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as archive:
        for path in ROOT.rglob('*'):
            if path.is_file():
                archive.write(path, path.relative_to(ROOT))
    temporary.replace('/kaggle/working/dermasoul-mixup-experiment.zip')
    print(json.dumps({'stage': stage, 'archive_preserved': True}), flush=True)

def preflight():
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError('GPU required; this experiment never falls back to local inference.')
    torch.manual_seed(42)
    logits = torch.randn(4, 22, device='cuda', requires_grad=True)
    labels = torch.tensor([0, 1, 14, 21], device='cuda')
    permuted = labels[torch.tensor([2, 0, 3, 1], device='cuda')]
    weights = torch.linspace(.5, 1.5, 22, device='cuda')
    criterion = torch.nn.CrossEntropyLoss(weight=weights, label_smoothing=.05)
    coefficient = .3
    mixed_loss = coefficient * criterion(logits, labels) + (1-coefficient) * criterion(logits, permuted)
    logp = logits.log_softmax(1)
    def numerator(target):
        hard = -.95 * weights[target] * logp[torch.arange(4, device='cuda'), target]
        smooth = -.05/22 * (weights[None, :] * logp).sum(1)
        return hard + smooth
    reference = (coefficient * numerator(labels) + (1-coefficient) * numerator(permuted)).sum() / weights[labels].sum()
    torch.testing.assert_close(mixed_loss, reference)
    mixed_loss.backward()
    if not torch.isfinite(logits.grad).all():
        raise RuntimeError('MixUp preflight produced invalid gradients')
    baseline.write_json(ROOT / 'gpu-preflight.json', {'weighted_mixup_loss_and_gradients_passed': True,
                         'torch': torch.__version__, 'gpu': torch.cuda.get_device_name(0),
                         'gpu_memory_bytes': torch.cuda.get_device_properties(0).total_memory})
    del logits, labels, permuted, mixed_loss, reference
    gc.collect(); torch.cuda.empty_cache()

dataset = baseline.find_dataset('/kaggle/input')
manifest = baseline.audit(dataset, ROOT / 'original-audit')
signature = hashlib.sha256(json.dumps(manifest['samples'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
if signature != PLAN['original_split_signature']:
    raise RuntimeError('Original image membership changed; no GPU experiment was started.')
approved = reviewed_groups.apply_groups(manifest, PLAN['reviewed_groups'])
preflight()
results = {}
trials = ['control', 'mixup'] if PLAN['fresh_control_required'] else ['mixup']
if not PLAN['fresh_control_required']:
    results['control'] = PLAN['original_best_validation']
for trial in trials:
    output = ROOT / trial
    output.mkdir()
    baseline.write_json(output / 'manifest.json', approved)
    try:
        if trial == 'control':
            baseline.train(approved, output, epochs=24, batch_size=16, workers=2)
        else:
            experiment.train(approved, output, epochs=24, batch_size=16, workers=2,
                             mixup_alpha=PLAN['mixup_alpha'], mixup_probability=PLAN['mixup_probability'])
        gc.collect()
        import torch
        torch.cuda.empty_cache()
        subprocess.run([sys.executable, '-B', str(SCRIPTS / 'diagnose_candidate.py'),
                        '--experiment', str(output), '--output', str(ROOT / (trial + '-diagnostics')),
                        '--predict'], check=True)
        results[trial] = json.loads((output / 'best-validation.json').read_text())
        print('CLASS_REPORT_' + trial.upper(), json.dumps(results[trial]), flush=True)
    finally:
        package(trial + '_files_preserved')

control, candidate = results['control'], results['mixup']
cancer = baseline.LABELS.index('Skin Cancer')
comparison = {'same_split_comparison': True, 'fresh_control_trained': PLAN['fresh_control_required'],
              'control_accuracy': control['accuracy'], 'mixup_accuracy': candidate['accuracy'],
              'accuracy_gain_points': 100*(candidate['accuracy']-control['accuracy']),
              'control_macro_f1': control['macro_f1'], 'mixup_macro_f1': candidate['macro_f1'],
              'control_skin_cancer_recall': control['per_class'][cancer]['recall'],
              'mixup_skin_cancer_recall': candidate['per_class'][cancer]['recall'],
              'target_85_reached': candidate['accuracy'] >= .85,
              'app_changed': False, 'test_evaluated': False,
              'limitations': ['Validation guided model selection; this is not a clinical validation.',
                              'Grouping reviewed matches does not establish patient independence.']}
baseline.write_json(ROOT / 'comparison.json', comparison)
print('COMPARISON_JSON', json.dumps(comparison), flush=True)
package('complete')
"""
    (destination / "experiment_job.py").write_text(source, encoding="utf-8")
    (destination / "experiment-plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    metadata = {"id": "arwadsabahat/dermasoul-mixup-20261129", "title": "DermaSoul MixUp 20261129",
                "code_file": "experiment_job.py", "language": "python", "kernel_type": "script",
                "is_private": True, "enable_gpu": True, "enable_tpu": False, "enable_internet": True,
                "dataset_sources": ["aealemran/skin-disease-dataset-22-class"],
                "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(destination)
    return source, plan
