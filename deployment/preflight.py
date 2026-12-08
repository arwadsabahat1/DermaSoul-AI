"""Read-only production checks. Never connects to a database or loads a model.

Run with explicit deployment environment files, not backend/.env. Output contains
check names and safe explanations only, never credentials or environment values.
"""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, parse_qs


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _configuration_checks(values):
    checks = []
    def check(name, passed, explanation):
        checks.append({"check": name, "status": "passed" if passed else "failed", "explanation": explanation})
    def positive(value):
        try:
            return int(value) > 0
        except (ValueError, TypeError):
            return False
    def origin(value):
        try:
            parts = urlsplit(value)
            # Accessing port also validates its syntax/range.
            parts.port
            return bool(parts.scheme == "https" and parts.hostname and "*" not in parts.hostname
                and not parts.username and not parts.password and not parts.query and not parts.fragment
                and parts.path in {"", "/"})
        except (ValueError, TypeError):
            return False
    check("production_environment", values.get("ENVIRONMENT", "").lower() == "production", "Use the production configuration.")
    secret = values.get("JWT_SECRET_KEY", "") or ""
    check("nonexample_session_secret", len(secret.encode()) >= 32 and not secret.upper().startswith("REPLACE_")
        and secret != "use-a-long-random-string-in-production", "Supply a securely generated secret outside the repository.")
    frontend = values.get("FRONTEND_BASE_URL", "") or ""
    public = values.get("PUBLIC_BASE_URL", "") or ""
    cors = [part.strip() for part in (values.get("BACKEND_CORS_ORIGINS", "") or "").split(",")]
    check("public_https_origins", origin(frontend) and origin(public)
        and all("YOUR_DOMAIN" not in value.upper() for value in (frontend, public)), "Replace example domains with the final HTTPS origins.")
    check("same_origin_cookie_deployment", bool(frontend) and frontend.rstrip("/") == public.rstrip("/"),
        "This deployment serves the frontend and /api on one origin for SameSite=Lax sessions.")
    check("explicit_cors", bool(cors) and all(origin(item) for item in cors) and frontend in cors,
        "Allow explicit HTTPS origins including the frontend.")
    url = values.get("DATABASE_URL", "") or ""
    try:
        db = urlsplit(url)
        db.port
        local_db = db.hostname in {"localhost", "127.0.0.1", "::1"}
        parameters = parse_qs(db.query, keep_blank_values=True)
        tls = parameters.get("sslmode") == ["verify-full"]
        overrides = set(parameters) & {"host", "hostaddr", "port", "dbname", "user", "password", "service"}
        check("postgresql_runtime_identity", db.scheme in {"postgresql", "postgresql+psycopg2"}
            and bool(db.hostname and db.username and db.path.strip("/"))
            and db.username not in {"postgres", "root"} and "REPLACE" not in url.upper() and not overrides,
            "Use a dedicated runtime role; verify its actual privileges on the host separately.")
        check("remote_database_verified_tls", (local_db or tls) and not overrides,
            "Use loopback for a colocated database or verified TLS for a remote connection.")
    except ValueError:
        check("database_url", False, "Supply a valid PostgreSQL connection string.")
    check("database_deadlines", all(positive(values.get(field))
        for field in ("DB_STATEMENT_TIMEOUT_MS", "DB_LOCK_TIMEOUT_MS")), "Both processes need bounded statement and lock waits.")
    limits = {"DB_STATEMENT_TIMEOUT_MS": (1, 300000), "DB_LOCK_TIMEOUT_MS": (1, 60000),
        "DB_POOL_SIZE": (1, 20), "DB_MAX_OVERFLOW": (0, 20), "DB_POOL_TIMEOUT_SECONDS": (1, 60)}
    defaults = {"DB_POOL_SIZE": "5", "DB_MAX_OVERFLOW": "10", "DB_POOL_TIMEOUT_SECONDS": "30"}
    try:
        bounded = all(low <= int(values.get(field, defaults.get(field))) <= high
                      for field, (low, high) in limits.items())
        ordered = int(values.get("DB_LOCK_TIMEOUT_MS")) < int(values.get("DB_STATEMENT_TIMEOUT_MS"))
    except (ValueError, TypeError):
        bounded = ordered = False
    check("bounded_database_settings", bounded and ordered,
        "Use supported pool limits and a lock deadline shorter than the statement deadline.")
    check("initial_analysis_concurrency", str(values.get("ANALYSIS_MAX_CONCURRENT")) == "1",
        "Begin with one concurrent analysis; raise only after measuring the selected host.")
    enabled = str(values.get("SMTP_ENABLED", "")).lower() in {"true", "1", "yes"}
    smtp_keys = ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM_EMAIL")
    check("transactional_email_configured", enabled and all(values.get(key) for key in smtp_keys)
        and str(values.get("SMTP_USE_TLS", "")).lower() in {"true", "1", "yes"},
        "Enable TLS email delivery and verify actual delivery before opening registration.")
    client = values.get("GOOGLE_CLIENT_ID", "") or ""
    check("google_client_configured", client.endswith(".apps.googleusercontent.com") and "REPLACE" not in client.upper(),
        "Provide the public client ID and authorize the final origin in Google Cloud.")
    return checks


def check_configuration(values, api_values, worker_values):
    # Validate the effective values of each service, including overrides of shared secrets/origins.
    checks = _configuration_checks(values)
    for role, overrides in (("api", api_values), ("worker", worker_values)):
        effective = values | overrides
        checks.extend({**row, "check": role + "_" + row["check"]}
                      for row in _configuration_checks(effective))
        checks.append({"check": role + "_service_role", "status": "passed" if effective.get("SERVICE_ROLE") == role else "failed",
            "explanation": "Each service must explicitly select its own environment role."})
        allowed = {"SERVICE_ROLE", "DB_IDLE_TRANSACTION_TIMEOUT_MS", "DB_STATEMENT_TIMEOUT_MS",
                   "DB_LOCK_TIMEOUT_MS", "DB_POOL_SIZE", "DB_MAX_OVERFLOW", "DB_POOL_TIMEOUT_SECONDS"}
        checks.append({"check": role + "_override_scope", "status": "passed" if set(overrides) <= allowed else "failed",
            "explanation": "Keep shared credentials, origins and application settings in the common production file."})
        try:
            deadline = int(effective.get("DB_IDLE_TRANSACTION_TIMEOUT_MS", 0))
            valid = 1 <= deadline <= 3600000 if role == "api" else deadline == 0
        except (ValueError, TypeError):
            valid = False
        checks.append({"check": "api_idle_transaction_deadline" if role == "api" else "worker_idle_transaction_policy",
            "status": "passed" if valid else "failed",
            "explanation": "Bound API idle transactions; keep the worker inference transaction policy separate."})
    return checks


def inspect_assets(values, web_root):
    checks = []
    identities = {}
    web = Path(web_root).resolve()
    for name in ("UPLOAD_DIR", "HF_CACHE_DIR", "DIAGNOSIS_MODEL_PATH", "SKIN_TYPE_MODEL_PATH",
                 "NLP_ENTITY_MODEL", "RAG_EMBEDDING_MODEL", "RAG_RERANKER_MODEL", "SKIN_INPUT_MODEL_PATH"):
        raw = values.get(name, "") or ""
        path = Path(raw).expanduser()
        # An explicit absolute path avoids accidentally checking the operator's cwd.
        private = bool(raw) and path.is_absolute() and not path.resolve().is_relative_to(web)
        checkpoint = name in {"DIAGNOSIS_MODEL_PATH", "SKIN_TYPE_MODEL_PATH"}
        present = private and (path.is_file() if checkpoint else path.is_dir())
        if present and checkpoint:
            present = path.stat().st_size > 0
            if present:
                identities[name] = {"sha256": digest_file(path), "size_bytes": path.stat().st_size}
        if present and name in {"NLP_ENTITY_MODEL", "RAG_EMBEDDING_MODEL", "RAG_RERANKER_MODEL"}:
            present = (path / "config.json").is_file() and any(
                item.is_file() and item.suffix in {".safetensors", ".bin"} for item in path.iterdir())
        if present and name == "SKIN_INPUT_MODEL_PATH":
            present = all((path/file).is_file() and (path/file).stat().st_size > 0
                          for file in ("config.json", "preprocessor_config.json", "tokenizer.json", "model.safetensors"))
        checks.append({"check": name.lower() + "_private_and_present", "status": "passed" if present else "failed",
            "explanation": "Required assets and writable storage must exist outside the public web root; ownership still needs host verification."})
    return checks, identities


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--api-env", type=Path, required=True)
    parser.add_argument("--worker-env", type=Path, required=True)
    parser.add_argument("--web-root", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    from dotenv import dotenv_values
    try:
        files = (args.env_file, args.api_env, args.worker_env)
        if not all(path.is_file() for path in files):
            raise ValueError("missing configuration")
        values, api, worker = [dict(dotenv_values(path, interpolate=False)) for path in files]
        checks = check_configuration(values, api, worker)
        identities = {}
        if args.web_root:
            assets, identities = inspect_assets(values, args.web_root)
            checks.extend(assets)
        result = {"scope": "read-only configuration and optional asset checks; no network or inference",
            "checks": checks, "model_artifacts": identities, "asset_checks_requested": bool(args.web_root),
            "public_release_verified": False,
            "host_checks_pending": ["database grants and migrations", "HTTPS and firewall", "Google and email delivery",
                "complete browser journeys", "real-model memory and capacity", "crash and reboot recovery",
                "scheduled off-host backups and restoration", "rollback", "monitoring and release enforcement"]}
        # Refuse to replace an input configuration file, even through a symlink.
        if args.output:
            if args.output.resolve() in {path.resolve() for path in files}:
                raise ValueError("output is a configuration file")
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, indent=2)
        print(json.dumps(result, indent=2))
        return int(any(check["status"] == "failed" for check in checks))
    except Exception:
        # Do not include exception messages: provider/config errors can embed secrets.
        print(json.dumps({"status": "failed", "reason": "Configuration could not be safely checked. Verify explicit input/output paths and permissions."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
