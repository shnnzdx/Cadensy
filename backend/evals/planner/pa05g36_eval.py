"""PA-05G.3.6 one-shot duration revalidation using the existing G.3 runner."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import pa05g3_eval as shared
from . import pa05g34_eval as previous
from .pa05e21_graph import network_fence
from .pa05g1_eval import _sha256_json
from .runner import _runtime_source_sha256

PHASE = "PA-05G.3.6"
PREFLIGHT_DIR = shared.REPORTS_DIR / "pa05g3_6_duration_preflight_v1"
LIVE_DIR = shared.REPORTS_DIR / "pa05g3_6_duration_live_v1"
ROOT = Path(__file__).resolve().parents[3]


def build_manifest(*, budget=shared.LIVE_BUDGET, scenarios=None):
    scenarios = shared.build_g31_scenarios() if scenarios is None else scenarios
    material = {
        "phase": PHASE, "target_live_dir": LIVE_DIR.name,
        "runtime_source_sha256": _runtime_source_sha256(),
        "evaluation_source_sha256": _sha256_json({
            "previous": previous.evaluation_fingerprint(),
            "current": hashlib.sha256(Path(__file__).read_text(encoding="utf8").encode()).hexdigest(),
        }),
        "execution_order": list(shared.EXECUTION_ORDER),
        "model_config": dict(shared.LIVE_MODEL_CONFIG),
        "runtime_options": dict(shared.RUNTIME_OPTIONS),
        "live_budget": dict(budget),
        "pricing_reference": dict(shared.PRICING_USD_PER_1M),
        "case_fingerprints_sha256": shared._scenario_fingerprints(scenarios),
    }
    return {**material, "state": "PREFLIGHT_ONLY", "live_started": False,
            "authorization": "SEPARATE_OWNER_FLAG_REQUIRED",
            "git_head_at_preflight": shared._git_head_sha(),
            "config_digest_sha256": _sha256_json(material)}


def verify_manifest(manifest, *, budget=shared.LIVE_BUDGET, scenarios=None):
    expected = build_manifest(budget=budget, scenarios=scenarios)
    mismatch = [k for k in expected if k != "git_head_at_preflight" and manifest.get(k) != expected[k]]
    if mismatch:
        raise RuntimeError("G.3.6 manifest mismatch: " + ", ".join(mismatch))


def compare_previous(manifest):
    old = json.loads((previous.PREFLIGHT_DIR / "frozen_manifest.json").read_text(encoding="utf8"))
    stable = ("execution_order", "model_config", "runtime_options", "live_budget",
              "pricing_reference", "case_fingerprints_sha256")
    drift = [k for k in stable if old.get(k) != manifest.get(k)]
    if drift:
        raise RuntimeError("Unexpected G.3.4 configuration drift: " + ", ".join(drift))
    return {"unchanged": list(stable), "unexpected_drift": drift,
            "expected_changes": {k: {"previous": old.get(k), "current": manifest.get(k)}
                for k in ("phase", "target_live_dir", "runtime_source_sha256",
                          "evaluation_source_sha256", "config_digest_sha256")}}


def execute(*, owner_authorized, output_dir=LIVE_DIR,
            manifest_path=PREFLIGHT_DIR / "frozen_manifest.json", mocked=False):
    if not mocked:
        if output_dir.resolve() != LIVE_DIR.resolve() or manifest_path.resolve() != (
                PREFLIGHT_DIR / "frozen_manifest.json").resolve():
            raise ValueError("Live execution requires the committed G.3.6 paths")
        if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"],
                                   cwd=ROOT, text=True).strip():
            raise RuntimeError("Commit tracked implementation and manifest before live dispatch")
        relative = manifest_path.resolve().relative_to(ROOT).as_posix()
        committed = subprocess.check_output(["git", "show", f"HEAD:{relative}"], cwd=ROOT)
        if json.loads(committed) != json.loads(manifest_path.read_text(encoding="utf8")):
            raise RuntimeError("Manifest must be committed before live dispatch")
    elif output_dir.resolve() == LIVE_DIR.resolve():
        raise ValueError("Mock execution cannot use the live directory")
    return shared._execute_frozen_live(
        phase=PHASE, verify_manifest=verify_manifest, owner_authorized=owner_authorized,
        output_dir=output_dir, manifest_path=manifest_path,
        provider_transport_factory=shared.make_geoapify_mock_transport if mocked else None,
        model_transport_factory=shared.make_dynamic_deepseek_mock_transport if mocked else None,
        model_gate_factory=previous.CompactDiagnosticGate,
        evidence_enricher=previous.enrich_evidence, report_formatter=previous.format_itineraries)


def offline_preflight(manifest):
    dummy = {"DEEPSEEK_API_KEY": "sk-offline-g36-dummy", "GEOAPIFY_API_KEY0": "offline-geoapify-key",
             "GEOAPIFY_API_KEY1": "offline-geoapify-key"}
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, dummy), network_fence() as blocked:
        root = Path(tmp)
        path = root / "frozen_manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf8")
        result = execute(owner_authorized=True, output_dir=root / LIVE_DIR.name, manifest_path=path, mocked=True)
        if blocked or result["stop_reason"] or list(result["cases"]) != list(shared.EXECUTION_ORDER):
            raise RuntimeError("G.3.6 offline preflight failed")
        for case in result["cases"].values():
            if not case["user_visible_itinerary"] or case["privacy_audit"]["total_violations"]:
                raise RuntimeError("G.3.6 offline draft or privacy check failed")
        return {"phase": PHASE, "mode": "OFFLINE_MOCK_PREFLIGHT", "external_network_attempts": len(blocked),
                "stop_reason": result["stop_reason"], "cases": {
                    cid: {"draft_activities": len(c["user_visible_itinerary"]),
                          "required_anchors_preserved": c["required_anchors_preserved"],
                          "verified_route_legs": c["routes"]["verified_route_legs"],
                          "duration_progression": c["duration_progression"],
                          "privacy_violations": c["privacy_audit"]["total_violations"]}
                    for cid, c in result["cases"].items()}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=PHASE)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--owner-authorized", action="store_true")
    args = parser.parse_args(argv)
    if args.live and args.freeze:
        parser.error("Choose freeze or live")
    if args.live:
        if not args.owner_authorized:
            parser.error("Live execution requires --owner-authorized")
        from dotenv import dotenv_values
        local = dotenv_values(ROOT / "backend" / ".env")
        for key in ("DEEPSEEK_API_KEY", "GEOAPIFY_API_KEY0", "GEOAPIFY_API_KEY1", "GEOAPIFY_API_KEY"):
            if key not in os.environ and local.get(key):
                os.environ[key] = local[key]
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        result = execute(owner_authorized=True)
        print(json.dumps({"phase": PHASE, "stop_reason": result["stop_reason"], "cases": list(result["cases"])}))
    elif args.freeze:
        manifest = build_manifest()
        diff = compare_previous(manifest)
        preflight = offline_preflight(manifest)
        PREFLIGHT_DIR.mkdir(parents=True, exist_ok=False)
        for name, data in (("frozen_manifest.json", manifest), ("configuration_diff.json", diff),
                           ("summary.json", preflight)):
            (PREFLIGHT_DIR / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
        print("G.3.6 offline preflight passed; manifest frozen")
    else:
        verify_manifest(json.loads((PREFLIGHT_DIR / "frozen_manifest.json").read_text(encoding="utf8")))
        print("G.3.6 manifest verified")


if __name__ == "__main__":
    main()
