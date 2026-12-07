"""Verify downloaded B3 tuning predictions without importing model runtimes."""
import argparse
import gc
import hashlib
import json
import math
from pathlib import Path

from verify_completed_mixup import read, split_signature, verify_trial


def verify(root):
    root = Path(root)
    base = Path(__file__).resolve().parents[1]
    plan = read(base / 'runs/b3-tuning-20261129/job/experiment-plan.json')
    assert read(root / 'experiment-plan.json') == plan
    source_files_verified = []
    for name, expected_hash in plan['source_sha256'].items():
        saved_source = root / 'scripts' / name
        if saved_source.exists():
            assert hashlib.sha256(saved_source.read_bytes()).hexdigest() == expected_hash
            source_files_verified.append(name)
    preflight = read(root / 'gpu-preflight.json')
    assert preflight['passed'] and preflight['default_training_checkpoint_bitwise_equal']
    assert preflight['all_four_policy_forward_and_transform_checks_passed']
    comparison = read(root / 'comparison.json')
    assert comparison['complete'] and comparison['same_split']
    assert not comparison['app_changed'] and not comparison['test_evaluated']
    assert comparison['repeat_required_before_activation']
    signature, counts = split_signature(base / 'runs/data-audit-20261129-v2/approved-manifest.json')
    assert signature == plan['split_signature'] and counts == plan['counts']
    inputs = read(root / 'input-verification.json')
    assert inputs['split_signature'] == signature and inputs['counts'] == counts
    assert inputs['images_hash_verified'] == sum(counts.values())
    assert inputs['labels_unchanged'] and not inputs['test_predictions_performed']
    assert [row['name'] for row in comparison['trials']] == [row['name'] for row in plan['trials']]
    control = plan['prior_control']
    assert math.isclose(comparison['control_accuracy'], control['accuracy'], abs_tol=1e-12)
    cancer_recall = next(row['recall'] for row in control['per_class'] if row['label'] == 'Skin Cancer')
    trials = []
    for trial, saved in zip(plan['trials'], comparison['trials'], strict=True):
        name = trial['name']
        observed_signature, observed_counts = split_signature(root / name / 'manifest.json')
        assert observed_signature == signature and observed_counts == counts
        config = read(root / name / 'experiment.json')
        for key, value in trial['policy'].items():
            assert config[key] == value
        assert config['seed'] == plan['seed']
        assert config['source_sha256'] == plan['source_sha256']['train_tuned.py']
        assert config['baseline_helpers_sha256'] == plan['source_sha256']['train_candidate.py']
        for key, value in plan['control_runtime'].items():
            assert config[key] == value
        result, predictions = verify_trial(root, name)
        del predictions
        gc.collect()
        for metric in ('accuracy', 'macro_f1', 'skin_cancer_recall', 'best_epoch'):
            assert math.isclose(saved[metric], result[metric], abs_tol=1e-12)
        gain = 100 * (result['accuracy'] - control['accuracy'])
        qualifies = (result['accuracy'] > control['accuracy'] and
                     result['macro_f1'] >= control['macro_f1'] and
                     result['skin_cancer_recall'] >= cancer_recall)
        assert saved['qualifies_for_independent_seed_repeat'] == qualifies
        assert saved['target_85_reached'] == (result['accuracy'] >= .85)
        assert math.isclose(saved['accuracy_gain_points'], gain, abs_tol=1e-12)
        checkpoint = root / name / 'candidate.pth'
        checkpoint_verified = False
        if checkpoint.exists():
            with checkpoint.open('rb') as stream:
                assert hashlib.file_digest(stream, 'sha256').hexdigest() == result['checkpoint_sha256']
            checkpoint_verified = True
        trials.append({'name': name, **result, 'accuracy_gain_points': gain,
                       'qualifies_for_independent_seed_repeat': qualifies,
                       'checkpoint_binary_hash_verified': checkpoint_verified})
    best = max(trials, key=lambda row: row['accuracy'])
    report = {'verified': True, 'all_validation_predictions_independently_recomputed': True,
              'same_frozen_split_verified': True, 'split_signature': signature, 'counts': counts,
              'source_and_runtime_metadata_verified': True, 'gpu_preflight_passed': True,
              'downloaded_source_hashes_verified': source_files_verified,
              'control_accuracy': control['accuracy'], 'control_macro_f1': control['macro_f1'],
              'control_skin_cancer_recall': cancer_recall, 'trials': trials,
              'best_validation_trial': best['name'], 'best_validation_accuracy': best['accuracy'],
              'target_85_reached': best['accuracy'] >= .85,
              'independent_seed_repeat_required': True, 'historical_test_evaluated': False,
              'model_deserialized_locally': False, 'application_weights_changed': False,
              'limitations': comparison['limitations']}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('Use a new verification report path')
    report = verify(args.root)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'trials'}, indent=2))
