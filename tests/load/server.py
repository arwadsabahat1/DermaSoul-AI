"""Disposable HTTP server used only by run_load_test.py."""
import os
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tests"))
from fastapi import Header, HTTPException
from app.config import settings
from support.isolated_environment import IsolatedEnvironment
import uvicorn
environment = IsolatedEnvironment(postgres_url=os.environ.get("DERMASOUL_TEST_POSTGRES") or settings.DATABASE_URL,
    users=int(os.environ["DERMASOUL_LOAD_USERS"]), real_models=os.environ.get("DERMASOUL_LOAD_REAL") == "1", processing_seconds=.5)
try:
    if int(os.environ.get("DERMASOUL_LOAD_CASES", "0")):
        from support.case_fixture import seed_cases
        seed_cases(environment, int(os.environ["DERMASOUL_LOAD_USERS"]), int(os.environ["DERMASOUL_LOAD_CASES"]))
    profile = None
    if os.environ.get("DERMASOUL_LOAD_PROFILE") == "1":
        from support.load_profile import LoadProfile
        profile = LoadProfile(environment.engine)
        environment.app.add_middleware(profile.middleware())

    @environment.app.get("/test/profile")
    def timings(x_verification_key: str = Header("")):
        if x_verification_key != "isolated-browser-controls": raise HTTPException(403)
        return profile.snapshot() if profile else {}

    server = uvicorn.Server(uvicorn.Config(environment.app, host="127.0.0.1", port=int(os.environ["DERMASOUL_LOAD_PORT"]), log_level="error"))

    @environment.app.post("/test/shutdown")
    def shutdown(x_verification_key: str = Header("")):
        if x_verification_key != "isolated-browser-controls": raise HTTPException(403)
        server.should_exit = True
        return {"ok": True}

    environment.start_worker()
    server.run()
finally:
    environment.close()
