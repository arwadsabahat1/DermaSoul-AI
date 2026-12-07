"""Verify B1 result membership, selection and metrics without model imports."""
import argparse
import ast
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

import train_b1_baseline as trainer


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def verify(run):
    run=Path(run);root=run/'retrieved/dermasoul-b1-baseline'
    plan=read(run/'job/experiment-plan.json')
    assert read(root/'experiment-plan.json')==plan
    expected=Path(__file__).resolve().parent/'runs/clean-v1-20261129/frozen-manifest.json'
    assert digest(expected)==digest(root/'frozen-manifest.json')==plan['frozen_manifest_sha256']
    manifest=read(expected);metadata=read(root/'candidate-metadata.json')
    assert metadata['labels']==manifest['labels']==trainer.LABELS
    assert metadata['source_sha256']==plan['trainer_sha256']
    assert metadata['manifest_sha256']==plan['frozen_manifest_sha256']
    assert metadata['mixed_precision'] is False
    assert not metadata['activated_in_application'] and not metadata['current_application_model_accuracy_measured']
    assert metadata['strict_app_architecture_reload_passed']
    assert digest(root/'scripts/train_b1_baseline.py')==plan['trainer_sha256']
    binary_hash=digest(root/'candidate.pth')
    assert binary_hash==metadata['model_sha256']
    preflight=read(root/'gpu-preflight.json')
    assert preflight['passed'] and preflight['full_precision_recovery_verified']
    assert preflight['mixed_precision'] is False
    inputs=read(root/'input-verification.json')
    assert inputs['selected_images_hash_verified']==562 and inputs['counts']==plan['counts']
    assert inputs['manifest_sha256']==plan['frozen_manifest_sha256']
    verified={}
    for partition in ('validation','test'):
        expected_rows={item['representative']['path']:item for item in manifest['partitions'][partition]}
        seen=set();actual=[];predicted=[]
        with (root/(partition+'-predictions.csv')).open(encoding='utf-8',newline='') as stream:
            for row in csv.DictReader(stream):
                source=expected_rows[row['path']];representative=source['representative']
                assert row['path'] not in seen and row['sha256']==representative['sha256']
                assert row['source_group']==source['group_id'] and row['actual_label']==representative['label']
                truth=trainer.LABELS.index(row['actual_label']);guess=trainer.LABELS.index(row['predicted_label'])
                assert row['correct']==str(truth==guess)
                probabilities=[float(row['probability_'+label]) for label in trainer.LABELS]
                assert all(math.isfinite(value) and 0<=value<=1 for value in probabilities)
                assert math.isclose(sum(probabilities),1,abs_tol=1e-5)
                assert probabilities.index(max(probabilities))==guess
                seen.add(row['path']);actual.append(truth);predicted.append(guess)
        assert seen==set(expected_rows)
        result=trainer.classification_metrics(actual,predicted)
        report=read(root/(partition+'-report.json'))
        for key,value in result.items():
            if isinstance(value,float):assert math.isclose(report[key],value,abs_tol=1e-12)
            else:assert report[key]==value
        assert metadata[partition]['confusion_matrix_rows_actual_columns_predicted']==result['confusion_matrix_rows_actual_columns_predicted']
        verified[partition]=result
    final=read(root/'final-selection.json');history=read(root/'history.json')
    chosen=max(history,key=lambda row:(row['validation_macro_f1'],-row['validation_cross_entropy']))
    assert final['selection_locked_before_test'] and final['test_evaluated'] is False
    assert final['model_sha256']==binary_hash and final['selected_epoch']==metadata['best_epoch']==chosen['epoch']
    assert len(history)==metadata['epochs_completed']
    assert math.isclose(chosen['validation_accuracy'],verified['validation']['accuracy'],abs_tol=1e-12)
    assert math.isclose(chosen['validation_macro_f1'],verified['validation']['macro_f1'],abs_tol=1e-12)
    test=read(root/'test-report.json');assert test['test_evaluations']==1
    interval=trainer.wilson_interval(verified['test']['correct'],verified['test']['count'])
    assert all(math.isclose(a,b,abs_tol=1e-12) for a,b in zip(interval,test['accuracy_95pct_wilson_interval_exploratory'],strict=True))
    submitted=list((run/'submission-verification').glob('*.py'));assert len(submitted)==1
    assert submitted[0].read_text(encoding='utf-8')==(run/'job/baseline_job.py').read_text(encoding='utf-8')
    remote=read(run/'submission-verification/kernel-metadata.json')
    assert remote['is_private'] and remote['enable_gpu']
    reference=read(Path(__file__).resolve().parent/'original-checkpoint-reference.json')
    assert digest(Path(__file__).resolve().parents[3]/reference['path'])==reference['sha256']
    assert 'torch' not in sys.modules
    majority=metadata['majority_training_class_test_baseline']
    return {'verified':True,'remote_run':remote['id'],'same_frozen_split_verified':True,
            'all_validation_and_test_predictions_recomputed':True,'checkpoint_binary_sha256_verified':True,
            'submitted_source_matches_exactly':True,'gpu_preflight_passed':True,
            'full_precision_training_completed':True,'epochs_completed':len(history),'selected_epoch':chosen['epoch'],
            'validation':verified['validation'],'test':verified['test'],
            'test_accuracy_95pct_wilson_interval_exploratory':interval,
            'majority_training_class_test_baseline':majority,
            'reported_training_set_accuracy':metadata['training_set']['accuracy'],
            'training_set_predictions_independently_recomputed':False,
            'candidate_recommended_for_activation':False,
            'reason':'Held-out performance is weak; retain the deployed model and investigate data/learning behavior.',
            'active_b1_unchanged':True,'old_b1_accuracy_measured':False,'model_loaded_locally':False,
            'test_used_to_select_checkpoint':False,'target_85_reached':verified['test']['accuracy']>=.85,
            'limitations':manifest['limitations']}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run',type=Path,required=True);args=parser.parse_args()
    output=args.run/'verified-results.json'
    if output.exists():raise FileExistsError('Preserve prior verification evidence')
    report=verify(args.run)
    output.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({key:report[key] for key in ('verified','remote_run','epochs_completed','selected_epoch','candidate_recommended_for_activation','active_b1_unchanged','model_loaded_locally','reported_training_set_accuracy')},indent=2))
    print(json.dumps({name:report[name] for name in ('validation','test','majority_training_class_test_baseline')},indent=2))
