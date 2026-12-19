"""PA-05G.3.4 one-shot revalidation. Live dispatch requires an explicit owner flag."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from app.agents.planner_agent.tools import CompactSemanticArgs
from app.agents.planner_agent.runtime import SEMANTIC_SELECTION_TOOL_NAMES
from . import pa05g3_eval as shared
from .pa05g1_eval import _sha256_json
from .runner import _runtime_source_sha256
from .pa05e21_graph import network_fence

PHASE = "PA-05G.3.4"
PREFLIGHT_DIR = shared.REPORTS_DIR / "pa05g3_4_compact_preflight_v1"
LIVE_DIR = shared.REPORTS_DIR / "pa05g3_4_compact_live_v1"
ROOT = Path(__file__).resolve().parents[3]


def evaluation_fingerprint():
    # Normalize newlines just as the runtime fingerprint does on Windows and Linux.
    files = ("pa05g34_eval.py", "pa05g3_eval.py", "pa05g23_eval.py", "pa05g22_eval.py",
             "pa05g24_offline_eval.py", "pa05g1_eval.py", "pa05g1_cases.py",
             "pa05e21_graph.py", "live_baseline.py", "runner.py")
    base = Path(__file__).parent
    return _sha256_json({name: hashlib.sha256((base / name).read_text(encoding="utf8").encode()).hexdigest()
                         for name in files})


def build_manifest(*, budget=shared.LIVE_BUDGET, scenarios=None):
    sc = shared.build_g31_scenarios() if scenarios is None else scenarios
    material = {
        "phase": PHASE, "target_live_dir": LIVE_DIR.name,
        "runtime_source_sha256": _runtime_source_sha256(),
        "evaluation_source_sha256": evaluation_fingerprint(),
        "execution_order": list(shared.EXECUTION_ORDER),
        "model_config": dict(shared.LIVE_MODEL_CONFIG),
        "runtime_options": dict(shared.RUNTIME_OPTIONS),
        "live_budget": dict(budget),
        "pricing_reference": dict(shared.PRICING_USD_PER_1M),
        "case_fingerprints_sha256": shared._scenario_fingerprints(sc),
    }
    return {**material, "state": "PREFLIGHT_ONLY", "live_started": False,
            "authorization": "SEPARATE_OWNER_FLAG_REQUIRED",
            "git_head_at_preflight": shared._git_head_sha(),
            "config_digest_sha256": _sha256_json(material)}


def verify_manifest(manifest, *, budget=shared.LIVE_BUDGET, scenarios=None):
    expected = build_manifest(budget=budget, scenarios=scenarios)
    ignored = {"git_head_at_preflight"}
    mismatches = [k for k in expected if k not in ignored and manifest.get(k) != expected[k]]
    if mismatches:
        raise RuntimeError("G.3.4 manifest mismatch: " + ", ".join(mismatches))


def compare_historical(manifest):
    old = json.loads((shared.PREFLIGHT_DIR / "frozen_manifest.json").read_text(encoding="utf8"))
    stable = ("execution_order", "model_config", "runtime_options", "live_budget",
              "pricing_reference", "case_fingerprints_sha256")
    drift = [key for key in stable if old.get(key) != manifest.get(key)]
    if drift:
        raise RuntimeError("Unexpected G.3.2 configuration drift: " + ", ".join(drift))
    return {"unchanged": list(stable), "unexpected_drift": drift,
            "expected_changes": {key: {"previous": old.get(key), "current": manifest.get(key)}
                for key in ("phase", "target_live_dir", "runtime_source_sha256", "runner_source_sha256",
                            "evaluation_source_sha256", "config_digest_sha256")}}


def offline_preflight(manifest):
    dummy = {"DEEPSEEK_API_KEY": "sk-offline-g34-dummy", "GEOAPIFY_API_KEY0": "offline-geoapify-key",
             "GEOAPIFY_API_KEY1": "offline-geoapify-key"}
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, dummy), network_fence() as blocked:
        root = Path(tmp)
        path = root / "frozen_manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf8")
        result = execute_live_g34(
            owner_authorized=True, output_dir=root / LIVE_DIR.name, manifest_path=path,
            provider_transport_factory=shared.make_geoapify_mock_transport,
            model_transport_factory=shared.make_dynamic_deepseek_mock_transport)
        if blocked or result["stop_reason"] or list(result["cases"]) != list(shared.EXECUTION_ORDER):
            raise RuntimeError("Offline G.3.4 preflight failed")
        for case in result["cases"].values():
            if not case["user_visible_itinerary"] or case["privacy_audit"]["total_violations"]:
                raise RuntimeError("Offline G.3.4 draft or privacy check failed")
        return {"phase": PHASE, "mode": "OFFLINE_MOCK_PREFLIGHT", "external_network_attempts": len(blocked),
                "stop_reason": result["stop_reason"], "cases": {
                    cid: {"contract_outcome": case["contract_outcome"],
                          "draft_activities": len(case["user_visible_itinerary"]),
                          "required_anchors_preserved": case["required_anchors_preserved"],
                          "verified_route_legs": case["routes"]["verified_route_legs"],
                          "privacy_violations": case["privacy_audit"]["total_violations"],
                          "mock_http_counts": case["http_counts"]}
                    for cid, case in result["cases"].items()}}


class CompactDiagnosticGate(shared.G3CostAndWireGate):
    """Observe bounded structural metadata without persisting model arguments."""

    def on_request(self, request: httpx.Request):
        super().on_request(request)
        body = json.loads(request.content)
        for msg in body.get("messages", ()):
            if msg.get("role") != "tool":
                continue
            target = getattr(self, "_pending_calls", {}).get(msg.get("tool_call_id"))
            if target is None:
                continue
            try:
                reply = json.loads(msg.get("content") or "")
            except (ValueError, TypeError):
                continue
            if isinstance(reply, dict) and reply.get("status") == "rejected":
                target["runtime_tool_status"] = "rejected"
            elif isinstance(reply, dict) and reply.get("status") in {"skeleton_updated", "draft_installed"}:
                target["runtime_tool_status"] = "accepted"
        context = shared._extract_authorized_context_from_llm_body(request.content)
        self._visible_refs = {p["place_id"] for p in
                              (*context.get("required_anchors", ()), *context.get("optional_shortlist", ()))}
        if not self._visible_refs:
            # Subsequent requests can retain only the context from the first request.
            self._visible_refs = getattr(self, "_case_refs", set())
        else:
            self._case_refs = self._visible_refs

    def _extract_response_payload(self, rec, payload):
        super()._extract_response_payload(rec, payload)
        rec["selected_tool_names"] = [n if n in SEMANTIC_SELECTION_TOOL_NAMES else "unknown"
                                      for n in rec.get("selected_tool_names", ())]
        choices = payload.get("choices") or []
        choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        reason = choice.get("finish_reason")
        rec["finish_reason"] = reason if reason in {"length", "stop", "tool_calls", "content_filter"} else None
        calls = (choice.get("message") or {}).get("tool_calls") or []
        diagnostics = []
        for call in calls[:12]:
            fn = call.get("function") or {}
            name, raw = fn.get("name"), fn.get("arguments")
            item = {"tool_name": name if name in SEMANTIC_SELECTION_TOOL_NAMES else "unknown",
                    "argument_length": len(raw) if isinstance(raw, str) else None,
                    "parse_status": None, "schema_status": "not_checked",
                    "reference_status": "not_checked", "parse_error_position": None,
                    "runtime_tool_status": "unobserved"}
            if isinstance(call.get("id"), str):
                self._pending_calls[call["id"]] = item
            try:
                parsed = json.loads(raw) if isinstance(raw, str) else raw
                item["parse_status"] = "valid"
            except json.JSONDecodeError as exc:
                item.update(parse_status="likely_truncation" if reason == "length" else "invalid_json",
                            parse_error_position=exc.pos)
                diagnostics.append(item)
                continue
            if name == "update_planning_skeleton":
                try:
                    args = CompactSemanticArgs.model_validate(parsed)
                    item["schema_status"] = "valid"
                    refs = [a.id for d in args.days for a in d.activities] + [d.id for d in args.decisions]
                    item["reference_status"] = ("all_in_initial_context" if all(
                        ref in getattr(self, "_case_refs", set()) for ref in refs) else "unknown_reference")
                except ValidationError:
                    item["schema_status"] = "invalid"
            diagnostics.append(item)
        rec["contract_diagnostics"] = diagnostics

    def begin_case(self, *args, **kwargs):
        self._case_refs = set()
        self._visible_refs = set()
        self._pending_calls = {}
        super().begin_case(*args, **kwargs)


def enrich_evidence(evidence, result, gate):
    first = evidence["semantic_decisions"]["first_draft_turn"]
    invalid = {d.get("attempt"): d for d in evidence["invalid_tool_diagnostics"]}
    for turn in evidence["model_usage"]["turns"]:
        attempt = turn["attempt"]
        turn["draft_installed_by_turn"] = None if first is None else attempt >= first
        turn["recovery"] = invalid.get(attempt)
    if evidence["error"] or any(t["status_code"] and t["status_code"] >= 400 for t in evidence["model_usage"]["turns"]):
        classification = "provider_or_model_failure"
    elif first is not None:
        classification = ("validated_completion" if evidence["validation_is_valid"] and evidence["outcome_status"] == "completed"
                          else "draft_with_validation_findings" if not evidence["validation_is_valid"]
                          else "validated_provisional_draft")
    elif invalid:
        classification = ("likely_truncation" if any(d["parse_category"] == "likely_truncation" for d in invalid.values())
                          else "invalid_json")
    else:
        diagnostics = [d for t in evidence["model_usage"]["turns"] for d in t["contract_diagnostics"]]
        classification = ("invalid_schema" if any(d["schema_status"] == "invalid" for d in diagnostics)
                          else "unknown_reference" if any(d["reference_status"] == "unknown_reference" for d in diagnostics)
                          else "no_draft")
    evidence["contract_outcome"] = classification
    rows = evidence["user_visible_itinerary"]
    legs = evidence["routes"]["verified_leg_details"]
    priorities = {(i["day_date"], i["place_id"]): i["priority"] for i in evidence["semantic_activity_intents"]}
    evidence["experience_metrics"] = {
        "scheduled_activities": len(rows),
        "primary_experiences_per_day": {
            day: sum(priorities.get((r["day_date"], r["place_id"]), 0) >= 2
                     for r in rows if r["day_date"] == day) for day in evidence["planned_dates"]},
        "verified_travel_minutes": evidence["routes"]["scheduled_travel_min"] if legs else None,
        "longest_verified_walk_minutes": max(
            ((l["estimated_duration_sec"] + 59) // 60 for l in legs if l["mode"] == "walk"), default=None),
    }


def format_itineraries(cases, *, mode_label, note_line):
    lines = [f"# {mode_label}", "", note_line, ""]
    for cid in shared.EXECUTION_ORDER:
        if cid not in cases:
            continue
        case = cases[cid]
        lines += [f"## {cid} — {case['title']}", "",
                  f"Outcome: {case.get('contract_outcome', 'unavailable')} · "
                  f"{case['outcome_status']} · validation {case['validation_tier']}", ""]
        routes = case["routes"]
        lines += [f"Routes: {routes['bound_route_legs']} bound, {routes['verified_route_legs']} verified, "
                  f"{routes['remaining_missing_route_legs']} missing.", "",
                  "| Date | Time | Place | Duration / source | Purpose | Incoming travel | Unknown facts |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for row in case["user_visible_itinerary"]:
            def cell(value):
                return str(value if value is not None else "unknown").replace("|", "/").replace("\n", " ")
            travel = row["incoming_walk"] if row["route_status"] != "verified" else (
                f"{row['incoming_mode']}: {row['incoming_walk']}")
            lines.append("| " + " | ".join(map(cell, (
                row["day_date"], f"{row['start']}–{row['end']}", row["name"],
                f"{row['duration_min']} min / {row['duration_source']}", row["purpose"], travel,
                ", ".join(row["unknown_fields"]) or "none recorded"))) + " |")
        if not case["user_visible_itinerary"]:
            lines.append("| — | — | No installed draft | — | — | — | — |")
        lines += ["", "### Intentional free time and unresolved needs", ""]
        for note in case.get("planning_notes", ()):
            lines.append(f"- {note['day_date']} · free: {json.dumps(note['free'], ensure_ascii=False)} · "
                         f"unfilled: {json.dumps(note['unfilled'], ensure_ascii=False)}")
        lines.append("")
    return "\n".join(lines)


def execute_live_g34(*, owner_authorized, output_dir=LIVE_DIR,
                     manifest_path=PREFLIGHT_DIR / "frozen_manifest.json",
                     provider_transport_factory=None, model_transport_factory=None):
    """Use the same execution core for live and temporary, explicitly mocked tests."""
    mocked = provider_transport_factory is not None and model_transport_factory is not None
    if (provider_transport_factory is None) != (model_transport_factory is None):
        raise ValueError("Both mock transport factories are required")
    if output_dir.name != LIVE_DIR.name:
        raise ValueError("G.3.4 requires its independent live directory")
    if not mocked:
        if output_dir.resolve() != LIVE_DIR.resolve() or manifest_path.resolve() != (PREFLIGHT_DIR / "frozen_manifest.json").resolve():
            raise ValueError("Live execution requires the committed G.3.4 paths")
        if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, text=True).strip():
            raise RuntimeError("Commit tracked implementation and manifest before live dispatch")
        relative = manifest_path.resolve().relative_to(ROOT).as_posix()
        committed = subprocess.check_output(["git", "show", f"HEAD:{relative}"], cwd=ROOT)
        if json.loads(committed) != json.loads(manifest_path.read_text(encoding="utf8")):
            raise RuntimeError("Manifest must be committed before live dispatch")
    return shared._execute_frozen_live(
        phase=PHASE, verify_manifest=verify_manifest, owner_authorized=owner_authorized,
        output_dir=output_dir, manifest_path=manifest_path,
        provider_transport_factory=provider_transport_factory, model_transport_factory=model_transport_factory,
        model_gate_factory=CompactDiagnosticGate, evidence_enricher=enrich_evidence,
        report_formatter=format_itineraries,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=PHASE)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--owner-authorized", action="store_true")
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args(argv)
    if args.live:
        if args.freeze:
            parser.error("Choose freeze or live")
        if not args.owner_authorized:
            parser.error("Live execution requires --owner-authorized")
        # Load only the existing evaluation credentials. Never print their values.
        from dotenv import dotenv_values
        local = dotenv_values(ROOT / "backend" / ".env")
        for key in ("DEEPSEEK_API_KEY", "GEOAPIFY_API_KEY0", "GEOAPIFY_API_KEY1", "GEOAPIFY_API_KEY"):
            if key not in os.environ and local.get(key):
                os.environ[key] = local[key]
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        result = execute_live_g34(owner_authorized=args.owner_authorized)
        print(json.dumps({"phase": PHASE, "stop_reason": result["stop_reason"], "cases": list(result["cases"])}))
    elif args.freeze:
        manifest = build_manifest()
        diff = compare_historical(manifest)
        preflight = offline_preflight(manifest)
        PREFLIGHT_DIR.mkdir(parents=True, exist_ok=False)
        for name, data in (("frozen_manifest.json", manifest), ("configuration_diff.json", diff),
                           ("summary.json", preflight)):
            (PREFLIGHT_DIR / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
        print("G.3.4 offline preflight passed; manifest frozen")
    else:
        verify_manifest(json.loads((PREFLIGHT_DIR / "frozen_manifest.json").read_text(encoding="utf8")))
        print("G.3.4 manifest verified")


if __name__ == "__main__":
    main()
