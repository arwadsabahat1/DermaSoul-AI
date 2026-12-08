"""Build the offline feature explorer using source files, without importing the app."""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from catalog import MODULES

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FORBIDDEN_PARTS = {".git", ".tools", ".aws", "node_modules", "venv", ".venv"}


def resolve_reference(spec: dict, root: Path = ROOT) -> dict:
    relative = Path(spec["path"])
    if relative.is_absolute() or ".." in relative.parts or FORBIDDEN_PARTS.intersection(relative.parts):
        raise ValueError(f"Disallowed source path: {relative}")
    if relative.name.startswith(".env") or relative.suffix.lower() not in {".py", ".tsx", ".ts", ".mjs", ".css", ".json", ".yml", ".ps1", ".service", ".example"}:
        raise ValueError(f"Disallowed source file: {relative}")
    target = (root / relative).resolve(strict=True)
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise ValueError(f"Source escaped the workspace: {relative}")
    content = target.read_text(encoding="utf-8-sig")
    lines = content.splitlines()
    anchor = spec["anchor"]
    line = 1
    if anchor:
        if spec.get("literal"):
            hits = [i for i, text in enumerate(lines, 1) if anchor in text]
        else:
            declaration = re.compile(r"\b(?:def|class|function|const|let|var)\s+" + re.escape(anchor) + r"\b")
            hits = [i for i, text in enumerate(lines, 1) if declaration.search(text)]
        if len(hits) != 1:
            raise ValueError(f"Expected one anchor {anchor!r} in {relative}; found {len(hits)}")
        line = hits[0]
    suffix = target.suffix
    if str(relative).startswith("frontend"):
        layer = "Frontend"
    elif str(relative).startswith("tests") or str(relative).startswith(".github"):
        layer = "Tests & checks"
    elif str(relative).startswith("training"):
        layer = "Training"
    elif str(relative).startswith("deployment") or suffix == ".ps1":
        layer = "Operations"
    elif "/models/" in relative.as_posix():
        layer = "Database model"
    elif "/routers/" in relative.as_posix():
        layer = "API route"
    else:
        layer = "Backend"
    start = max(1, line - 1)
    end = min(len(lines), line + 9)
    return {
        "path": relative.as_posix(), "absolute": str(target), "line": line,
        "symbol": anchor, "why": spec["why"], "layer": layer,
        "snippet": [{"number": i, "text": lines[i - 1]} for i in range(start, end + 1)],
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def build_catalog() -> dict:
    modules = []
    errors = []
    for entry in MODULES:
        result = {key: value for key, value in entry.items() if key != "features"}
        result["id"] = slug(entry["title"])
        result["features"] = []
        for feature in entry["features"]:
            item = {key: value for key, value in feature.items() if key != "refs"}
            item["id"] = result["id"] + "--" + slug(item["title"])
            item["refs"] = []
            for reference in feature["refs"]:
                try:
                    item["refs"].append(resolve_reference(reference))
                except (ValueError, OSError) as error:
                    errors.append(str(error))
            result["features"].append(item)
        modules.append(result)
    if errors:
        raise ValueError("Source map validation failed:\n" + "\n".join(sorted(set(errors))))
    features = [feature for module in modules for feature in module["features"]]
    identifiers = [item["id"] for item in features]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate feature identifiers")
    return {
        "project": "DermaSoul", "root": str(ROOT),
        "builtAt": datetime.now(timezone.utc).isoformat(),
        "modules": modules,
        "counts": {"modules": len(modules), "features": len(features),
                   "locations": sum(len(feature["refs"]) for feature in features),
                   "files": len({reference["path"] for feature in features for reference in feature["refs"]})},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate all catalog paths and anchors without writing.")
    args = parser.parse_args()
    catalog = build_catalog()
    if args.check:
        print(json.dumps({"validated": True, **catalog["counts"]}))
        return
    template = (HERE / "template.html").read_text(encoding="utf-8")
    css = (HERE / "styles.css").read_text(encoding="utf-8")
    script = (HERE / "app.js").read_text(encoding="utf-8")
    # Escaping '<' keeps source excerpts containing script tags inert in the JSON block.
    payload = json.dumps(catalog, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    digest = lambda text: base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")
    csp = ("default-src 'none'; script-src 'sha256-" + digest(script) + "' 'sha256-" + digest(payload)
           + "'; style-src 'sha256-" + digest(css) + "'; img-src 'none'; connect-src 'none'; "
           "base-uri 'none'; form-action 'none'; object-src 'none'")
    document = template.replace("__CSP__", csp).replace("__STYLE__", css).replace("__DATA__", payload).replace("__SCRIPT__", script)
    output = HERE / "index.html"
    temporary = HERE / "index.html.tmp"
    temporary.write_text(document, encoding="utf-8", newline="\n")
    temporary.replace(output)
    print(json.dumps({"built": str(output), **catalog["counts"]}))


if __name__ == "__main__":
    main()
