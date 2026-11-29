import os
from threading import Lock

import torch
from PIL import Image
from torchvision.models import efficientnet_b3

from app.config import settings
from app.ml.class_labels import DISEASE_CLASS_LABELS
from app.ml.preprocessing import disease_transform
from app.services.model_registry import track_model_load
from app.services.model_artifact_service import load_verified_checkpoint


class DiseasePredictionResult:
    def __init__(self, label: str, confidence: float):
        self.label = label
        self.confidence = confidence


class DiseaseModel:
    def __init__(self):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = None
        self._load_lock = Lock()
        self.labels = DISEASE_CLASS_LABELS
        self.model_path = settings.DIAGNOSIS_MODEL_PATH
        self.artifact_identity = None

    def load_model(self):
        if self.model is not None:
            return self.model
        with self._load_lock:
            if self.model is None:
                self._load_model()
        return self.model

    @track_model_load("disease_model")
    def _load_model(self):
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(
                f"Disease model file not found at: {self.model_path}"
            )

        model = efficientnet_b3(weights=None, num_classes=len(self.labels))

        checkpoint, identity = load_verified_checkpoint(
            self.model_path,
            lambda stream: torch.load(stream, map_location=self.device, weights_only=True),
        )

        if isinstance(checkpoint, dict) and "model_state_dict" in checkpoint:
            state_dict = checkpoint["model_state_dict"]
        else:
            state_dict = checkpoint

        model.load_state_dict(state_dict, strict=True)
        model.to(self.device)
        model.eval()

        self.artifact_identity = {**identity, "architecture": "efficientnet-b3", "class_labels": list(self.labels)}
        self.model = model
        return self.model

    @torch.no_grad()
    def predict(self, image: Image.Image) -> DiseasePredictionResult:
        model = self.load_model()

        input_tensor = disease_transform(image).unsqueeze(0).to(self.device)

        logits = model(input_tensor)
        probabilities = torch.softmax(logits, dim=1)[0]

        predicted_index = int(torch.argmax(probabilities).item())
        confidence = float(probabilities[predicted_index].item())

        label = (
            self.labels[predicted_index]
            if predicted_index < len(self.labels)
            else f"class_{predicted_index}"
        )

        return DiseasePredictionResult(
            label=label,
            confidence=confidence
        )


disease_model = DiseaseModel()
