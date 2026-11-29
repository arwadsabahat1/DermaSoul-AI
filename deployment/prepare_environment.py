"""Create private deployment drafts without copying local credentials or printing secrets.

Run on the selected Linux host: python deployment/prepare_environment.py --directory /etc/dermasoul
The new directory must be outside this checkout and must not already exist.
Fill in the domain, runtime database and provider settings, then run preflight.py.
"""
import argparse
import os
from pathlib import Path
import secrets
import sys


def prepare_environment(directory):
    root = Path(__file__).resolve().parents[1]
    directory = Path(directory).expanduser().resolve()
    if directory.is_relative_to(root):
        raise ValueError("Deployment credentials must be outside the checkout.")
    # POSIX modes are not Windows ACLs. Production preparation targets the Linux host.
    if os.name != "posix":
        raise ValueError("Generate production credentials on the Linux deployment host.")
    sources = Path(__file__).resolve().parent
    files = {name: (sources / (name + ".example")).read_text(encoding="utf-8")
             for name in ("production.env", "api.env", "worker.env")}
    secret = secrets.token_urlsafe(48)
    files["production.env"] = files["production.env"].replace(
        "REPLACE_WITH_A_RANDOM_SECRET_OF_AT_LEAST_32_BYTES", secret)
    # mkdir is exclusive: never replace an existing installation or rotate active sessions.
    directory.mkdir(mode=0o700)
    created = []
    try:
        for name, contents in files.items():
            path = directory / name
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created.append(path)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(contents)
    except Exception:
        for path in created:
            path.unlink()
        directory.rmdir()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare_environment(args.directory)
    except Exception:
        print("Preparation failed. Use a new private directory outside the checkout on the Linux host. "
              "Existing configuration was not replaced.", file=sys.stderr)
        return 1
    print("Private deployment drafts created with a new session secret. Complete the placeholder "
          "settings and run preflight before starting services. No local credentials were copied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
