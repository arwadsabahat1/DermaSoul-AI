"""Validate recovery orchestration without GPU imports or Kaggle execution."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

import build_recovery_notebook as recovery


class RecoveryNotebookTests(unittest.TestCase):
    def code(self, fragment):
        return next("".join(c["source"]) for c in recovery.build()["cells"]
                    if c["cell_type"] == "code" and fragment in "".join(c["source"]))

    def test_all_code_cells_parse_and_embedded_sources_are_unchanged(self):
        notebook = recovery.build()
        self.assertEqual(notebook["nbformat"], 4)
        self.assertEqual(len({c["id"] for c in notebook["cells"]}), len(notebook["cells"]))
        for cell in notebook["cells"]:
            if cell["cell_type"] == "code":
                ast.parse("".join(cell["source"]))
                self.assertIsNone(cell["execution_count"])
                self.assertEqual(cell["outputs"], [])
        assignments = ast.parse(self.code("SOURCES =")).body
        sources = ast.literal_eval(assignments[0].value)
        hashes = ast.literal_eval(assignments[1].value)
        for name, source in sources.items():
            self.assertEqual(source, (recovery.ROOT / name).read_text(encoding="utf-8"))
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), hashes[name])

    def test_archive_refresh_preserves_model_and_new_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            run = base / "run"
            run.mkdir()
            archive = base / "run.zip"
            namespace = {"RUN_ROOT": run, "ARCHIVE": archive, "zipfile": zipfile, "json": json}
            exec(compile(self.code("def package_outputs"), "package-cell", "exec"), namespace)
            (run / "candidate.pth").write_bytes(b"synthetic-model")
            namespace["package_outputs"]("training")
            (run / "diagnosis.json").write_text('{"synthetic": true}')
            namespace["package_outputs"]("diagnostics")
            with zipfile.ZipFile(archive) as source:
                self.assertEqual(source.read("candidate.pth"), b"synthetic-model")
                self.assertEqual(set(source.namelist()), {"candidate.pth", "diagnosis.json"})
            self.assertFalse(archive.with_suffix(".zip.tmp").exists())

    def test_training_error_still_packages_existing_files_without_real_subprocess(self):
        class FailingProcess:
            @staticmethod
            def run(*args, **kwargs):
                raise subprocess.CalledProcessError(1, "synthetic")
        calls = []
        namespace = {"subprocess": FailingProcess, "sys": type("Runtime", (), {"executable": "unused"}),
                     "SCRIPTS": Path("unused"), "EXPERIMENT": Path("unused"),
                     "DATA_ROOT": "unused", "EPOCHS": 24, "BATCH_SIZE": 16, "WORKERS": 2, "SEED": 42,
                     "package_outputs": calls.append}
        with self.assertRaises(subprocess.CalledProcessError):
            exec(compile(self.code("'--mode', 'train'"), "training-cell", "exec"), namespace)
        self.assertEqual(calls, ["training_files_packaged"])

    def test_diagnostics_are_validation_only_and_training_recipe_is_preserved(self):
        self.assertIn("'--predict', '--scan-images'", self.code("'--predict', '--scan-images'"))
        code = "\n".join("".join(c["source"]) for c in recovery.build()["cells"] if c["cell_type"] == "code")
        self.assertNotIn("'--mode', 'evaluate-test'", code)
        self.assertIn("EPOCHS, BATCH_SIZE, WORKERS, SEED = 24, 16, 2, 42", code)


if __name__ == "__main__":
    unittest.main()
