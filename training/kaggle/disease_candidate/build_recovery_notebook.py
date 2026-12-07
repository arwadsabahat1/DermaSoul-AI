"""Build a separate Kaggle baseline-recovery notebook; never submit or run training."""
import hashlib
import json
from pathlib import Path

from build_notebook import cell


ROOT = Path(__file__).resolve().parent


def build():
    sources = {name: (ROOT / name).read_text(encoding="utf-8")
               for name in ["train_candidate.py", "diagnose_candidate.py"]}
    hashes = {name: hashlib.sha256(source.encode()).hexdigest() for name, source in sources.items()}
    cells = [
        cell("markdown", """# DermaSoul — recover the baseline and diagnose its errors

## Goal
The previous recorded run reached **73.12% validation accuracy**, but its output files
are currently unavailable. This notebook **repeats the original 24-epoch B3 baseline**,
then exports the missing diagnostics. It does not recover the old weights, claim an
85% result, change the app, or evaluate the historical test set.

## Setup
1. Import this notebook into a **new private Kaggle notebook**; preserve the old one.
2. Attach only **aealemran/skin-disease-dataset-22-class** as the dataset input.
3. Choose a **T4 GPU** (T4 x2 is fine; this uses one) and enable Internet for ImageNet weights.
4. Choose **Save Version → Save & Run All** once. This starts a new background run.
5. Open that saved version after it finishes and verify its output files are present.
   **Download the ZIP and keep a local copy before relying on Kaggle retention.**

The old training took about 60 minutes; this new run may differ and diagnostics add time.
No Kaggle token, app credentials or patient images belong in this notebook.

### Key assumptions
Same dataset bytes, class order, seed, preprocessing and training recipe are required
for a comparable baseline. Environment differences may change results. A changed manifest
is recorded explicitly and must be investigated before comparing scores. No automatic
deletion or relabelling is performed. Near-duplicate candidates need human review;
patient independence remains unverified.
"""),
        cell("code", """from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import zipfile

RUN_ROOT = Path('/kaggle/working') / ('dermasoul-recovery-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
RUN_ROOT.mkdir(parents=True, exist_ok=False)
SCRIPTS = RUN_ROOT / 'scripts'
SCRIPTS.mkdir()
EXPERIMENT = RUN_ROOT / 'experiment'
DIAGNOSTICS = RUN_ROOT / 'diagnostics'
DATA_ROOT = '/kaggle/input'
EPOCHS, BATCH_SIZE, WORKERS, SEED = 24, 16, 2, 42
ORIGINAL_MANIFEST_SHA256 = '8dfa3a3e6cc54bc4d0eda8eade6e1956d0e95983ed661233401cee588ddf4dbe'
ARCHIVE = RUN_ROOT.with_suffix('.zip')
print('New experiment folder:', RUN_ROOT)
print('This run repeats the baseline; it does not change the application.')
"""),
        cell("markdown", "### Reviewed scripts\nThe next collapsed cell embeds the original trainer unchanged and the separate validation diagnostic script."),
        cell("code", "SOURCES = " + repr(sources) + "\nSOURCE_HASHES = " + repr(hashes) + "\n"
             + "for name, source in SOURCES.items():\n"
             + "    if hashlib.sha256(source.encode()).hexdigest() != SOURCE_HASHES[name]:\n"
             + "        raise RuntimeError('Embedded source integrity check failed')\n"
             + "    (SCRIPTS / name).write_text(source, encoding='utf-8')\n"
             + "(RUN_ROOT / 'source-hashes.json').write_text(json.dumps(SOURCE_HASHES, indent=2))\n",
             collapsed=True),
        cell("code", """def package_outputs(stage):
    # Package even a partially completed run. The archive is outside RUN_ROOT.
    # A ZIP in this runtime is still temporary until Kaggle retains it or you download it.
    temporary = ARCHIVE.with_suffix('.zip.tmp')
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(RUN_ROOT.rglob('*')):
            if path.is_file() and not path.is_symlink():
                archive.write(path, path.relative_to(RUN_ROOT).as_posix())
    temporary.replace(ARCHIVE)
    print(json.dumps({'stage': stage, 'archive': str(ARCHIVE), 'bytes': ARCHIVE.stat().st_size}))
"""),
        cell("markdown", """## Steps
### 1. Audit the data and repeat the original baseline
This starts training **when you run the notebook on Kaggle**. No new hyperparameters
are introduced. The original trainer keeps test images out of training and checkpoint selection.
The archive is refreshed in `finally`, including when training raises an error.
"""),
        cell("code", """try:
    subprocess.run([sys.executable, '-u', str(SCRIPTS / 'train_candidate.py'),
                    '--mode', 'train', '--data-root', DATA_ROOT, '--output-dir', str(EXPERIMENT),
                    '--epochs', str(EPOCHS), '--batch-size', str(BATCH_SIZE),
                    '--workers', str(WORKERS), '--seed', str(SEED)], check=True)
finally:
    package_outputs('training_files_packaged')
"""),
        cell("markdown", """### 2. Print and preserve the missing results
The full class report and confusion matrix are printed into the notebook outputs,
as an additional copy alongside the files. Class counts are not class accuracies.
If the manifest differs from the original, stop and investigate before interpreting
the new score as a directly comparable improvement.
"""),
        cell("code", """metadata = json.loads((EXPERIMENT / 'candidate-metadata.json').read_text())
best = json.loads((EXPERIMENT / 'best-validation.json').read_text())
same_manifest = metadata['manifest_sha256'] == ORIGINAL_MANIFEST_SHA256
comparison = {'original_manifest_sha256': ORIGINAL_MANIFEST_SHA256,
              'new_manifest_sha256': metadata['manifest_sha256'],
              'same_manifest': same_manifest, 'test_evaluated': metadata['test_evaluated'],
              'activated_in_application': metadata['activated_in_application']}
(RUN_ROOT / 'baseline-comparison.json').write_text(json.dumps(comparison, indent=2))
package_outputs('class_reports_packaged')
print('BASELINE_COMPARISON:', json.dumps(comparison))
print('BEST_VALIDATION_JSON_BEGIN')
print(json.dumps(best, indent=2))
print('BEST_VALIDATION_JSON_END')
print('CANDIDATE_METADATA_JSON_BEGIN')
print(json.dumps(metadata, indent=2))
print('CANDIDATE_METADATA_JSON_END')
if not same_manifest:
    raise RuntimeError('Dataset manifest changed. Preserve the ZIP and investigate before comparing results.')
"""),
        cell("markdown", """### 3. Diagnose the selected checkpoint
This performs validation inference and evaluates a fixed **training subset** with
the same deterministic preprocessing. It produces an error gallery and class rankings.
The duplicate audit reads train/validation/test images for cross-split fingerprint
comparisons only; **it makes no test predictions**. It can miss near-duplicates, and
similarity is not proof that two images are duplicates. A capped scan reports itself incomplete.
"""),
        cell("code", """try:
    subprocess.run([sys.executable, '-u', str(SCRIPTS / 'diagnose_candidate.py'),
                    '--experiment', str(EXPERIMENT), '--output', str(DIAGNOSTICS),
                    '--predict', '--scan-images'], check=True)
finally:
    package_outputs('diagnostic_files_packaged')
diagnosis = json.loads((DIAGNOSTICS / 'diagnosis.json').read_text())
duplicates = json.loads((DIAGNOSTICS / 'duplicate-candidates.json').read_text())
print('DIAGNOSIS_JSON_BEGIN')
print(json.dumps(diagnosis, indent=2))
print('DIAGNOSIS_JSON_END')
print(json.dumps({'duplicate_audit_complete': duplicates['complete'],
                  'cross_split_candidate_pairs': len(duplicates['pairs']),
                  'images_processed': duplicates['images_processed']}))
"""),
        cell("markdown", """## Checks
The plots below are generated from this run's files; they are not new results until
the notebook executes. Low-support class estimates are uncertain. The training subset
is not stratified and is not a substitute for full training evaluation.
"""),
        cell("code", """import matplotlib.pyplot as plt

history = json.loads((EXPERIMENT / 'history.json').read_text())
fig, ax = plt.subplots(figsize=(9, 4))
ax.plot([r['epoch'] for r in history], [100*r['validation_accuracy'] for r in history],
        label='Validation accuracy', color='#136a70')
ax.plot([r['epoch'] for r in history], [100*r['validation_macro_f1'] for r in history],
        label='Validation macro F1', color='#8d4591', linestyle='--')
ax.set(xlabel='Epoch', ylabel='Score (%)', ylim=(0, 100), title='This baseline: recorded validation performance')
ax.legend(); ax.grid(alpha=0.2); fig.tight_layout()
fig.savefig(RUN_ROOT / 'learning-curve.png', dpi=140)
plt.show(); plt.close(fig)

classes = diagnosis['classes_by_lowest_recall']
fig, ax = plt.subplots(figsize=(9, 8))
ax.barh([r['label'] for r in classes], [100*r['recall'] for r in classes], color='#136a70')
ax.invert_yaxis()
ax.set(xlabel='Validation recall (%)', xlim=(0, 100), title='Recall by disease: lowest first')
fig.tight_layout(); fig.savefig(RUN_ROOT / 'class-recall.png', dpi=140)
plt.show(); plt.close(fig)
package_outputs('complete_with_figures')
"""),
        cell("markdown", """## Next steps
**Download the ZIP below and verify it opens on your computer.** Open the saved Kaggle
version and confirm the same ZIP is also available in its retained output files.
A successful training message or a ZIP path in logs alone does not prove durable storage.

Share `best-validation.json` and `diagnosis.json` first. Keep the entire ZIP, including
the model weights, manifest, scripts, plots and environment metadata. Do not copy the
candidate into DermaSoul. Use the error analysis to choose the next controlled experiment;
85% remains a target, not a promised result.

If the diagnostics cell fails, the training archive is still packaged. Preserve that ZIP
before troubleshooting; do not repeat an hour of training just to rerun diagnostics.
"""),
        cell("code", """from IPython.display import FileLink, display
display(FileLink(str(ARCHIVE)))
print('Download and verify:', ARCHIVE.name)
print('Application models unchanged; historical test predictions not generated.')
"""),
    ]
    for index, item in enumerate(cells):
        item["id"] = f"recovery-{index}"
    return {"nbformat": 4, "nbformat_minor": 5,
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                         "language_info": {"name": "python"}}, "cells": cells}


def main():
    destination = ROOT / "DermaSoul_Baseline_Recovery.ipynb"
    destination.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    main()
