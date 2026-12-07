"""Prepare a private new-seed control/candidate repeat; never execute Torch locally."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

HERE = Path(__file__).resolve().parent
BASE = HERE.parent


def build(destination):
    verified = json.loads((BASE/'runs/b3-tuning-20261129/verified-results-with-checkpoint-20261201.json').read_text())
    selected = next(row for row in verified['trials'] if row['name'] == 'learning_rate')
    if not (verified['verified'] and selected['qualifies_for_independent_seed_repeat']
            and selected['checkpoint_binary_hash_verified']):
        raise ValueError('A verified qualifying candidate must exist before a repeat')
    original = json.loads((BASE/'runs/b3-tuning-20261129/job/experiment-plan.json').read_text())
    manifest = json.loads((BASE/'runs/data-audit-20261129-v2/approved-manifest.json').read_text())
    signature = hashlib.sha256(json.dumps(manifest['samples'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if signature != verified['split_signature'] or signature != original['split_signature']:
        raise ValueError('Frozen split changed')
    manifest['seed'] = 43  # Model/data-loader randomness only; partition membership is unchanged.
    sources = {name:(HERE/name).read_text(encoding='utf-8') for name in original['source_sha256']}
    if {name:hashlib.sha256(value.encode()).hexdigest() for name,value in sources.items()} != original['source_sha256']:
        raise ValueError('Do not mix a trainer change into the seed repeat')
    original_job = (BASE/'runs/b3-tuning-20261129/job/tuning_job.py').read_text(encoding='utf-8')
    preflight = next(node for node in ast.parse(original_job).body if isinstance(node,ast.FunctionDef) and node.name=='preflight')
    preflight_source = ast.get_source_segment(original_job,preflight)
    policies = [{'name':'control','policy':original['control_policy']},
                next(row for row in original['trials'] if row['name']=='learning_rate')]
    plan = {'id':'arwadsabahat/dermasoul-b3-seed-repeat-20261201','architecture':'efficientnet_b3',
            'dataset':original['dataset'],'labels':original['labels'],'seed':43,
            'epochs':24,'batch_size':16,'workers':2,'counts':original['counts'],
            'split_signature':signature,'control_runtime':original['control_runtime'],
            'source_sha256':original['source_sha256'],'trials':policies,
            'fresh_control_required':True,'partition_membership_changed':False,
            'prior_seed_42_control_accuracy':verified['control_accuracy'],
            'prior_seed_42_candidate_accuracy':selected['accuracy'],
            'checkpoint_selection':'validation macro F1; unchanged from the original comparison',
            'test_evaluation':False,'application_activation':False,'timeout_seconds':14400,
            'target_85_guaranteed':False}
    source = '''# Private Kaggle-only seed repeat. No application imports or deployment writes.
from pathlib import Path
import base64,gc,hashlib,json,signal,subprocess,sys,traceback,zipfile,zlib
ROOT=Path('/kaggle/working/dermasoul-b3-seed-repeat')
ROOT.mkdir(exist_ok=False)
SCRIPTS=ROOT/'scripts';SCRIPTS.mkdir()
'''
    source += 'SOURCES='+repr(sources)+'\nPLAN='+repr(plan)+'\n'
    source += 'MANIFEST_B85='+repr(base64.b85encode(zlib.compress(json.dumps(manifest).encode(),9)).decode())+'\n'
    source += '''for name,content in SOURCES.items():
    if hashlib.sha256(content.encode()).hexdigest()!=PLAN['source_sha256'][name]:raise RuntimeError('Trainer source mismatch')
    (SCRIPTS/name).write_text(content,encoding='utf-8')
sys.path.insert(0,str(SCRIPTS))
import train_candidate as baseline
import train_tuned as tuned
baseline.write_json(ROOT/'experiment-plan.json',PLAN)
def package(stage):
    baseline.write_json(ROOT/'progress.json',{'stage':stage,'app_changed':False,'test_evaluated':False})
    temporary=Path('/kaggle/working/dermasoul-b3-seed-repeat.zip.tmp')
    with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(ROOT.rglob('*')):
            if path.is_file() and not path.name.endswith('.tmp') and '__pycache__' not in path.parts:
                archive.write(path,path.relative_to(ROOT))
    temporary.replace('/kaggle/working/dermasoul-b3-seed-repeat.zip')
def terminated(signum,frame):raise SystemExit('Kaggle termination signal '+str(signum))
signal.signal(signal.SIGTERM,terminated)
'''
    source += preflight_source+'\n'
    source += '''stage='failed'
try:
    manifest=json.loads(zlib.decompress(base64.b85decode(MANIFEST_B85)))
    assert manifest['seed']==PLAN['seed'] and manifest['labels']==PLAN['labels']
    assert hashlib.sha256(json.dumps(manifest['samples'],sort_keys=True,separators=(',',':')).encode()).hexdigest()==PLAN['split_signature']
    manifest['dataset_root']=str(baseline.find_dataset('/kaggle/input'))
    dataset=Path(manifest['dataset_root']);verified_images=0
    for split,rows in manifest['samples'].items():
        for row in rows:
            path=(dataset/row['path']).resolve()
            if not path.is_relative_to(dataset) or baseline.digest(path)!=row['sha256']:raise RuntimeError('Frozen dataset image changed')
            verified_images+=1
    baseline.write_json(ROOT/'input-verification.json',{'images_hash_verified':verified_images,'split_signature':PLAN['split_signature'],'counts':PLAN['counts'],'test_predictions_performed':False})
    preflight();package('gpu_preflight_passed')
    results=[]
    for trial in PLAN['trials']:
        name=trial['name'];output=ROOT/name;output.mkdir()
        baseline.write_json(output/'manifest.json',manifest)
        print(json.dumps({'stage':'trial_started','trial':name,'seed':PLAN['seed']}),flush=True)
        tuned.train(manifest,output,policy=tuned.Policy(**trial['policy']),epochs=PLAN['epochs'],batch_size=PLAN['batch_size'],workers=PLAN['workers'],on_epoch=lambda epoch:package(name+'_epoch_'+str(epoch)) if epoch%6==0 else None)
        gc.collect()
        import torch
        torch.cuda.empty_cache()
        subprocess.run([sys.executable,'-B',str(SCRIPTS/'diagnose_candidate.py'),'--experiment',str(output),'--output',str(ROOT/(name+'-diagnostics')),'--predict'],check=True)
        report=json.loads((output/'best-validation.json').read_text())
        results.append({'name':name,'accuracy':report['accuracy'],'macro_f1':report['macro_f1'],'skin_cancer_recall':report['per_class'][baseline.LABELS.index('Skin Cancer')]['recall'],'best_epoch':report['epoch']})
        baseline.write_json(ROOT/'comparison.json',{'complete':len(results)==2,'seed':PLAN['seed'],'fresh_control':True,'same_split':True,'trials':results,'app_changed':False,'test_evaluated':False})
        package(name+'_completed')
    control,candidate=results
    comparison=json.loads((ROOT/'comparison.json').read_text())
    comparison.update(accuracy_gain_points=100*(candidate['accuracy']-control['accuracy']),improvement_repeated_at_new_seed=candidate['accuracy']>control['accuracy'] and candidate['macro_f1']>=control['macro_f1'] and candidate['skin_cancer_recall']>=control['skin_cancer_recall'],target_85_reached=candidate['accuracy']>=.85,automatic_activation=False)
    baseline.write_json(ROOT/'comparison.json',comparison)
    stage='complete'
except BaseException as error:
    baseline.write_json(ROOT/'failure.json',{'type':type(error).__name__,'message':str(error),'app_changed':False})
    traceback.print_exc();raise
finally:
    package(stage)
    print(json.dumps({'stage':stage,'app_changed':False,'test_evaluated':False}),flush=True)
'''
    ast.parse(source)
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=False)
    (destination/'repeat_job.py').write_text(source,encoding='utf-8')
    (destination/'experiment-plan.json').write_text(json.dumps(plan,indent=2),encoding='utf-8')
    metadata={'id':plan['id'],'title':'DermaSoul B3 Seed Repeat 20261201','code_file':'repeat_job.py',
              'language':'python','kernel_type':'script','is_private':True,'enable_gpu':True,
              'enable_tpu':False,'enable_internet':True,'dataset_sources':[plan['dataset']],
              'kernel_sources':[],'competition_sources':[]}
    (destination/'kernel-metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    return source,plan


if __name__=='__main__':
    _,plan=build(BASE/'runs/b3-seed-repeat-20261201/job')
    print(json.dumps(plan,indent=2))
