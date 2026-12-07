"""Build a private CPU audit of the selected Kaggle-hosted B1 candidate."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import zlib

HERE = Path(__file__).resolve().parent
REF = "killa92/facial-skin-analysis-and-type-classification"
RUN_ID = "arwadsabahat/dermasoul-b1-kaggle-audit-20261201"
SCREEN = HERE / "runs/kaggle-search-20261201/metadata-screen-v1" / REF.replace("/", "__")


def build(destination, *, face_skin_type=False):
    dataset_ref = "muttaqin1113/faceskintype" if face_skin_type else REF
    run_id = "arwadsabahat/dermasoul-b1-faceskintype-audit-20261201" if face_skin_type else RUN_ID
    screen_dir = SCREEN.parent / dataset_ref.replace("/", "__")
    expected_images, expected_files = (2813, 2813) if face_skin_type else (4093, 4095)
    options = ({"class_aliases": {"kering": "dry", "normal": "normal", "berminyak": "oily", "berjerawat": "acne"},
                "allow_unsplit_class_folders": True} if face_skin_type else {})
    listing = json.loads((screen_dir / "file-list.json").read_text(encoding="utf-8"))
    screen = json.loads((screen_dir / "screen-summary.json").read_text(encoding="utf-8"))
    if (not listing["complete"] or screen["ref"] != dataset_ref or not screen["listing_complete"]
            or screen["listed_image_files"] != expected_images or len(listing["files"]) != expected_files):
        raise ValueError("The selected Kaggle listing must be verified and complete")
    reference_path = HERE / "runs/audit-20261129/extracted/audit/manifest.json"
    reference = reference_path.read_bytes()
    if hashlib.sha256(reference).hexdigest() != "b381a159f531b47d08215f7fce2205ec57f050d9c3c6bdfecc0b61130025b500":
        raise ValueError("Original B1 dataset reference changed")
    payload = {"files": listing["files"], "reference": json.loads(reference), "screen": screen}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    sources = {"audit_roboflow_candidate.py": (HERE / "audit_roboflow_candidate.py").read_text(encoding="utf-8"),
               "audit_image_similarity.py": (HERE.parent / "disease_candidate/audit_image_similarity.py").read_text(encoding="utf-8"),
               "train_candidate.py": (HERE.parent / "disease_candidate/train_candidate.py").read_text(encoding="utf-8")}
    for content in sources.values():
        ast.parse(content)
    plan = {"id": run_id, "source_dataset": dataset_ref, "source_restriction": "Kaggle only",
            "expected_images": expected_images, "reference_images": 3152,
            "root_folder": "face skin type" if face_skin_type else "skin_type_classification_dataset",
            "inventory_options": options, "source_listed_licenses": screen["licenses"],
            "non_skin_type_class_policy": "Acne is retained for the audit but excluded from a future dry/normal/oily experiment; no clinical relabelling.",
            "payload_sha256": hashlib.sha256(raw).hexdigest(),
            "source_hashes": {name: hashlib.sha256(content.encode()).hexdigest() for name, content in sources.items()},
            "private": True, "cpu_only": True, "internet_enabled": False, "timeout_seconds": 3600,
            "training_performed": False, "application_activation": False,
            "clinical_labels_verified": False, "patient_independence_verified": False,
            "license_note": "Kaggle lists Apache-2.0. Upstream reuse and image consent remain unverified; retain source attribution, do not assume all rights are cleared."}
    source = '''# Private CPU-only quality audit; no application, inference, training or active weights.
import base64,hashlib,json,sys,traceback,zipfile,zlib
from pathlib import Path
'''
    source += "SOURCES=" + repr(sources) + "\nPLAN=" + repr(plan) + "\n"
    source += "PAYLOAD=" + repr(base64.b85encode(zlib.compress(raw, 9)).decode()) + "\n"
    source += '''if not Path('/kaggle/input').is_dir():raise RuntimeError('Run this audit on Kaggle only')
root=Path('/kaggle/working/b1-kaggle-candidate-audit');root.mkdir(exist_ok=False)
scripts=root/'scripts';scripts.mkdir()
for name,content in SOURCES.items():
    if hashlib.sha256(content.encode()).hexdigest()!=PLAN['source_hashes'][name]:raise RuntimeError('Audit source changed')
    (scripts/name).write_text(content,encoding='utf-8')
raw=zlib.decompress(base64.b85decode(PAYLOAD))
if hashlib.sha256(raw).hexdigest()!=PLAN['payload_sha256']:raise RuntimeError('Frozen evidence changed')
data=json.loads(raw)
(root/'experiment-plan.json').write_text(json.dumps(PLAN,indent=2),encoding='utf-8')
(root/'source-screen.json').write_text(json.dumps(data['screen'],indent=2),encoding='utf-8')
reference=root/'original-b1-reference.json';reference.write_text(json.dumps(data['reference']),encoding='utf-8')
sys.path.insert(0,str(scripts));import audit_roboflow_candidate as auditor
try:
    roots={path.parent.resolve() for path in Path('/kaggle/input').rglob(PLAN['root_folder']) if path.is_dir()}
    if len(roots)!=1:raise RuntimeError('Attach only the selected Kaggle candidate')
    dataset=roots.pop()
    expected={row['path']:row['bytes'] for row in data['files']}
    actual={path.relative_to(dataset).as_posix():path.stat().st_size for path in dataset.rglob('*') if path.is_file()}
    if actual!=expected:raise RuntimeError('Mounted dataset differs from the complete reviewed listing')
    image_rows=[row for row in data['files'] if Path(row['path']).suffix.lower() in auditor.IMAGE_EXTENSIONS]
    archive_path=Path('/kaggle/working/candidate-images.zip')
    with zipfile.ZipFile(archive_path,'x',compression=zipfile.ZIP_STORED) as archive:
        for row in sorted(image_rows,key=lambda row:row['path']):
            path=(dataset/row['path']).resolve()
            if not path.is_relative_to(dataset):raise RuntimeError('Dataset source escaped mount')
            archive.write(path,row['path'])
    reference_hash=auditor.digest(reference)
    result=auditor.audit(archive_path,reference,root/'audit',expected_count=PLAN['expected_images'],expected_reference_sha256=reference_hash,inventory_options=PLAN['inventory_options'])
    if 'torch' in sys.modules:raise RuntimeError('This quality audit must not load Torch')
    (root/'completion.json').write_text(json.dumps({'complete':True,'source_dataset':PLAN['source_dataset'],'images_audited':result['images_attempted'],'reference_images':result['prior_images_compared'],'training_performed':False,'application_changed':False,'torch_loaded':False},indent=2))
    print(json.dumps(result),flush=True)
except BaseException as error:
    (root/'failure.json').write_text(json.dumps({'complete':False,'error_type':type(error).__name__,'traceback':traceback.format_exc(),'training_performed':False,'application_changed':False},indent=2))
    raise
finally:
    with zipfile.ZipFile('/kaggle/working/b1-kaggle-candidate-audit.zip','w',compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(root.rglob('*')):
            if path.is_file():archive.write(path,path.relative_to(root))
    print('Research evidence preserved; original dataset and application unchanged.',flush=True)
'''
    ast.parse(source)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "candidate_audit.py").write_text(source, encoding="utf-8")
    (destination / "experiment-plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    metadata = {"id": run_id, "title": "DermaSoul B1 FaceSkinType Audit 20261201" if face_skin_type else "DermaSoul B1 Kaggle Audit 20261201", "code_file": "candidate_audit.py",
                "language": "python", "kernel_type": "script", "is_private": True,
                "enable_gpu": False, "enable_tpu": False, "enable_internet": False,
                "dataset_sources": [dataset_ref], "kernel_sources": [], "competition_sources": []}
    (destination / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return source, plan


if __name__ == "__main__":
    _, plan = build(HERE / "runs/kaggle-candidate-audit-20261201/job")
    print(json.dumps(plan, indent=2))
