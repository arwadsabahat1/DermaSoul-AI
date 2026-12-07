"""Check submitted source and recompute completed B3 results without local Torch."""
import csv
import hashlib
import json
import math
from pathlib import Path
import sys
import zipfile

from build_training_quality_export import BASE, RUN, sha
from freeze_training_quality_selection import signature
from run_quality_study import select_trial
from verify_completed_mixup import verify_trial
import train_candidate as baseline


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def submission():
    job=RUN/'training-job-v2'
    assert sha(job/'quality_study.py')==sha(RUN/'training-submission/dermasoul-b3-quality-study-20261201.py')
    plan=read(job/'experiment-plan.json')
    meta=read(RUN/'training-submission/kernel-metadata.json')
    assert meta['id']==plan['id'] and meta['is_private'] and meta['enable_gpu']
    assert meta['machine_shape']=='NvidiaTeslaT4'
    assert meta['dataset_sources']==[plan['dataset']] and not meta['kernel_sources']
    assert not plan['application_activation']
    return {'verified':True,'id':meta['id'],'private':True,'gpu':meta['machine_shape'],
        'submitted_source_sha256':sha(job/'quality_study.py'),'training_plan_sha256':sha(job/'experiment-plan.json')}


def extract():
    archive_path=RUN/'results/dermasoul-b3-quality-study.zip'
    out=RUN/'retrieved/dermasoul-b3-quality-study'
    if out.exists():raise FileExistsError('Preserve existing research result')
    with zipfile.ZipFile(archive_path) as z:
        entries=z.infolist()
        assert len(entries)<=200 and sum(r.file_size for r in entries)<=256*1024*1024
        names=set()
        for row in entries:
            p=Path(row.filename)
            assert not p.is_absolute() and '..' not in p.parts and ':' not in row.filename and '\\' not in row.filename
            assert row.filename.casefold() not in names and row.file_size<=64*1024*1024
            assert (row.external_attr>>16)&0o170000!=0o120000
            names.add(row.filename.casefold())
        assert z.testzip() is None
        out.mkdir(parents=True)
        for row in entries:
            if row.is_dir():continue
            target=(out/row.filename).resolve();assert target.is_relative_to(out.resolve())
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(row) as src,target.open('xb') as dst:
                for block in iter(lambda:src.read(1024*1024),b''):dst.write(block)
    (RUN/'result-archive-integrity.json').write_text(json.dumps({'archive_sha256':sha(archive_path),
        'bytes':archive_path.stat().st_size,'all_crcs_verified':True,'entries':len(entries),
        'model_deserialized':False,'application_changed':False},indent=2))


def verify():
    submitted=submission()
    root=RUN/'retrieved/dermasoul-b3-quality-study'
    plan=read(RUN/'training-job-v2/experiment-plan.json')
    assert read(root/'experiment-plan.json')==plan
    assert read(root/'progress.json')['stage']=='complete' and not (root/'failure.json').exists()
    for name,digest in plan['source_sha256'].items():assert sha(root/'scripts'/name)==digest
    inputs=read(root/'input-verification.json')
    assert inputs['all_original_image_hashes_verified']==14822
    assert inputs['validation_membership_labels_hashes_unchanged'] and inputs['historical_test_membership_labels_hashes_unchanged']
    assert not inputs['test_predictions_performed'] and read(root/'gpu-preflight.json')['passed']
    original=read(BASE/'runs/data-audit-20261129-v2/approved-manifest.json')
    cleaned=read(RUN/'cleaned-training-manifest.json')
    results=[]
    details=[]
    for trial in plan['trials']:
        name=trial['name'];folder=root/name
        manifest=read(folder/'manifest.json')
        expected=original if trial['data']=='original' else cleaned
        assert manifest['samples']==expected['samples'] and manifest['labels']==baseline.LABELS
        assert manifest['seed']==plan['seed']==43
        assert signature(manifest['samples']['validation'])==plan['validation_signature']
        assert signature(manifest['samples']['test'])==plan['test_signature']
        config=read(folder/'experiment.json')
        assert config['epochs']==trial['epochs']
        assert all(config[k]==v for k,v in trial['policy'].items())
        assert config['preprocessing']=={'resize':[300,300],'mean':baseline.MEAN,'std':baseline.STD}
        assert config['source_sha256']==plan['source_sha256']['train_tuned.py']
        for k,v in plan['control_runtime'].items():assert config[k]==v
        result,predictions=verify_trial(root,name)
        assert len(predictions)==2021
        assert sha(folder/'candidate.pth')==result['checkpoint_sha256']
        report=read(folder/'best-validation.json')
        results.append({'name':name,'report':report,'checkpoint_sha256':result['checkpoint_sha256']})
        details.append({'name':name,**result,'checkpoint_binary_verified':True})
    comparison=read(root/'validation-comparison.json')
    assert comparison['complete'] and comparison['results']==results and not comparison['selection_uses_test']
    winner,eligibility=select_trial(results)
    lock=read(root/'final-selection-lock.json')
    assert lock['winner']==winner['name'] and lock['checkpoint_sha256']==winner['checkpoint_sha256']
    assert lock['eligibility']==eligibility and lock['selection_locked_before_test']
    assert not lock['test_results_used_for_selection'] and not lock['application_activation']
    marker=read(root/'test-evaluation-started.json')
    assert marker['attempt']==1 and marker['checkpoint_sha256']==winner['checkpoint_sha256']
    assert marker['locked_selection_sha256']==sha(root/'final-selection-lock.json')
    expected={r['path']:r for r in original['samples']['test']}
    seen=set();actual=[];guesses=[]
    with (root/winner['name']/'test-predictions.csv').open(newline='',encoding='utf-8') as stream:
        for row in csv.DictReader(stream):
            source=expected[row['path']]
            assert row['path'] not in seen and row['sha256']==source['sha256']
            assert row['actual_label']==source['label']
            seen.add(row['path']);actual.append(baseline.LABELS.index(row['actual_label']));guesses.append(baseline.LABELS.index(row['predicted_label']))
    assert seen==set(expected) and len(seen)==1415
    metrics=baseline.metrics(actual,guesses)
    report=read(root/winner['name']/'test-report.json')
    for k,v in metrics.items():
        if isinstance(v,float):assert math.isclose(v,report[k],abs_tol=1e-12)
        else:assert v==report[k]
    assert report['model_sha256']==winner['checkpoint_sha256']
    final=read(root/'final-historical-test.json')
    assert final['test_evaluation_attempts']==1 and final['winner']==winner['name'] and final['test']==report
    for trial in results:
        if trial['name']!=winner['name']:assert not (root/trial['name']/'test-report.json').exists()
    assert 'torch' not in sys.modules
    return {'verified':True,'submission':submitted,'all_validation_predictions_recomputed':True,
        'all_historical_test_predictions_recomputed':True,'all_checkpoint_binaries_sha256_verified':True,
        'trials':details,'winner':winner['name'],'winner_validation':winner['report'],
        'historical_test':metrics,'test_attempts':1,'selection_locked_before_test':True,
        'application_changed':False,'model_loaded_locally':False,'clinical_accuracy_established':False,
        'target_80_validation_reached':winner['report']['accuracy']>=.80,
        'evaluation_caveat':plan['evaluation_caveat']}


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--submission-only',action='store_true');parser.add_argument('--extract',action='store_true')
    args=parser.parse_args()
    if args.submission_only:
        result=submission();target=RUN/'training-submission/verified-submission.json'
    else:
        if args.extract:extract()
        result=verify();target=RUN/'verified-results.json'
    if target.exists():raise FileExistsError('Preserve completed verification')
    target.write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
