"""Validate and record the installed runtime dependency tree, including active extras."""
import argparse
from collections import deque
from importlib.metadata import PackageNotFoundError, distribution, distributions
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version


def advisory_version(name, value):
    parsed = Version(value)
    if parsed.local:
        # PyPI advisories identify the public release, not PyTorch's official CPU wheel suffix.
        # Keep the exact installed build in python-resolved.txt; never silently skip a package.
        if canonicalize_name(name) not in {"torch", "torchvision"} or parsed.local != "cpu":
            raise RuntimeError("Unsupported local build in dependency audit: " + name)
        return parsed.public
    return str(parsed)


def audit_installed():
    result = {}
    for installed in distributions():
        name = canonicalize_name(installed.metadata["Name"])
        value = advisory_version(name, installed.version)
        if name in result and result[name] != value:
            raise RuntimeError("Conflicting installed versions: " + name)
        result[name] = value
    return result


def resolve(requirements):
    pending = deque(Requirement(line.strip()) for line in requirements.read_text(encoding="utf-8-sig").splitlines()
                    if line.strip() and not line.lstrip().startswith(("#", "-c ")))
    environment = default_environment()
    visited = set()
    resolved = {}
    while pending:
        requirement = pending.popleft()
        name = canonicalize_name(requirement.name)
        try:
            installed = distribution(name)
        except PackageNotFoundError:
            raise RuntimeError("Missing runtime dependency: " + name) from None
        if installed.version not in requirement.specifier:
            raise RuntimeError(f"Dependency mismatch: {name}=={installed.version}, required {requirement.specifier}")
        resolved[name] = installed.version
        contexts = {"", *requirement.extras}
        key = (name, frozenset(contexts))
        if key in visited:
            continue
        visited.add(key)
        for raw in installed.requires or []:
            child = Requirement(raw)
            if not child.marker or any(child.marker.evaluate({**environment, "extra": extra}) for extra in contexts):
                pending.append(child)
    return resolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", type=Path, default=Path(__file__).resolve().parents[2] / "backend/requirements.txt")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit-installed", action="store_true",
                        help="Record every installed package for advisory checks, normalizing official CPU wheel suffixes.")
    args = parser.parse_args()
    resolved = resolve(args.requirements)
    if args.audit_installed:
        resolved = audit_installed()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(f"{name}=={version}\n" for name, version in sorted(resolved.items())), encoding="utf-8")
    print(f"Validated {len(resolved)} installed runtime dependencies.")


if __name__ == "__main__":
    main()
