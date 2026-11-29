"""Bounded local load test against a new PostgreSQL schema, never the running app.

Examples (from backend):
  python ../tests/load/run_load_test.py --users 10 25 50
  python ../tests/load/run_load_test.py --users 10 25 --real-models --analyses-per-stage 1
Synthetic mode measures web/queue behaviour; real mode also runs the actual AI pipeline
on generated test images. Neither mode measures diagnostic accuracy or deployment capacity.
"""
import argparse
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx
import psutil
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tests"))
from support.analysis_fixture import photo_bytes
from support.isolated_environment import TEST_PASSWORD


def percentile(values, fraction):
    ordered = sorted(values)
    return round(ordered[max(0, min(len(ordered) - 1, math.ceil(len(ordered) * fraction) - 1))] * 1000, 1) if ordered else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, nargs="+", default=[10, 25, 50])
    parser.add_argument("--analyses-per-stage", type=int, default=5)
    parser.add_argument("--real-models", action="store_true")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--cases-per-user", type=int, default=0)
    parser.add_argument("--enforce-latency-targets", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "tests/load/results/latest.json")
    args = parser.parse_args()
    if (any(count < 1 or count > 100 for count in args.users) or sum(args.users) > 200
            or not 1 <= args.analyses_per_stage <= 20 or not 0 <= args.cases_per_user <= 20):
        parser.error("Use 1–100 concurrent users, at most 200 total, 1–20 analyses per stage and 0–20 cases per user.")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0)); port = reservation.getsockname()[1]
    run_id = uuid.uuid4().hex
    environment = os.environ.copy()
    environment.update(DERMASOUL_VERIFICATION_RUN_ID=run_id, DERMASOUL_LOAD_USERS=str(sum(args.users)),
        DERMASOUL_LOAD_PORT=str(port), DERMASOUL_LOAD_REAL=str(int(args.real_models)),
        DERMASOUL_LOAD_CASES=str(args.cases_per_user),
        DERMASOUL_LOAD_PROFILE=str(int(args.profile)), SMTP_ENABLED="false", REVIEW_EMAIL_WORKER_ENABLED="false")
    server = subprocess.Popen([sys.executable, "-B", str(Path(__file__).with_name("server.py"))], cwd=ROOT / "backend", env=environment)
    base = f"http://127.0.0.1:{port}"
    result = {"mode": "real_models_on_synthetic_images" if args.real_models else "synthetic_processor",
              "deployment_capacity_claim": False, "isolated": True, "smtp_enabled": False,
              "seeded_cases_per_user": args.cases_per_user,
              "test_only_adjustments": ["Loopback IP budgets raised for simulated clients; account limits, cookies, CSRF and queue limits remain enabled."],
              "stages": [], "peak_memory_mb": 0, "peak_cpu_percent": 0, "peak_processing_jobs": 0, "peak_web_db_connections": 0,
              "cpu_percent_basis": "100 percent represents one logical CPU", "logical_cpus": psutil.cpu_count(), "latency_warnings": []}
    sampling_stop = threading.Event(); sampler = None
    health = None
    metrics_lock = threading.Lock(); metrics = defaultdict(list); statuses = Counter(); failures = []
    def request(client, method, path, **kwargs):
        start = time.monotonic()
        response = client.request(method, path, **kwargs)
        with metrics_lock:
            metrics[path.split("?")[0]].append(time.monotonic() - start)
            statuses[response.status_code] += 1
        return response
    try:
        with httpx.Client(base_url=base, timeout=10, trust_env=False) as monitor:
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if server.poll() is not None: raise RuntimeError("Isolated load server did not start")
                try:
                    health = monitor.get("/test/health").json()
                    if health.get("run_id") != run_id or not health.get("isolated"): raise RuntimeError("Target isolation check failed")
                    if health.get("worker_available"): break
                except (httpx.HTTPError, ValueError): pass
                time.sleep(.5)
            else: raise RuntimeError("Isolated worker readiness timed out")
            result["database"] = health["database"]
            result["web_pool_limit"] = health["web_pool_limit"]
            if result["database"] != "postgresql": raise RuntimeError("Load tests require isolated PostgreSQL")
            processes = [psutil.Process(health["backend_pid"]), psutil.Process(health["worker_pid"])]
            for process in processes: process.cpu_percent()
            def sample():
                while not sampling_stop.wait(.5):
                    try:
                        memory = sum(process.memory_info().rss for process in processes) / 1024 ** 2
                        cpu = sum(process.cpu_percent() for process in processes)
                        result["peak_memory_mb"] = max(result["peak_memory_mb"], round(memory, 1))
                        result["peak_cpu_percent"] = max(result["peak_cpu_percent"], round(cpu, 1))
                        value = monitor.get("/test/health").json()
                        result["peak_processing_jobs"] = max(result["peak_processing_jobs"], value["processing_jobs"])
                        result["peak_web_db_connections"] = max(result["peak_web_db_connections"], value["pool_peak"])
                        if memory > 4096:
                            failures.append("Test exceeded the 4GB memory guard"); sampling_stop.set()
                    except Exception: pass
            sampler = threading.Thread(target=sample, daemon=True); sampler.start()
            content = photo_bytes(); offset = 0
            for concurrent in args.users:
                if sampling_stop.is_set(): break
                metrics.clear(); statuses.clear()
                jobs = []; phase_start = time.monotonic()
                def visitor(index):
                    with httpx.Client(base_url=base, timeout=60, trust_env=False) as client:
                        csrf = request(client, "GET", "/api/auth/csrf").json()["csrf_token"]
                        login = request(client, "POST", "/api/auth/login", json={"email": f"load{offset + index}@example.org", "password": TEST_PASSWORD}, headers={"X-CSRF-Token": csrf})
                        if login.status_code != 200: raise RuntimeError("Login returned " + str(login.status_code))
                        csrf = login.json()["csrf_token"]
                        for endpoint in ("/api/auth/me", "/api/consultations?limit=4&offset=0", "/api/doctor-reviews/patient-dashboard"):
                            response = request(client, "GET", endpoint)
                            if response.status_code != 200: raise RuntimeError("Browsing returned " + str(response.status_code))
                        if index < args.analyses_per_stage:
                            response = request(client, "POST", "/api/diagnosis/analyze", headers={"X-CSRF-Token": csrf, "Idempotency-Key": uuid.uuid4().hex},
                                files={"image": ("synthetic.png", content, "image/png")}, data={"symptoms": "Synthetic dry itchy rash for two weeks"})
                            if response.status_code == 202:
                                identifier = response.json()["id"]
                                deadline = time.monotonic() + 180
                                while time.monotonic() < deadline:
                                    if sampling_stop.is_set(): raise RuntimeError("Resource guard stopped the test")
                                    response = request(client, "GET", "/api/diagnosis/jobs/" + identifier)
                                    job = response.json()
                                    if job.get("status") in {"completed", "failed"}:
                                        with metrics_lock: jobs.append(job)
                                        if job["status"] != "completed": raise RuntimeError("An isolated analysis failed")
                                        break
                                    time.sleep(1)
                                else: raise RuntimeError("Analysis completion timed out")
                            elif response.status_code != 429: raise RuntimeError("Submission returned " + str(response.status_code))
                with ThreadPoolExecutor(max_workers=concurrent) as pool:
                    for future in [pool.submit(visitor, index) for index in range(concurrent)]:
                        try: future.result()
                        except Exception as error: failures.append(type(error).__name__ + ": " + str(error))
                elapsed = time.monotonic() - phase_start
                latencies = {endpoint: {"requests": len(values), "p50_ms": percentile(values, .5), "p95_ms": percentile(values, .95), "max_ms": round(max(values) * 1000, 1)} for endpoint, values in metrics.items()}
                waits = [(datetime.fromisoformat(job["started_at"]) - datetime.fromisoformat(job["created_at"])).total_seconds() for job in jobs if job.get("started_at")]
                processing = [(datetime.fromisoformat(job["finished_at"]) - datetime.fromisoformat(job["started_at"])).total_seconds() for job in jobs if job.get("finished_at")]
                stage = {"concurrent_users": concurrent, "elapsed_seconds": round(elapsed, 2), "http_statuses": dict(statuses), "latencies": latencies,
                         "completed_analyses": sum(job["status"] == "completed" for job in jobs), "queue_wait_p95_ms": percentile(waits, .95), "processing_p95_ms": percentile(processing, .95)}
                result["stages"].append(stage); print(json.dumps(stage), flush=True)
                for endpoint, values in latencies.items():
                    target = 5000 if endpoint == "/api/auth/login" else 3000 if endpoint == "/api/diagnosis/analyze" else 2000
                    if values["p95_ms"] > target:
                        result["latency_warnings"].append({"concurrent_users": concurrent, "endpoint": endpoint, "p95_ms": values["p95_ms"], "target_ms": target})
                offset += concurrent
            result["errors"] = failures
            if args.profile:
                response = monitor.get("/test/profile", headers={"X-Verification-Key": "isolated-browser-controls"})
                response.raise_for_status()
                result["profile"] = response.json()
            result["latency_targets_met"] = not result["latency_warnings"]
            result["passed"] = not failures and result["peak_processing_jobs"] <= 1 and (not args.enforce_latency_targets or result["latency_targets_met"])
    finally:
        sampling_stop.set()
        if sampler: sampler.join(timeout=12)
        try: httpx.post(base + "/test/shutdown", headers={"X-Verification-Key": "isolated-browser-controls"}, timeout=10, trust_env=False)
        except httpx.HTTPError: pass
        try: server.wait(timeout=25)
        except subprocess.TimeoutExpired:
            for child in psutil.Process(server.pid).children(recursive=True): child.terminate()
            server.terminate(); server.wait(timeout=10)
        result["server_exit_code"] = server.returncode
        result["cleanup_completed"] = server.returncode == 0
        args.output.parent.mkdir(parents=True, exist_ok=True); args.output.write_text(json.dumps(result, indent=2))
    print("Load test passed:" if result.get("passed") else "Load test needs attention:", args.output)
    return 0 if result.get("passed") and result.get("cleanup_completed") else 1


if __name__ == "__main__": raise SystemExit(main())
