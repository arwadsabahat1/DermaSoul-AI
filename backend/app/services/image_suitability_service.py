"""Local semantic skin-photo gate, independent of the disease/skin-type classifiers.

TinyCLIP is a general image/text model, not a clinically validated skin detector.
The conservative similarity policy abstains on unsupported/ambiguous subjects.
Artifacts are pinned safetensors; inference never downloads files or sends photos.
Source: https://huggingface.co/wkcn/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M
"""
import hashlib
import math
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from PIL import Image

from app.config import settings
from app.services.model_registry import track_model_load

MODEL_REPOSITORY = 'wkcn/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M'
MODEL_REVISION = 'a2a8c6eaa2549ad66eb7c31b85022bf58273a26c'
ARTIFACT_HASHES = {
    'config.json': 'c586d856dbd5589b67525db9e791ee0917402405672c7773aead373efb7d7bca',
    'preprocessor_config.json': '910e70b3956ac9879ebc90b22fb3bc8a75b6a0677814500101a4c072bd7857bd',
    'tokenizer.json': 'b556ac8c99757ffb677208af34bc8c6721572114111a6e0aaf5fa69ff0b8d842',  # gitleaks:allow -- public artifact SHA256, not a credential
    'model.safetensors': '9339ee3d736344d0ddcaa6c03edc9f89688f08caaea5401220885233da726fcc',
}
SKIN_PROMPTS = (
    'a close-up photograph of human skin',
    'a medical photograph of a skin rash',
    'a close-up photograph of a skin lesion',
    'a photograph of a human face with acne',
    'a photograph of a hand with a skin condition',
    'a close-up photograph of dark brown human skin',
    'a close-up photograph of human skin with vitiligo',
    'a medical photograph of an inflamed skin patch',
)
OTHER_PROMPTS = (
    'a photograph of a laptop computer', 'a photograph of a computer screen',
    'a photograph of a keyboard', 'a photograph of a mobile phone',
    'a screenshot of a website', 'a photograph of an electronic device',
    'a photograph of a wooden table', 'a photograph of leather or fabric',
    'a photograph of furniture', 'a photograph of food',
    'a photograph of a plant', 'a photograph of a landscape',
    'a photograph of an animal', 'a photograph of a car',
    'a drawing or illustration', 'a photograph of a room',
    'a photograph of a wall', 'a photograph of paper or a document',
)
# Cosine similarities are not calibrated medical probabilities.
MIN_SKIN_SIMILARITY = 0.30
MIN_SKIN_MARGIN = 0.025
UNSUITABLE_MESSAGE = (
    "Can't detect a suitable skin image. Please upload a clear, close photo of the affected skin area, "
    "without objects, screens or large background areas."
)
_resource = None
_load_lock = Lock()


def accepts_skin_scores(skin_score: float, other_score: float) -> bool:
    return (math.isfinite(skin_score) and math.isfinite(other_score)
            and -1 <= skin_score <= 1 and -1 <= other_score <= 1
            and skin_score >= MIN_SKIN_SIMILARITY
            and skin_score-other_score >= MIN_SKIN_MARGIN)


def verify_artifacts(folder: Path) -> None:
    for name, expected in ARTIFACT_HASHES.items():
        digest = hashlib.sha256()
        with (folder/name).open('rb') as source:
            for block in iter(lambda: source.read(1024*1024), b''):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise RuntimeError('Image input model artifact failed integrity verification')


def load_skin_input_model():
    global _resource
    if _resource is None:
        with _load_lock:
            if _resource is None:
                _resource = _load_resource()
    return _resource


@track_model_load('skin_input_model')
def _load_resource():
    import torch
    from transformers import AutoTokenizer, CLIPImageProcessor, CLIPModel

    folder = Path(settings.SKIN_INPUT_MODEL_PATH)
    verify_artifacts(folder)
    model = CLIPModel.from_pretrained(str(folder), local_files_only=True, use_safetensors=True,
                                     trust_remote_code=False).eval()
    tokenizer = AutoTokenizer.from_pretrained(str(folder), local_files_only=True, trust_remote_code=False,
                                            use_fast=True)
    processor = CLIPImageProcessor.from_pretrained(str(folder), local_files_only=True)
    with torch.inference_mode():
        output = model.get_text_features(**tokenizer(list(SKIN_PROMPTS+OTHER_PROMPTS), padding=True, return_tensors='pt'))
        vectors = output if isinstance(output, torch.Tensor) else output.pooler_output
        vectors = torch.nn.functional.normalize(vectors, dim=-1)
    # Retain only the vision encoder/projection and cached prompt vectors. The
    # tokenizer and text model are not needed for subsequent image checks.
    return model.vision_model, model.visual_projection, processor, vectors


def skin_subject_scores(image: Image.Image) -> tuple[float, float]:
    import torch

    vision, projection, processor, text_vectors = load_skin_input_model()
    # Bound the processor's working image before normalization, including large uploads.
    scale = min(1.0, 768/max(image.size))
    working = image if scale == 1 else image.resize(
        (max(1, round(image.width*scale)), max(1, round(image.height*scale))), Image.Resampling.LANCZOS)
    with torch.inference_mode():
        output = vision(**processor(images=working, return_tensors='pt'))
        features = torch.nn.functional.normalize(projection(output.pooler_output), dim=-1)
        scores = features @ text_vectors.T
    return float(scores[0, :len(SKIN_PROMPTS)].max()), float(scores[0, len(SKIN_PROMPTS):].max())


def validate_skin_subject(image: Image.Image) -> dict:
    try:
        skin_score, other_score = skin_subject_scores(image)
    except Exception as error:
        # An unavailable gate must not silently allow classification. Internal
        # model/path exceptions never become public image-validation messages.
        raise HTTPException(503, 'Image checking is temporarily unavailable. Please try again later.') from error
    if not accepts_skin_scores(skin_score, other_score):
        raise HTTPException(400, UNSUITABLE_MESSAGE)
    return {'semantic_skin_similarity': round(skin_score, 4),
            'semantic_skin_margin': round(skin_score-other_score, 4)}
