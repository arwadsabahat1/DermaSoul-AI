"""Seal fresh-control, cleaned-data and longer-schedule B3 trials."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

from build_training_quality_export import BASE, HERE, RUN, sha


def build(destination=None):
    destination = Path(destination) if destination else RUN/'training-job-v2'
    verification=json.loads((RUN/'cleaning-verification.json').read_text())
    original_path=BASE/'runs/data-audit-20261129-v2/approved-manifest.json'
    clean_path=RUN/'cleaned-training-manifest.json'
    assert verification['verified'] and sha(original_path)==verification['original_manifest_sha256']
    assert sha(clean_path)==verification['cleaned_manifest_sha256']
    assert sha(RUN/'training-visual-review.json')==verification['visual_review_sha256']
    assert sha(RUN/'confirmed-training-links-v2.json')==verification['link_evidence_sha256']
    manifests={'original':json.loads(original_path.read_text()),'cleaned':json.loads(clean_path.read_text())}
    for split in ['validation','test']:
        assert manifests['original']['samples'][split]==manifests['cleaned']['samples'][split]
    prior=json.loads((BASE/'runs/b3-tuning-20261129/job/experiment-plan.json').read_text())
    sources={n:(HERE/n).read_text(encoding='utf-8') for n in prior['source_sha256']}
    assert {n:hashlib.sha256(s.encode()).hexdigest() for n,s in sources.items()}==prior['source_sha256']
    runtime=(HERE/'run_quality_study.py').read_text(encoding='utf-8')
    sources['run_quality_study.py']=runtime
    original_job=(BASE/'runs/b3-tuning-20261129/job/tuning_job.py').read_text()
    preflight_node=next(n for n in ast.parse(original_job).body if isinstance(n,ast.FunctionDef) and n.name=='preflight')
    preflight=ast.get_source_segment(original_job,preflight_node)
    policy=next(r['policy'] for r in prior['trials'] if r['name']=='learning_rate')
    assert policy['finetune_lr']==1e-4
    trials=[{'name':'control','data':'original','epochs':24,'policy':policy},
            {'name':'cleaned','data':'cleaned','epochs':24,'policy':policy},
            {'name':'longer','data':'cleaned','epochs':36,'policy':policy}]
    plan={'id':'arwadsabahat/dermasoul-b3-quality-study-20261201',
        'dataset':'aealemran/skin-disease-dataset-22-class','architecture':'efficientnet_b3',
        'labels':manifests['original']['labels'],'seed':43,'batch_size':16,'workers':2,
        'original_counts':verification['original_counts'],'cleaned_counts':verification['cleaned_counts'],
        'training_removals':verification['training_removals'],'trials':trials,
        'changes':{'control_to_cleaned':['training_selection'],'cleaned_to_longer':['cosine_schedule_maximum_epochs']},
        'control_runtime':prior['control_runtime'],'fresh_control_required':True,
        'source_sha256':{n:hashlib.sha256(s.encode()).hexdigest() for n,s in sources.items()},
        'manifest_sha256':{'original':sha(original_path),'cleaned':sha(clean_path)},
        'validation_signature':verification['unchanged_validation_signature'],
        'test_signature':verification['unchanged_test_signature'],
        'checkpoint_selection':'validation macro F1, unchanged original trainer; first maximum retained',
        'winner_selection':'highest macro F1 among fresh control and candidates improving accuracy without reducing macro F1/Skin Cancer recall or losing over 10 points recall in any class',
        'test_policy':'One historical-test attempt only after final model SHA is locked; never tune or reselect from test outcomes',
        'timeout_seconds':18000,'private':True,'gpu':'NvidiaTeslaT4','application_activation':False,
        'clinical_labels_verified':False,'target_80_guaranteed':False,
        'evaluation_caveat':verification['evaluation_caveat']}
    from run_quality_study import restore_manifests
    original,cleaned=manifests['original'],manifests['cleaned']
    removed=sorted({r['path'] for r in original['samples']['train']}-{r['path'] for r in cleaned['samples']['train']})
    payload={'original':original,'cleaning':{'removed_training_paths':removed,
        'metadata_updates':{k:v for k,v in cleaned.items() if k!='samples' and original.get(k)!=v}}}
    assert restore_manifests(payload)==manifests
    raw=json.dumps(payload,separators=(',',':')).encode()
    plan['payload_sha256']=hashlib.sha256(raw).hexdigest()
    source='import base64,gc,hashlib,json,sys,zlib\nfrom pathlib import Path\n'
    source+='SOURCES='+repr(sources)+'\nPLAN='+repr(plan)+'\nPAYLOAD='+repr(base64.b85encode(zlib.compress(raw,9)).decode())+'\n'
    source+='''if not Path('/kaggle/input').is_dir():raise RuntimeError('Kaggle GPU only; never run locally')
ROOT=Path('/kaggle/working/dermasoul-b3-quality-study');ROOT.mkdir(exist_ok=False)
SCRIPTS=ROOT/'scripts';SCRIPTS.mkdir()
for name,content in SOURCES.items():
    assert hashlib.sha256(content.encode()).hexdigest()==PLAN['source_sha256'][name]
    (SCRIPTS/name).write_text(content,encoding='utf-8')
raw=zlib.decompress(base64.b85decode(PAYLOAD));assert hashlib.sha256(raw).hexdigest()==PLAN['payload_sha256']
payload=json.loads(raw)
sys.path.insert(0,str(SCRIPTS))
import train_candidate as baseline
import train_tuned as tuned
import run_quality_study
manifests=run_quality_study.restore_manifests(payload)
'''
    source+=preflight+'\nrun_quality_study.run(PLAN,manifests,ROOT,preflight)\n'
    ast.parse(source)
    assert len(source.encode())<1_000_000,'Keep the transport payload below the conservative source-size budget'
    for n,s in sources.items():ast.parse(s)
    destination.mkdir(parents=True,exist_ok=False)
    (destination/'quality_study.py').write_text(source,encoding='utf-8')
    (destination/'experiment-plan.json').write_text(json.dumps(plan,indent=2))
    (destination/'kernel-metadata.json').write_text(json.dumps({'id':plan['id'],
        'title':'DermaSoul B3 Quality Study 20261201','code_file':'quality_study.py',
        'language':'python','kernel_type':'script','is_private':True,'enable_gpu':True,
        'enable_tpu':False,'enable_internet':True,'dataset_sources':[plan['dataset']],
        'kernel_sources':[],'competition_sources':[]},indent=2))
    return plan


if __name__=='__main__':
    print(json.dumps(build(),indent=2))
