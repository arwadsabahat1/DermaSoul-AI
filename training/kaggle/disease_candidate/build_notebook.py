"""Build the standalone uploadable notebook from the reviewed training source."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def cell(kind, source, **metadata):
    result = {"cell_type": kind, "metadata": metadata, "source": source.splitlines(keepends=True)}
    if kind == "code":
        result.update(execution_count=None, outputs=[])
    return result


def main():
    source = (ROOT / "train_candidate.py").read_text(encoding="utf-8")
    notebook = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                     "language_info": {"name": "python", "version": "3.12.0"}},
        "cells": [
            cell("markdown", """# DermaSoul: isolated disease-model candidate

This notebook trains a **new EfficientNet-B3 candidate** from ImageNet pretraining.
It does not connect to DermaSoul, access patient data, or replace either app model.

Before running:
1. Keep this notebook **private**.
2. Add the Kaggle dataset **aealemran/skin-disease-dataset-22-class** using **Add Input**.
3. Select **GPU T4 x2** and enable **Internet** to download the ImageNet initialization.
4. Use **Save Version > Save & Run All** once to run in the background and retain outputs.
   The default mode audits the dataset and then trains up to 24 epochs.
   Set `MODE = "audit"` below if you want to inspect the audit without training.

Exact duplicates and conflicting labels are quarantined in the experiment manifest;
source files are never edited. Identical-file grouping does not establish patient
independence or exclude near-duplicates. Validation macro F1 selects the checkpoint.
The historical test folder is **not evaluated** during this run.

This notebook deliberately uses one of the two T4 GPUs. GPU memory is separate;
the two cards do not automatically behave like one larger GPU.
"""),
            cell("code", """from datetime import datetime, timezone
from pathlib import Path
import platform
import sys
import torch
import torchvision

MODE = "train"  # "audit" scans only; "train" audits and trains a fresh candidate.
DATA_ROOT = "/kaggle/input"  # Auto-detects the unique train/test parent.
OUTPUT_DIR = "/kaggle/working/dermasoul-disease-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
EPOCHS = 24
BATCH_SIZE = 16
WORKERS = 2
SEED = 42

assert MODE in {"audit", "train"}
if MODE == "train" and not torch.cuda.is_available():
    raise RuntimeError("Choose Settings > Accelerator > GPU T4 x2, then rerun.")
print({"mode": MODE, "python": platform.python_version(), "torch": torch.__version__,
       "torchvision": torchvision.__version__, "output": OUTPUT_DIR,
       "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU audit only"})
"""),
            cell("markdown", "The following collapsed cell contains the complete isolated trainer. No extra Python packages or Kaggle credentials are needed inside the notebook."),
            cell("code", "# Embedded source; generated from train_candidate.py\n"
                 + "TRAINER_SOURCE = " + repr(source) + "\n"
                 + "TRAINER_PATH = Path('/kaggle/working/dermasoul_train_candidate.py')\n"
                 + "TRAINER_PATH.write_text(TRAINER_SOURCE, encoding='utf-8')\n",
                 collapsed=True),
            cell("code", """import subprocess

command = [sys.executable, "-u", str(TRAINER_PATH), "--mode", MODE,
           "--data-root", DATA_ROOT, "--output-dir", OUTPUT_DIR,
           "--epochs", str(EPOCHS), "--batch-size", str(BATCH_SIZE),
           "--workers", str(WORKERS), "--seed", str(SEED)]
subprocess.run(command, check=True)
print("Results:", OUTPUT_DIR)
for item in sorted(Path(OUTPUT_DIR).iterdir()):
    print(item.name, item.stat().st_size, "bytes")
"""),
            cell("markdown", """## Keep the results

The recommended **Save Version > Save & Run All** workflow creates a background
run and retains its outputs. Use it once, then monitor that version's execution.
If you chose interactive **Run All** instead, download the output files before
ending that session. A subsequent **Save & Run All** starts a fresh training run;
it does not attach to an existing interactive run.

Retain the **whole experiment folder**, including `candidate.pth`,
`candidate-metadata.json`, `manifest.json`, `audit.json`, `experiment.json`,
`history.json`, and `best-validation.json`. Do not copy candidate.pth into the app yet.
If only audit mode ran, there is no candidate model.

The next review compares validation results, checks the selected model on the same
finalized test manifest as the old model, and tests application compatibility.
Excluding disputed/duplicate images changes the benchmark, so old published scores
cannot be compared directly to a score on this filtered test set.

85% accuracy is a target, not a promised outcome. This notebook covers disease
classification only; skin-type evaluation requires a separately verified dataset.
"""),
        ],
    }
    for index, item in enumerate(notebook["cells"]):
        item["id"] = f"dermasoul-{index}"
    destination = ROOT / "DermaSoul_Disease_Candidate.ipynb"
    destination.write_text(json.dumps(notebook, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    main()
