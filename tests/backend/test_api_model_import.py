"""The queued HTTP API must not import the heavyweight inference runtime."""
import sys
import os
import json
import subprocess
import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest import mock


class ApiModelImportTests(unittest.TestCase):
    def test_cold_http_import_does_not_load_inference_libraries(self):
        with tempfile.TemporaryDirectory(prefix="dermasoul-api-import-test-") as directory:
            environment={**os.environ,"DATABASE_URL":"sqlite:///"+str(Path(directory)/"unused.sqlite"),
                "JWT_SECRET_KEY":"isolated-api-import-check-not-production-0001","ENVIRONMENT":"test",
                "SMTP_ENABLED":"false","REVIEW_EMAIL_WORKER_ENABLED":"false","NLP_HF_HUB_OFFLINE":"true",
                "HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"}
            code="import sys,json;import app.main;print(json.dumps({name:name in sys.modules for name in ('torch','cv2')}))"
            process=subprocess.run([sys.executable,"-B","-c",code],cwd=Path(__file__).resolve().parents[2]/"backend",
                env=environment,capture_output=True,text=True,timeout=30)
            self.assertEqual(process.returncode,0,process.stderr[-1000:])
            self.assertEqual(json.loads(process.stdout.strip().splitlines()[-1]),{"torch":False,"cv2":False})

    def test_prediction_entry_point_delegates_without_changing_output(self):
        from app.routers.diagnosis_router import run_image_diagnosis
        image=object();expected={"disease":"Synthetic prediction"}
        predict=mock.Mock(return_value=expected)
        with mock.patch.dict(sys.modules,{"app.services.diagnosis_service":SimpleNamespace(run_image_diagnosis=predict)}):
            self.assertIs(run_image_diagnosis(image),expected)
        predict.assert_called_once_with(image)

    def test_image_validation_entry_points_preserve_arguments_and_results(self):
        from app.routers.diagnosis_router import validate_image_not_blurry,validate_visible_skin
        image=object();blur=mock.Mock(return_value=45.0);skin=mock.Mock(return_value={"valid":True})
        with mock.patch.dict(sys.modules,{"app.services.skin_detection_service":SimpleNamespace(validate_image_not_blurry=blur,validate_visible_skin=skin)}):
            self.assertEqual(validate_image_not_blurry(image,threshold=12),45.0)
            self.assertEqual(validate_visible_skin(image),{"valid":True})
        blur.assert_called_once_with(image,threshold=12);skin.assert_called_once_with(image)
