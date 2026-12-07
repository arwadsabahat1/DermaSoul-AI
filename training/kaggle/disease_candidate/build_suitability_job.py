"""Build a separate CPU-only Kaggle quality inventory with immutable inputs."""
import ast,base64,hashlib,json
from pathlib import Path
import zlib

HERE=Path(__file__).resolve().parent;BASE=HERE.parent


def build(destination):
    raw=(BASE/'runs/data-audit-20261129-v2/approved-manifest.json').read_bytes()
    manifest=json.loads(raw)
    signature=hashlib.sha256(json.dumps(manifest['samples'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    verified=json.loads((BASE/'runs/b3-tuning-20261129/verified-results-with-checkpoint-20261201.json').read_text())
    if not verified['verified'] or signature!=verified['split_signature']:raise ValueError('Frozen input verification required')
    auditor=(HERE/'audit_suitability.py').read_text(encoding='utf-8');ast.parse(auditor)
    payload=base64.b85encode(zlib.compress(raw,9)).decode()
    plan={'id':'arwadsabahat/dermasoul-b3-suitability-20261201','dataset':'aealemran/skin-disease-dataset-22-class',
        'split_signature':signature,'manifest_sha256':hashlib.sha256(raw).hexdigest(),
        'images':sum(len(rows) for rows in manifest['samples'].values()),'cpu_only':True,
        'auditor_sha256':hashlib.sha256(auditor.encode()).hexdigest(),'automatic_exclusions':False,
        'application_changes':False,'timeout_seconds':7200,'visual_review_required':True}
    source='''# Private CPU-only source-image inventory. Never imports a model or application.
import base64,hashlib,json,sys,zlib
from pathlib import Path
'''
    source+='AUDITOR='+repr(auditor)+'\nPAYLOAD='+repr(payload)+'\nPLAN='+repr(plan)+'\n'
    source+='''scripts=Path('/kaggle/working/suitability-scripts');scripts.mkdir(exist_ok=False)
if hashlib.sha256(AUDITOR.encode()).hexdigest()!=PLAN['auditor_sha256']:raise RuntimeError('Auditor changed')
(scripts/'audit_suitability.py').write_text(AUDITOR,encoding='utf-8')
raw=zlib.decompress(base64.b85decode(PAYLOAD))
if hashlib.sha256(raw).hexdigest()!=PLAN['manifest_sha256']:raise RuntimeError('Frozen manifest changed')
manifest=scripts/'frozen-manifest.json';manifest.write_bytes(raw)
(scripts/'experiment-plan.json').write_text(json.dumps(PLAN,indent=2))
roots={path.parent.resolve() for path in Path('/kaggle/input').rglob('train') if path.is_dir() and (path.parent/'test').is_dir()}
if len(roots)!=1:raise RuntimeError('Attach only the audited disease dataset')
sys.path.insert(0,str(scripts));import audit_suitability
audit_suitability.audit(manifest,roots.pop(),Path('/kaggle/working/b3-suitability-review'),PLAN['split_signature'])
'''
    ast.parse(source);destination=Path(destination);destination.mkdir(parents=True,exist_ok=False)
    (destination/'quality_job.py').write_text(source,encoding='utf-8')
    (destination/'experiment-plan.json').write_text(json.dumps(plan,indent=2),encoding='utf-8')
    metadata={'id':plan['id'],'title':'DermaSoul B3 Suitability 20261201','code_file':'quality_job.py',
        'language':'python','kernel_type':'script','is_private':True,'enable_gpu':False,'enable_tpu':False,
        'enable_internet':False,'dataset_sources':[plan['dataset']],'kernel_sources':[],'competition_sources':[]}
    (destination/'kernel-metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    return source,plan


if __name__=='__main__':
    _,plan=build(BASE/'runs/b3-suitability-20261201/job');print(json.dumps(plan,indent=2))
