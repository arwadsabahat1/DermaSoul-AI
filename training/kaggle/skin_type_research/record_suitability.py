"""Record explicit page-by-page visual decisions without changing labels."""
import json
from pathlib import Path

from prepare_clean_dataset import read, digest

RUN = Path(__file__).resolve().parent / "runs/clean-v1-20261129"
CRITERIA = {
    "diagram_or_composite": "Illustration, instructional graphic, promotional layout, or multi-panel collage rather than one usable photograph.",
    "text_or_watermark": "Visible caption, advertising, stock watermark, or screenshot UI that can give a non-skin shortcut.",
    "skin_obscured_or_application": "Visible cream, mask, water application, or object substantially obscures the skin being shown.",
    "insufficient_detail_or_artifact": "Insufficient skin detail, severe blur/noise, very small relevant region, or clearly synthetic rendering.",
    "uncertain_suitability": "Suitability is uncertain at the available resolution; quarantine rather than silently approve.",
    "possible_remaining_source_overlap": "Clear or unresolved matching source-photo composition across representatives; quarantine without inferring person identity."
}


def record(pages, excluded):
    path = RUN / "suitability-review.json"
    draft_sha = digest(RUN / "draft-manifest.json")
    index_sha = digest(RUN / "review-images/index.json")
    result = read(path) if path.exists() else {
        "draft_sha256": draft_sha, "index_sha256": index_sha,
        "review_method": "Every selected 360px thumbnail inspected on numbered contact sheets; classes hidden on sheets. Larger thumbnail consulted when needed. No face identity or clinical-label adjudication.",
        "exclusion_criteria": CRITERIA, "pages": [], "excluded": {},
        "complete": False, "clinical_labels_verified": False,
        "limitations": ["Visual screening at thumbnail resolution can miss subtle artifacts and source overlap.",
                        "Retention is a research suitability decision, not a clinical diagnosis or verified skin-type label."]}
    if result["draft_sha256"] != draft_sha or result["index_sha256"] != index_sha:
        raise ValueError("Review input changed")
    total = len(read(RUN / "draft-manifest.json")["review_candidates"])
    numbers = set()
    for start in pages:
        end = min(start + 29, total - 1)
        if start % 30 or start < 0 or start >= total or any(p["start"] == start for p in result["pages"]):
            raise ValueError("Invalid or already recorded page")
        numbers.update(range(start, end + 1))
        result["pages"].append({"start": start, "end": end, "reviewed": True,
                               "sheet_sha256": digest(RUN / f"review-sheets/{start:04d}-{end:04d}.jpg")})
    if not set(excluded) <= numbers or not all(reason in CRITERIA for reason in excluded.values()):
        raise ValueError("Exclusions must belong to these reviewed sheets and predefined criteria")
    result["excluded"].update({str(n): reason for n, reason in excluded.items()})
    result["pages"].sort(key=lambda p: p["start"])
    result["complete"] = sum(p["end"] - p["start"] + 1 for p in result["pages"]) == total
    path.write_text(json.dumps(result, indent=2))
    print(json.dumps({"pages_recorded": len(result["pages"]), "images_reviewed": sum(p["end"]-p["start"]+1 for p in result["pages"]),
                      "excluded": len(result["excluded"]), "complete": result["complete"]}))
