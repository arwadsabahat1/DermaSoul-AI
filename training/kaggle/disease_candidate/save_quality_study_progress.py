"""Persist the running private study and exact safe collection instructions."""
from datetime import datetime, timezone
import json
from build_training_quality_export import BASE, RUN


def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--status',required=True,choices=['QUEUED','RUNNING','COMPLETE','ERROR'])
    args=parser.parse_args()
    verification=json.loads((RUN/'cleaning-verification.json').read_text())
    submission=json.loads((RUN/'training-submission/verified-submission.json').read_text())
    progress={'updated_at_utc':datetime.now(timezone.utc).isoformat(),'status':args.status,
        'job':submission['id'],'url':'https://www.kaggle.com/code/'+submission['id'],
        'submitted_source_verified':True,'private_t4_verified':True,
        'source_folder':'training/kaggle/runs/b3-quality-finetune-20261201/training-job-v2',
        'selected_training_images_reviewed':561,'training_defects_quarantined':19,
        'reviewed_strict_photo_variants_quarantined':11,'training_images_retained':11356,
        'validation_images_unchanged':2021,'historical_test_images_unchanged':1415,
        'clinical_labels_changed':0,'source_images_deleted':0,'application_models_changed':False,
        'local_model_runtime_loaded':False,
        'trials':['fresh original-data control up to24 epochs','cleaned-data up to24 epochs','same cleaned-data longer schedule up to36 epochs'],
        'trial_selection_uses_test_outcomes':False,'test_policy':'one attempt only after final checkpoint SHA lock',
        'tests':'15 research regression tests passed; compact payload revision added one more regression and all7 study tests passed.',
        'result_verification_complete':(RUN/'verified-results.json').exists(),
        'evaluation_caveat':verification['evaluation_caveat'],
        'next_action':'Check the job status. Once COMPLETE, download only dermasoul-b3-quality-study.zip into runs/b3-quality-finetune-20261201/results, then run disease_candidate/verify_quality_study.py --extract. Do not resubmit or activate weights.',
        'submission_note':'The initial larger submission was rejected before creating a job. A compact representation reproducing the exact same frozen manifests was accepted as version1; there are no duplicate B3 study runs.'}
    (RUN/'progress.json').write_text(json.dumps(progress,indent=2))
    resume_path=BASE/'resume-20261201.json'
    resume=json.loads(resume_path.read_text(encoding='utf-8-sig'))
    resume['updated_at_utc']=progress['updated_at_utc'];resume['b3']['quality_study']=progress
    resume['next_steps']=[progress['next_action'],
        'Check the existing B1 FaceSkinType training job without resubmitting it; retrieve and independently verify completed results.',
        'Keep both application models unchanged. Docker was discussed only; no Docker implementation or deployment changes authorized by that question.']
    resume_path.write_text(json.dumps(resume,indent=2))
    print(json.dumps(progress,indent=2))


if __name__=='__main__':main()
