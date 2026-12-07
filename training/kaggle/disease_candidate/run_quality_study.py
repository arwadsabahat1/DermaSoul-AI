"""Private Kaggle GPU runner for a bounded B3 data/schedule comparison."""
import gc
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import traceback
import zipfile


def restore_manifests(payload):
    import copy
    original=payload['original']
    cleaned=copy.deepcopy(original)
    remove=set(payload['cleaning']['removed_training_paths'])
    known={r['path'] for r in original['samples']['train']}
    if not remove <= known:
        raise ValueError('Cleanup can reference training paths only')
    cleaned['samples']['train']=[r for r in original['samples']['train'] if r['path'] not in remove]
    updates=payload['cleaning']['metadata_updates']
    if set(updates)-{'training_quality_policy'}:
        raise ValueError('Unexpected manifest metadata change')
    cleaned.update(updates)
    return {'original':original,'cleaned':cleaned}


def select_trial(results):
    control = results[0]
    assert control["name"] == "control" and len({r["name"] for r in results}) == len(results)
    control_classes = {r["label"]:r for r in control["report"]["per_class"]}
    eligibility = []
    allowed = [control]
    for result in results[1:]:
        candidate = result["report"]
        classes = {r["label"]:r for r in candidate["per_class"]}
        assert set(classes) == set(control_classes)
        regressions = {label:control_classes[label]["recall"]-row["recall"] for label,row in classes.items()}
        gates = {"accuracy_higher_than_fresh_control":candidate["accuracy"]>control["report"]["accuracy"],
            "macro_f1_not_lower":candidate["macro_f1"]>=control["report"]["macro_f1"],
            "skin_cancer_recall_not_lower":regressions["Skin Cancer"]<=1e-12,
            "no_class_recall_loss_above_10_points":max(regressions.values())<=.10+1e-12}
        qualifies = all(gates.values())
        eligibility.append({"name":result["name"],"gates":gates,"eligible":qualifies,
                            "recall_regressions":regressions})
        if qualifies:
            allowed.append(result)
    # The first item wins a tie; the test score is never an input to this function.
    winner = max(allowed,key=lambda r:(r["report"]["macro_f1"],r["report"]["accuracy"]))
    return winner, eligibility


def run(plan, manifests, root, preflight):
    if not Path('/kaggle/input').is_dir() or not Path('/kaggle/working').is_dir():
        raise RuntimeError('Run only on Kaggle; never load the model on the local PC')
    import torch
    import train_candidate as baseline
    import train_tuned as tuned
    if not torch.cuda.is_available():
        raise RuntimeError('Kaggle GPU required')
    torch.set_num_threads(2)
    root = Path(root)
    scripts = root/'scripts'
    baseline.write_json(root/'experiment-plan.json',plan)

    def package(stage):
        baseline.write_json(root/'progress.json',{'stage':stage,'application_changed':False,
            'test_evaluation_started':(root/'test-evaluation-started.json').exists()})
        temporary = Path('/kaggle/working/dermasoul-b3-quality-study.zip.tmp')
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_STORED) as z:
            for p in sorted(root.rglob('*')):
                if p.is_file() and not p.name.endswith('.tmp') and '__pycache__' not in p.parts:
                    z.write(p,p.relative_to(root))
        temporary.replace('/kaggle/working/dermasoul-b3-quality-study.zip')

    def terminated(signum,frame):
        raise SystemExit('Kaggle termination '+str(signum))

    signal.signal(signal.SIGTERM,terminated)
    stage = 'failed'
    try:
        original, cleaned = manifests['original'], manifests['cleaned']
        assert original['labels']==cleaned['labels']==plan['labels']
        for split in ['validation','test']:
            assert original['samples'][split]==cleaned['samples'][split]
        dataset = baseline.find_dataset('/kaggle/input')
        for manifest in manifests.values():
            manifest['seed']=plan['seed']
            manifest['dataset_root']=str(dataset)
        verified = 0
        for split,rows in original['samples'].items():
            for row in rows:
                p=(dataset/row['path']).resolve()
                assert p.is_relative_to(dataset.resolve()) and baseline.digest(p)==row['sha256']
                verified+=1
        assert verified==14822
        baseline.write_json(root/'input-verification.json',{'all_original_image_hashes_verified':verified,
            'original_counts':plan['original_counts'],'cleaned_counts':plan['cleaned_counts'],
            'validation_membership_labels_hashes_unchanged':True,
            'historical_test_membership_labels_hashes_unchanged':True,'test_predictions_performed':False})
        preflight()
        package('gpu_preflight_passed')
        results=[]
        for trial in plan['trials']:
            name=trial['name'];folder=root/name;folder.mkdir(exist_ok=False)
            manifest=manifests[trial['data']]
            baseline.write_json(folder/'manifest.json',manifest)
            print(json.dumps({'stage':'trial_started','trial':name,'epochs_up_to':trial['epochs'],
                              'training_images':len(manifest['samples']['train'])}),flush=True)
            tuned.train(manifest,folder,policy=tuned.Policy(**trial['policy']),epochs=trial['epochs'],
                batch_size=16,workers=2,on_epoch=lambda epoch:package(name+'_epoch_'+str(epoch)) if epoch%6==0 else None)
            gc.collect();torch.cuda.empty_cache()
            subprocess.run([sys.executable,'-B',str(scripts/'diagnose_candidate.py'),
                '--experiment',str(folder),'--output',str(root/(name+'-diagnostics')),'--predict'],check=True)
            report=json.loads((folder/'best-validation.json').read_text())
            metadata=json.loads((folder/'candidate-metadata.json').read_text())
            assert baseline.digest(folder/'candidate.pth')==metadata['model_sha256']
            results.append({'name':name,'report':report,'checkpoint_sha256':metadata['model_sha256']})
            baseline.write_json(root/'validation-comparison.json',{'complete':len(results)==len(plan['trials']),
                'results':results,'selection_uses_test':False,'application_changed':False})
            package(name+'_completed')
        winner,eligibility=select_trial(results)
        lock={'winner':winner['name'],'checkpoint_sha256':winner['checkpoint_sha256'],
            'validation':winner['report'],'eligibility':eligibility,
            'selection_locked_before_test':True,'test_results_used_for_selection':False,
            'target_80_reached_on_validation':winner['report']['accuracy']>=.80,
            'evaluation_caveat':plan['evaluation_caveat'],'application_activation':False}
        baseline.write_json(root/'final-selection-lock.json',lock)
        package('candidate_locked_before_test')
        marker=root/'test-evaluation-started.json'
        if marker.exists():raise FileExistsError('No automatic second held-out test attempt')
        with marker.open('x') as stream:
            json.dump({'checkpoint_sha256':winner['checkpoint_sha256'],'attempt':1,
                'locked_selection_sha256':baseline.digest(root/'final-selection-lock.json')},stream,indent=2)
        folder=root/winner['name']
        test=baseline.evaluate_test(folder,folder/'candidate.pth')
        assert baseline.digest(folder/'candidate.pth')==winner['checkpoint_sha256']
        baseline.write_json(root/'final-historical-test.json',{'winner':winner['name'],
            'test_evaluation_attempts':1,'test':test,'application_changed':False,
            'historical_test_previously_examined':True,'independent_clinical_accuracy_established':False,
            'evaluation_caveat':plan['evaluation_caveat']})
        stage='complete'
    except BaseException as error:
        baseline.write_json(root/'failure.json',{'type':type(error).__name__,'message':str(error),
            'application_changed':False,'note':'No automatic rerun or second test attempt.'})
        traceback.print_exc()
        raise
    finally:
        package(stage)
        print(json.dumps({'stage':stage,'application_changed':False}),flush=True)
