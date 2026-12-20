"""Local evaluation API/worker. Live mode requires the consumed manifest marker."""
import json
import logging
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from scripts.pa04d_controlled_runtime import guard

guard()
mode = os.environ.get("PA05H2_MODE")
if mode not in ("offline", "live"):
    raise RuntimeError("Use the Stage B entry point")
control = Path(os.environ["CADENSY_E2E_RUNTIME_CONTROL_DIR"])
out = Path(os.environ["CADENSY_E2E_ARTIFACT_DIR"])
out.mkdir(parents=True, exist_ok=True)
control.mkdir(parents=True, exist_ok=True)
os.environ["UNSPLASH_ACCESS_KEY"] = ""
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["CADENSY_PLANNER_RUNTIME"] = "next"
os.environ["MOCK_AI"] = "0"
if mode == "live":
    digest = os.environ.get("PA05H2_AUTHORIZED_SHA256", "")
    marker = ROOT / "backend/evals/reports/pa05h2_stage_b/.live-started"
    if not digest or not marker.is_file() or marker.read_text().strip() != digest:
        raise RuntimeError("Missing consumed authorization marker")
    from evals.pa05h2_stage_b_entry import verify_manifest
    verify_manifest(digest)
    from dotenv import dotenv_values
    values = dotenv_values(ROOT / "backend/.env")
    geo = os.environ.get("GEOAPIFY_API_KEY0") or values.get("GEOAPIFY_API_KEY0")
    deepseek = os.environ.get("DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY")
    if not geo or not deepseek:
        raise RuntimeError("Evaluation credentials missing")
    os.environ["GEOAPIFY_API_KEY"] = geo
    os.environ["DEEPSEEK_API_KEY"] = deepseek
else:
    os.environ["GEOAPIFY_API_KEY"] = "offline-geo"
    os.environ["DEEPSEEK_API_KEY"] = "offline-deepseek"
    connect, connect_ex, resolve = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
    def local(host):
        if host not in ("localhost", "127.0.0.1", "::1", None):
            raise OSError("Offline evaluation blocks external network")
    def local_connect(sock, address):
        local(address[0] if isinstance(address, tuple) else "non-IP")
        return connect(sock, address)
    def local_connect_ex(sock, address):
        local(address[0] if isinstance(address, tuple) else "non-IP")
        return connect_ex(sock, address)
    def local_resolve(host, *args, **kwargs):
        local(host)
        return resolve(host, *args, **kwargs)
    socket.socket.connect = local_connect
    socket.socket.connect_ex = local_connect_ex
    socket.getaddrinfo = local_resolve

# HTTP libraries may log URLs or request details. Keep only the fixed-category ledger.
logging.disable(logging.CRITICAL)
import httpx
from evals.planner.pa05h2_stage_a import CITY, Ledger
from evals.planner.pa05h2_stage_b import install, ledger_summary, real_pools

ledger = Ledger(canaries=("5 km per day", "5 km/day"))
def save():
    temp = out / "ledger.tmp"
    temp.write_text(json.dumps(ledger_summary(ledger), indent=2) + "\n", encoding="utf8")
    temp.replace(out / "ledger.json")

def offline_pools():
    # Exercise the same gated HTTP clients with deterministic in-memory responses.
    # The fixture is a wire test, and makes no assertions about real city facts.
    from dataclasses import replace
    from evals.planner import pa05g3_eval as g3
    scenario = g3.build_g31_scenarios()["G31-B"]
    scenario = replace(scenario, brief=replace(scenario.brief, destination=CITY.get()))
    geo = g3.make_geoapify_mock_transport(scenario, expected_api_key="offline-geo")
    model = g3.make_dynamic_deepseek_mock_transport(scenario)
    def dispatch(request):
        return (geo if request.url.host == "api.geoapify.com" else model).handle_request(request)
    return httpx.MockTransport(dispatch), httpx.MockTransport(dispatch)

import uvicorn
with install(ledger, control / "trip-cities.json",
             real_pools if mode == "live" else offline_pools, save):
    uvicorn.run("app.api.main:app", host="127.0.0.1", port=8000, access_log=False, log_config=None)
