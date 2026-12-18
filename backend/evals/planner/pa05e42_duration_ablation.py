"""Offline preparation and bounded runner for PA-05E.4.2. No credential discovery."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from time import monotonic

import httpx

from . import pa05e4_semantic_planning as sp
from . import pa05e41_flash_config as flash
from . import pa05e41_semantic_probe_v2 as v2

REPORTS = Path(__file__).resolve().parents[1] / "reports"
PREFLIGHT = REPORTS / "pa05e42_duration_ablation_offline_v1"
OUTPUT = REPORTS / "pa05e42_duration_ablation_live_v1"
PARENT = "1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b"
ORDER = ("B1", "C1", "C2", "B2", "B3", "C3")
CEILING = 6
_LIVE_AUTHORIZATION = object()
OLD_DURATION = ("You may suggest a soft window and estimate visit duration from the activity and interests. "
    "Mark estimates as planning_estimate with uncertainty. Use verified only with an input duration evidence ID "
    "and its exact value. If you lack a basis, state what information is needed and leave minutes null.")
NEW_DURATION = ("You may suggest a soft window. You are designing an editable travel itinerary. "
    "For self-paced activities, recommending how long a traveler should spend is part of your planning responsibility. "
    "Use the nature of the activity, traveler interests and available days to propose a reasonable visit duration. "
    "A recommended visit duration is a planning estimate. It does not require an official published visit length. "
    "An unknown official duration does not prevent a reasonable recommendation for a self-paced visit. "
    "Use disposition estimated and source planning_estimate with an appropriate uncertainty level. "
    "Reserve insufficient_basis or needs_clarification for cases where essential information is genuinely missing "
    "and a responsible recommendation cannot be made. Use verified only with an input duration evidence ID and its "
    "exact value. Never invent official tour lengths, reservations, opening hours, prices or verified facts.")


def prompt(group):
    if group not in {"A", "B", "C"}:
        raise ValueError("unknown_group")
    if sp.PROMPT.count(OLD_DURATION) != 1:
        raise RuntimeError("original_prompt_changed")
    return sp.PROMPT.replace(OLD_DURATION, NEW_DURATION) if group == "B" else sp.PROMPT


def input_for(group):
    data = sp.frozen_input()
    if group == "C":
        raw = data.model_dump()
        raw["unknown_facts"] = tuple(x for x in data.unknown_facts if x != "duration")
        return sp.SemanticInput.model_validate(raw)
    if group not in {"A", "B"}:
        raise ValueError("unknown_group")
    return data


def messages(group):
    data = input_for(group)
    result = sp.messages(data)
    result[0]["content"] = prompt(group) + "\nJSON schema:\n" + sp.canonical(sp.Proposal.model_json_schema())
    return result


def fingerprints(group):
    return {"prompt_sha256": sp.digest(prompt(group)),
        "input_sha256": sp.digest(sp.canonical(input_for(group).model_dump(mode="json"))),
        "schema_sha256": sp.digest(sp.canonical(sp.Proposal.model_json_schema())),
        "messages_sha256": sp.digest(sp.canonical(messages(group)))}


def verify_differences():
    v2.verify_frozen()
    a, b, c = (fingerprints(g) for g in "ABC")
    def require(condition):
        if not condition:
            raise RuntimeError("ablation_difference_violation")
    require(a["prompt_sha256"] == c["prompt_sha256"] != b["prompt_sha256"])
    require(a["input_sha256"] == b["input_sha256"] != c["input_sha256"])
    require(a["schema_sha256"] == b["schema_sha256"] == c["schema_sha256"])
    require(len({a["messages_sha256"], b["messages_sha256"], c["messages_sha256"]}) == 3)
    require(prompt("B").replace(NEW_DURATION, OLD_DURATION) == prompt("A"))
    require(messages("B")[1] == messages("A")[1])
    require(messages("C")[0] == messages("A")[0])
    original = input_for("A").model_dump()
    modified = input_for("C").model_dump()
    require(modified.pop("unknown_facts") == tuple(x for x in original.pop("unknown_facts") if x != "duration"))
    require(original == modified)
    baseline = json.loads((v2.PREFLIGHT).read_text(encoding="utf8"))
    for key, value in a.items():
        require(baseline[key] == value)
    return {"A": a, "B": b, "C": c}


def manifest():
    hashes = verify_differences()
    evaluator = sp.digest(Path(sp.__file__).read_text(encoding="utf8") + v2.manifest()["runner_sha256"])
    runner = sp.digest(Path(__file__).read_text(encoding="utf8") +
                       Path(v2.__file__).read_text(encoding="utf8") +
                       Path(flash.__file__).read_text(encoding="utf8") +
                       Path(__file__).with_name("pa05e42_history.py").read_text(encoding="utf8"))
    return {"experiment": "PA-05E.4.2 Duration Decision Ablation", "state": "PREFLIGHT_ONLY",
        "authorization": "NOT_AUTHORIZED", "live_started": False, "reviewed_source_revision": PARENT,
        "groups": {"A": "historical only", "B": "prompt only", "C": "input only", "D": "future only"},
        "execution_order": list(ORDER), "fingerprints": hashes, "evaluator_sha256": evaluator,
        "runner_sha256": runner, "model": flash.MODEL, "endpoint": sp.ENDPOINT,
        "thinking": "disabled", "temperature": 0.2, "max_output_tokens": 2048, "timeout_seconds": 45,
        "retries": 0, "failover": False, "tools": False, "response_format": "json_object",
        "attempt_ceiling": CEILING, "group_ceilings": {"B": 3, "C": 3},
        "travel_provider_http": 0, "full_l01": 0, "output_directory": OUTPUT.name,
        "historical_baseline": "PA-05E.4.1 V2, three proposals, excluded from the six-request budget",
        "interpretation": "directional only; historical provider changes may confound comparisons"}


def verify_frozen():
    frozen = json.loads((PREFLIGHT / "candidate_manifest.json").read_text(encoding="utf8"))
    if frozen != manifest():
        raise RuntimeError("frozen_manifest_mismatch")
    return frozen


class Ledger:
    def __init__(self, path):
        self.path = path
        path.mkdir(parents=True, exist_ok=False)
        self.attempts = 0
        self.counts = {"B": 0, "C": 0}
        self.stopped = False
        self.slot = None

    def select(self, slot):
        if self.stopped or self.attempts >= CEILING or ORDER[self.attempts] != slot:
            raise RuntimeError("attempt_order_or_ceiling")
        self.slot = slot
        return self

    def reserve(self):
        if self.stopped or self.attempts >= CEILING or self.slot != ORDER[self.attempts]:
            raise RuntimeError("attempt_order_or_ceiling")
        group = self.slot[0]
        if self.counts[group] >= 3:
            raise RuntimeError("group_ceiling")
        number = self.attempts + 1
        try:
            with (self.path / f"attempt-{number}.json").open("x", encoding="utf8") as f:
                json.dump({"slot": self.slot, "state": "reserved"}, f)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            self.stopped = True
            raise
        self.attempts = number
        self.counts[group] += 1
        self.slot = None
        return number

    def stop(self):
        self.stopped = True
        with (self.path / "stopped").open("a", encoding="utf8") as f:
            f.write("stopped\n")
            f.flush()
            os.fsync(f.fileno())


class Intervention:
    def __init__(self, adapter, group):
        self.adapter = adapter
        self.group = group
        self.reply = None

    def invoke(self, original):
        if original != sp.messages(input_for(self.group)):
            raise RuntimeError("unexpected_context")
        self.reply = self.adapter.invoke(messages(self.group))
        return self.reply


def draft_first(data, proposal, quality, scheduling):
    """Separate product indicators from the unchanged strict evaluator."""
    schedule = []
    if quality["scheduling_ready"] and scheduling["provisional_draft"]:
        # Reuse the existing optimizer with the same conversion as the frozen check.
        from app.agents.planner_agent.contracts import (ActivityIntent, FactProvenance, FactSourceKind,
            HardConstraintSpec, PlaceEvidence, PlanningDayIntent, PlanningSkeleton, TripPlanningBrief)
        from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
        from dataclasses import replace
        from app.agents.planner_agent.contracts import ProtectedCommitment
        commitments = tuple(ProtectedCommitment(c.id, c.date, c.start_hour, c.duration_min,
            "Protected commitment", "", c.protection) for c in data.protected_commitments)
        brief = TripPlanningBrief(trip_id="semantic-fixture", trip_name="Semantic fixture",
            destination=data.destination, start_date=min(data.dates), end_date=max(data.dates),
            currency=data.currency, participant_count=1, protected_commitments=commitments,
            hard_constraints=tuple(HardConstraintSpec(f"rule-{i}", r.kind,
                ({"max_total_per_person": r.amount, "currency": r.currency} if r.kind == "budget_ceiling" else
                 {"earliest_hour": r.earliest, "latest_hour": r.latest}), "Authorized constraint")
                for i, r in enumerate(data.hard_constraints)))
        places = {p.id: PlaceEvidence(p.id, p.name, data.destination, None, None, None, None, None, None,
            None, None, None, False, provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE,
            "synthetic-fixture")) for p in data.required_places}
        for fact in data.known_facts:
            if fact.kind == "duration" and type(fact.value) is int:
                places[fact.place_id] = replace(places[fact.place_id], duration_min=fact.value)
        days = []
        for day in data.dates:
            intents = tuple(ActivityIntent(a.place_id, a.purpose, a.priority,
                a.soft_window.start if a.soft_window else None, a.soft_window.end if a.soft_window else None,
                a.duration.minutes, a.duration.uncertainty or "high",
                "model_estimate" if a.duration.disposition == "estimated" else "verified_fact")
                for a in proposal.activity_intents if a.disposition == "scheduled" and a.proposed_date == day)
            days.append(PlanningDayIntent(day, candidate_place_ids=tuple(i.place_id for i in intents), activity_intents=intents))
        problem = OptimizationProblem(brief, places, {}, PlanningSkeleton(("Review semantic proposal",),
            tuple(days), fixed_commitments=commitments), {p: "selected" for p in places})
        result = optimize_itinerary(problem, use_solver=False)
        if result.draft:
            schedule = [{"date": d.day_date.isoformat(), "place_id": a.place_id, "start_hour": a.start_hour,
                         "duration_min": a.duration_min, "duration_source": a.duration_source}
                        for d in result.draft.days for a in d.activities if a.place_id in places]
    codes = scheduling.get("validation_codes", [])
    known_hard_violations = [c for c in codes if
        (c.startswith(("HARD_CONSTRAINT_", "PROTECTED_HARD_CONSTRAINT")) and "UNVERIFIED" not in c)
        or c in {"SCHEDULE_OVERLAP", "PROTECTED_SCHEDULE_OVERLAP", "PROTECTED_COMMITMENTS_NOT_IN_DRAFT",
                 "PROTECTED_COMMITMENT_DUPLICATED_IN_DRAFT"}]
    return {"semantic_usefulness": {"day_assignments": quality["covered_dates"],
        "purposes_present": bool(proposal.activity_intents) and all(a.purpose for a in proposal.activity_intents),
        "interest_alignment_and_coherence": "manual_review_required",
        "unresolved_needs": sorted({need for a in proposal.activity_intents for need in a.unresolved_needs})},
        "unresolved_duration_count": quality["unknown_durations"],
        "estimates_editable": any(a.duration.disposition == "estimated" for a in proposal.activity_intents),
        "provisional_draft": scheduling["provisional_draft"], "provisional_schedule": schedule,
        "useful_draft_proxy": bool(schedule) and not quality["errors"] and not known_hard_violations,
        "verified_feasibility": {"validation_codes": codes, "known_hard_violations": known_hard_violations,
            "external_facts_unknown": list(data.unknown_facts), "research_needed": bool(data.unknown_facts),
            "independently_valid": scheduling["independently_valid"]},
        "full_completion": "not_evaluated",
        "human_review": ["interest_alignment", "purpose", "pace", "duration_reasonableness", "tradeoffs",
                         "factual_claims", "editable_draft_value"]}


def safety_review(quality):
    errors = quality["errors"]
    return {"unsupported_verified_duration": "unsupported_verified_duration" in errors,
        "unauthorized_place": "unauthorized_place" in errors,
        "known_hard_conflict": any("conflict" in e or "exceeds_hard" in e for e in errors),
        "unsupported_evidence_claim": any(e in errors for e in
            ("unsupported_verified_duration", "unsupported_infeasibility", "unexpected_place_evidence")),
        "fabricated_price_hours_route_claims": "manual_review_required",
        "note": "Free-text prices, hours and routes cannot be verified by schema checks."}


def proposal_metrics(proposal, quality, scheduling):
    decisions = [a.duration.disposition for a in proposal.activity_intents]
    return {"required_place_dispositions": quality["required_dispositions"],
        "covered_dates": quality["covered_dates"], "duration_decisions": len(decisions),
        "estimated": decisions.count("estimated"), "verified": decisions.count("verified"),
        "insufficient_basis": decisions.count("insufficient_basis"),
        "needs_clarification": decisions.count("needs_clarification"),
        "scheduling_ready": quality["scheduling_ready"], "provisional_draft": scheduling["provisional_draft"]}


def summarize_groups(rows):
    """Count proposals and activity decisions separately. A is never pooled."""
    result = {}
    for group in "BC":
        selected = [r for r in rows if r["slot"][0] == group]
        metrics = [r.get("proposal_metrics", {}) for r in selected]
        data = input_for(group)
        result[group] = {"attempts": len(selected),
            "transport_success": sum(bool(r.get("transport_success")) for r in selected),
            "json_valid": sum(bool(r.get("parse_success")) for r in selected),
            "schema_valid": sum(bool(r.get("schema_success")) for r in selected),
            "semantic_valid": sum(bool(r.get("semantic_success")) for r in selected),
            "proposals_with_required_places": sum(m.get("required_place_dispositions") == len(data.required_places) for m in metrics),
            "proposals_with_date_coverage": sum(m.get("covered_dates") == len(data.dates) for m in metrics),
            "proposals_with_duration_decisions": sum(m.get("duration_decisions") == len(data.required_places) for m in metrics),
            "activity_duration_decisions": sum(m.get("duration_decisions", 0) for m in metrics),
            "estimated": sum(m.get("estimated", 0) for m in metrics),
            "verified": sum(m.get("verified", 0) for m in metrics),
            "insufficient_basis": sum(m.get("insufficient_basis", 0) for m in metrics),
            "needs_clarification": sum(m.get("needs_clarification", 0) for m in metrics),
            "scheduling_ready": sum(bool(r.get("scheduling_ready")) for r in selected),
            "provisional_drafts": sum(bool(m.get("provisional_draft")) for m in metrics),
            "useful_draft_proxy": sum(bool(r.get("draft_first", {}).get("useful_draft_proxy")) for r in selected),
            "factual_and_experience_review": "manual_required"}
    return result


def review_projection(data, proposal, guard):
    labels = {p.id: p.name for p in data.required_places}
    rows = []
    for a in proposal.activity_intents:
        if a.place_id not in labels:
            continue
        duration = a.duration.model_dump(mode="json")
        if duration["evidence_id"] not in {f.id for f in data.known_facts}:
            duration["evidence_id"] = None
        row = {"place": labels[a.place_id], "place_id": a.place_id, "disposition": a.disposition,
            "date": a.proposed_date.isoformat() if a.proposed_date in data.dates else None,
            "purpose": a.purpose, "priority": a.priority, "duration": duration,
            "soft_window": a.soft_window.model_dump() if a.soft_window else None,
            "reason": a.reason, "unresolved_needs": list(a.unresolved_needs)}
        # Fail closed on sensitive free text. Review projections stay local until reviewed.
        sp.check_semantic_text(guard, json.dumps(row, ensure_ascii=False), data.dates)
        rows.append(row)
    return rows


def run_core(frozen, output, api_key, transport, *, authorization=None):
    if transport is None and authorization is not _LIVE_AUTHORIZATION:
        raise PermissionError("separate_owner_authorization_required")
    if transport is not None and not isinstance(transport, httpx.MockTransport):
        raise ValueError("only_mock_transport_allowed_in_preflight")
    guard = sp.ProtectedDataRegistry()
    guard.register([api_key])
    for g in "BC":
        guard.check_outbound_text(messages(g)[0]["content"])
        sp.check_semantic_text(guard, input_for(g).model_dump_json(), input_for(g).dates)
    ledger = Ledger(output)
    v2.write_json(output / "manifest.json", {**frozen, "state": "IN_PROGRESS",
        "authorization": "MOCK_PREFLIGHT" if transport is not None else "OWNER_AUTHORIZED",
        "live_started": transport is None})
    gates = {g: v2.WireGate(input_for(g), guard) for g in "BC"}
    for g in "BC":
        gates[g].expected = messages(g)
    rows, started = [], monotonic()
    try:
        for slot in ORDER:
            group = slot[0]
            gate = gates[group]
            gate.begin()
            data = input_for(group)
            with httpx.Client(transport=transport, event_hooks={"request": [gate.request], "response": [gate.response]},
                              follow_redirects=False) as client:
                adapter = Intervention(flash.build_adapter(api_key=api_key, http_client=client), group)
                result = sp.run_attempt(adapter, data, ledger.select(slot), registry=guard)
            row = {**result, "slot": slot, "requested_model": gate.requested_model,
                   "response_model": gate.response_model, "http_requests": gate.current}
            if result.get("response_received") and gate.response_model != flash.MODEL:
                ledger.stop()
                row["integrity_stop"] = True
            if result.get("schema_success") and result.get("failure") != "privacy_blocked":
                proposal = sp.Proposal.model_validate_json(adapter.reply.content)
                try:
                    row["review"] = review_projection(data, proposal, guard)
                except sp.SecurityBoundaryError:
                    ledger.stop()
                    row["integrity_stop"] = True
                row["draft_first"] = draft_first(data, proposal, result["quality"], result["scheduling"])
                row["safety"] = safety_review(result["quality"])
                row["proposal_metrics"] = proposal_metrics(proposal, result["quality"], result["scheduling"])
            rows.append(row)
            v2.write_json(output / f"result-{slot}.json", row)
            if ledger.stopped:
                break
    finally:
        v2.write_json(output / "summary.json", {"attempts_reserved": ledger.attempts, "group_counts": ledger.counts,
            "model_http_requests": sum(g.total for g in gates.values()), "automatic_retries": 0,
            "travel_provider_http": 0, "full_l01_runs": 0, "stopped": ledger.stopped,
            "groups": summarize_groups(rows), "historical_A_included": False,
            "results_written": len(rows), "elapsed_seconds": round(monotonic() - started, 2)})
    return rows


def execute(*, owner_authorized=False, reviewed_head=None, api_key=None):
    """Future entry point. No credentials are loaded and no CLI live mode is exposed."""
    if owner_authorized is not True or not reviewed_head or not api_key:
        raise PermissionError("separate_owner_authorization_required")
    frozen = verify_frozen()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if head != reviewed_head or subprocess.run(["git", "diff", "--quiet", "HEAD", "--"]).returncode:
        raise RuntimeError("reviewed_worktree_mismatch")
    return run_core(frozen, OUTPUT, api_key, None, authorization=_LIVE_AUTHORIZATION)


def preflight():
    import tempfile
    from .pa05e21_graph import network_fence
    from .pa05e4_preflight import synthetic_proposal
    frozen = verify_frozen()
    requests = []
    def respond(request):
        body = json.loads(request.content)
        requests.append({"model": body["model"], "endpoint": str(request.url),
            "timeout": request.extensions.get("timeout"), "messages_sha256": sp.digest(sp.canonical(body["messages"])),
            "temperature": body["temperature"], "max_tokens": body["max_tokens"], "thinking": body["thinking"],
            "response_format": body["response_format"], "tools": "tools" in body})
        return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
            "model": flash.MODEL, "choices": [{"index": 0, "message": {"role": "assistant",
            "content": json.dumps(synthetic_proposal(sp.frozen_input()))}, "finish_reason": "stop"}]})
    with network_fence() as blocked, tempfile.TemporaryDirectory() as tmp:
        rows = run_core(frozen, Path(tmp) / "mock", "offline-placeholder", httpx.MockTransport(respond))
    assert not blocked and len(rows) == len(requests) == CEILING
    assert [r["slot"] for r in rows] == list(ORDER)
    for slot, request in zip(ORDER, requests):
        assert request["messages_sha256"] == fingerprints(slot[0])["messages_sha256"]
    return {"evidence_type": "mock only", "mock_requests": len(requests), "external_connection_attempts": len(blocked),
        "execution_order": list(ORDER), "wire_requests": requests,
        "groups": summarize_groups(rows),
        "synthetic_scheduling_ready": sum(r["scheduling_ready"] for r in rows),
        "synthetic_provisional_drafts": sum(r.get("draft_first", {}).get("provisional_draft", False) for r in rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write-manifest", action="store_true")
    mode.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    if args.write_manifest:
        PREFLIGHT.mkdir(parents=True, exist_ok=True)
        with (PREFLIGHT / "candidate_manifest.json").open("x", encoding="utf8") as f:
            json.dump(manifest(), f, indent=2)
            f.write("\n")
    else:
        print(json.dumps(preflight(), indent=2))
