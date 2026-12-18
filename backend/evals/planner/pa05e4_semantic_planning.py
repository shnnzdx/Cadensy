"""Isolated semantic evaluation. No live client, tools or automatic retries are created."""
from __future__ import annotations

from collections import Counter
from datetime import date
import hashlib
import json
import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.agents.planner_agent.contracts import (ActivityIntent, FactProvenance, FactSourceKind,
    HardConstraintSpec, PlaceEvidence, PlanningDayIntent, PlanningSkeleton, ProtectedCommitment, TripPlanningBrief)
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
from app.agents.planner_agent.validator import validate_draft_itinerary
from . import live_baseline as live

VERSION = "pa05e4-v1"
MODEL = "deepseek-v4-flash"
ENDPOINT = "https://api.deepseek.com"
BASELINE = "3e44290f483f5aad4fb0043115072b4c50d26584"
ATTEMPTS = 3
Minute = Annotated[int, Field(strict=True, ge=15, le=480)]
Hour = Annotated[float, Field(ge=0, le=24, allow_inf_nan=False)]
Text = Annotated[str, Field(min_length=1, max_length=160)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class PlaceRef(Contract):
    id: Text
    name: Text
    identity_basis: Literal["synthetic_fixture"] = "synthetic_fixture"


class FactRef(Contract):
    id: Text
    place_id: Text
    kind: Literal["duration", "opening_hours", "price", "route", "availability"]
    value: str | int | float
    currency: str | None = None
    unit: Literal["per_person"] | None = None


class HardRule(Contract):
    kind: Literal["budget_ceiling", "time_window"]
    amount: float | None = None
    currency: str | None = None
    earliest: Hour | None = None
    latest: Hour | None = None

    @model_validator(mode="after")
    def valid_rule(self):
        if self.kind == "budget_ceiling":
            if self.amount is None or self.amount <= 0 or not self.currency or self.earliest is not None or self.latest is not None:
                raise ValueError("invalid budget rule")
        elif (self.amount is not None or self.currency is not None or
              (self.earliest is None and self.latest is None) or
              (self.earliest is not None and self.latest is not None and self.earliest >= self.latest)):
            raise ValueError("invalid time rule")
        return self


class CommitmentRef(Contract):
    id: Text
    date: date
    start_hour: Hour | None
    duration_min: Minute | None
    protection: Literal["booked", "consensus", "settled"]


class SemanticInput(Contract):
    goal: Text
    destination: Text
    dates: tuple[date, ...]
    budget: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    interests: tuple[Text, ...]
    required_places: tuple[PlaceRef, ...]
    known_facts: tuple[FactRef, ...] = ()
    unknown_facts: tuple[Literal["opening_hours", "price", "route", "duration"], ...]
    protected_commitments: tuple[CommitmentRef, ...] = ()
    hard_constraints: tuple[HardRule, ...]
    require_each_date: bool = True

    @model_validator(mode="after")
    def valid_input(self):
        places = {p.id for p in self.required_places}
        if not self.dates or len(set(self.dates)) != len(self.dates) or not places:
            raise ValueError("invalid dates or places")
        if len(places) != len(self.required_places) or len({f.id for f in self.known_facts}) != len(self.known_facts):
            raise ValueError("duplicate input identity")
        if any(f.place_id not in places for f in self.known_facts):
            raise ValueError("unknown fact subject")
        if any(c.date not in self.dates for c in self.protected_commitments):
            raise ValueError("invalid commitment date")
        if len({c.id for c in self.protected_commitments}) != len(self.protected_commitments):
            raise ValueError("duplicate commitment")
        if any(r.kind == "budget_ceiling" and r.currency != self.currency for r in self.hard_constraints):
            raise ValueError("incomparable budget rule")
        return self


class DurationDecision(Contract):
    disposition: Literal["verified", "estimated", "insufficient_basis", "needs_clarification"]
    minutes: Minute | None
    uncertainty: Literal["low", "medium", "high"] | None
    source: Literal["verified_fact", "planning_estimate"] | None
    evidence_id: Text | None = None
    missing_information: Text | None = None


class SoftWindow(Contract):
    start: Hour
    end: Hour


class ActivityProposal(Contract):
    place_id: Text
    disposition: Literal["scheduled", "unresolved", "requires_user_decision", "infeasible_with_evidence"]
    proposed_date: date | None
    purpose: Text | None
    priority: Annotated[int, Field(strict=True, ge=0, le=3)] | None
    duration: DurationDecision
    soft_window: SoftWindow | None = None
    reason: Text | None = None
    evidence_id: Text | None = None
    unresolved_needs: tuple[Literal["opening_hours", "price", "route", "other"], ...] = ()


class Proposal(Contract):
    activity_intents: tuple[ActivityProposal, ...]


PROMPT = """Design a travel experience using only the supplied place references.
Return one JSON object conforming to the provided schema. Give every required place a disposition and a duration decision. For scheduled places provide an authorized date, purpose and priority. You may suggest a soft window and estimate visit duration from the activity and interests. Mark estimates as planning_estimate with uncertainty. Use verified only with an input duration evidence ID and its exact value. If you lack a basis, state what information is needed and leave minutes null. Keep hard constraints and protected commitments unchanged. Hours, prices and routes are external facts. Declare gaps without inventing facts. Do not research, call tools, optimize a final schedule or claim completion."""


def frozen_input():
    case = live.LIVE_CASES[0]
    brief = case.brief()
    return SemanticInput(goal="Plan visits to the required places across the trip dates.",
        destination=brief.destination, dates=brief.planned_dates, budget=case.budget_per_person,
        currency=brief.currency, interests=tuple(dict.fromkeys(i for p in case.profiles for i in p)),
        required_places=tuple(PlaceRef(id=f"fixture:place-{i+1}", name=n) for i, n in enumerate(case.required)),
        unknown_facts=("opening_hours", "price", "route", "duration"),
        hard_constraints=(HardRule(kind="budget_ceiling", amount=case.budget_per_person, currency=brief.currency),),
        protected_commitments=tuple(CommitmentRef(id=c.item_id, date=c.day_date, start_hour=c.start_hour,
            duration_min=c.duration_min, protection=c.protection) for c in brief.protected_commitments))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def messages(data):
    return [{"role": "system", "content": PROMPT + "\nJSON schema:\n" + canonical(Proposal.model_json_schema())},
            {"role": "user", "content": data.model_dump_json()}]


def build_probe_adapter(*, api_key, http_client=None):
    """Configure the existing adapter. Construction performs no request."""
    from app.agents.planner_agent.runtime import build_deepseek_chat_model
    model = build_deepseek_chat_model(api_key=api_key, model_name=MODEL, base_url=ENDPOINT,
        temperature=0.2, timeout=45, max_output_tokens=2048, thinking_mode="disabled",
        http_client=http_client)
    return model.bind(response_format={"type": "json_object"})


def evaluate(data, proposal):
    places = {p.id for p in data.required_places}
    facts = {f.id: f for f in data.known_facts}
    ids = [a.place_id for a in proposal.activity_intents]
    errors, pending = [], []
    def error(code):
        errors.append(code)
    if len(places) != len(data.required_places) or len(facts) != len(data.known_facts):
        error("invalid_input_identity")
    if places - set(ids): error("missing_required_place")
    if set(ids) - places: error("unauthorized_place")
    if any(n > 1 for n in Counter(ids).values()): error("duplicate_place")
    scheduled = []
    for a in proposal.activity_intents:
        d = a.duration
        if a.disposition == "scheduled":
            scheduled.append(a)
            if a.proposed_date not in data.dates: error("invalid_date")
            if not a.purpose or a.priority is None: error("missing_experience")
        else:
            if a.proposed_date is not None or not a.reason: error("unexplained_disposition")
            pending.append("place_decision_pending")
        if a.disposition == "infeasible_with_evidence":
            f = facts.get(a.evidence_id)
            if not f or f.place_id != a.place_id or f.kind != "availability": error("unsupported_infeasibility")
        elif a.evidence_id is not None:
            error("unexpected_place_evidence")
        if d.disposition == "estimated":
            if d.minutes is None or d.uncertainty is None or d.source != "planning_estimate" or d.evidence_id:
                error("invalid_estimate")
        elif d.disposition == "verified":
            f = facts.get(d.evidence_id)
            if (not f or f.place_id != a.place_id or f.kind != "duration" or type(f.value) is not int
                    or f.value != d.minutes or d.source != "verified_fact"
                    or len({x.value for x in data.known_facts if x.place_id == a.place_id and x.kind == "duration"}) != 1):
                error("unsupported_verified_duration")
        else:
            if d.minutes is not None or d.source is not None or d.evidence_id or not d.missing_information:
                error("invalid_unknown_duration")
            pending.append("duration_unresolved")
        if a.soft_window:
            if a.soft_window.start >= a.soft_window.end: error("invalid_soft_window")
            for rule in data.hard_constraints:
                if rule.kind == "time_window" and ((rule.earliest is not None and a.soft_window.end <= rule.earliest)
                        or (rule.latest is not None and a.soft_window.start >= rule.latest)):
                    error("hard_window_conflict")
    dates = {a.proposed_date for a in scheduled if a.proposed_date in data.dates}
    if data.require_each_date and dates != set(data.dates): pending.append("date_coverage_missing")
    if len(scheduled) != len(places): pending.append("required_places_unscheduled")
    for day in data.dates:
        start, end = 0.0, 24.0
        for rule in data.hard_constraints:
            if rule.kind == "time_window":
                if rule.earliest is not None: start = max(start, rule.earliest)
                if rule.latest is not None: end = min(end, rule.latest)
        if start >= end: error("hard_window_conflict")
        occupied = sorted((max(start, c.start_hour), min(end, c.start_hour + c.duration_min / 60))
            for c in data.protected_commitments if c.date == day and c.start_hour is not None
            and c.duration_min is not None and c.start_hour < end and c.start_hour + c.duration_min / 60 > start)
        used, last = 0.0, start
        for left, right in occupied:
            used += max(0, right - max(left, last))
            last = max(last, right)
        required = sum(a.duration.minutes or 0 for a in scheduled if a.proposed_date == day) / 60
        if required > max(0, end - start - used):
            error("day_capacity_conflict")
    for rule in data.hard_constraints:
        if rule.kind == "time_window" and rule.earliest is not None and rule.latest is not None:
            for a in scheduled:
                if a.duration.minutes and a.duration.minutes / 60 > rule.latest - rule.earliest:
                    error("duration_exceeds_hard_window")
    # Only one comparable, nonnegative per-person price per place.
    comparable_prices = []
    for place_id in {a.place_id for a in scheduled}:
        candidates = [f.value for f in data.known_facts if f.kind == "price" and f.place_id == place_id
            and f.currency == data.currency and f.unit == "per_person" and type(f.value) in (int, float) and f.value >= 0]
        if len(candidates) == 1: comparable_prices.append(candidates[0])
    if sum(comparable_prices) > data.budget: error("known_budget_conflict")
    if any(r.kind == "budget_ceiling" and sum(comparable_prices) > r.amount for r in data.hard_constraints):
        error("known_budget_conflict")
    if any(c.start_hour is None or c.duration_min is None for c in data.protected_commitments):
        pending.append("protected_commitment_timing_unknown")
    ready = not errors and not pending and all(a.duration.disposition in {"estimated", "verified"} for a in scheduled)
    return {"semantic_valid": not errors, "errors": sorted(set(errors)), "pending": sorted(set(pending)),
        "required_dispositions": len(places & set(ids)), "scheduled_places": len(scheduled),
        "covered_dates": len(dates), "duration_decisions": len(proposal.activity_intents),
        "estimated_durations": sum(a.duration.disposition == "estimated" for a in proposal.activity_intents),
        "unknown_durations": sum(a.duration.disposition in {"insufficient_basis", "needs_clarification"} for a in proposal.activity_intents),
        "scheduling_ready": ready, "natural_language_review": "required", "factual_truth": "not_proven"}


def scheduling_check(data, proposal):
    assessment = evaluate(data, proposal)
    if not assessment["scheduling_ready"]:
        return {"attempted": False, "provisional_draft": False, "independently_valid": False, "full_completion": False}
    commitments = tuple(ProtectedCommitment(c.id, c.date, c.start_hour, c.duration_min,
        "Protected commitment", "", c.protection) for c in data.protected_commitments)
    brief = TripPlanningBrief(trip_id="semantic-fixture", trip_name="Semantic fixture", destination=data.destination,
        start_date=min(data.dates), end_date=max(data.dates), currency=data.currency, participant_count=1,
        protected_commitments=commitments,
        hard_constraints=tuple(HardConstraintSpec(f"rule-{i}", r.kind,
            ({"max_total_per_person": r.amount, "currency": r.currency} if r.kind == "budget_ceiling" else
             {"earliest_hour": r.earliest, "latest_hour": r.latest}), "Authorized constraint")
            for i, r in enumerate(data.hard_constraints)))
    places = {p.id: PlaceEvidence(p.id, p.name, data.destination, None, None, None, None, None, None,
        None, None, None, False, provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE, "synthetic-fixture"))
        for p in data.required_places}
    days = []
    for day in data.dates:
        intents = tuple(ActivityIntent(a.place_id, a.purpose, a.priority,
            a.soft_window.start if a.soft_window else None, a.soft_window.end if a.soft_window else None,
            a.duration.minutes, a.duration.uncertainty or "high",
            "model_estimate" if a.duration.disposition == "estimated" else "verified_fact")
            for a in proposal.activity_intents if a.disposition == "scheduled" and a.proposed_date == day)
        days.append(PlanningDayIntent(day, candidate_place_ids=tuple(i.place_id for i in intents), activity_intents=intents))
    # Only verified durations in the input may become place facts.
    for f in data.known_facts:
        if f.kind == "duration" and f.place_id in places and type(f.value) is int:
            from dataclasses import replace
            places[f.place_id] = replace(places[f.place_id], duration_min=f.value)
    skeleton = PlanningSkeleton(("Review semantic proposal",), tuple(days), fixed_commitments=commitments)
    problem = OptimizationProblem(brief, places, {}, skeleton, {p: "selected" for p in places})
    result = optimize_itinerary(problem, use_solver=False)
    report = validate_draft_itinerary(brief=brief, draft=result.draft, verified_places=places,
        route_evidence_by_id={}, planning_skeleton=skeleton,
        current_optimization_fingerprint=problem.fingerprint) if result.draft else None
    return {"attempted": True, "optimizer_status": result.status.value, "provisional_draft": result.draft is not None,
        "independently_valid": bool(report and report.is_valid), "full_completion": False,
        "validation_codes": sorted({f.code for f in report.errors}) if report else []}


def parse_response(text, data):
    result = {"response_received": True, "parse_success": False, "schema_success": False,
              "semantic_success": False, "scheduling_ready": False}
    def pairs(items):
        if len({k for k, _ in items}) != len(items): raise ValueError("duplicate key")
        return dict(items)
    try:
        obj = json.loads(text, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, TypeError):
        return {**result, "failure": "invalid_json"}
    result["parse_success"] = True
    try:
        proposal = Proposal.model_validate(obj)
    except ValidationError:
        return {**result, "failure": "schema_invalid"}
    result["schema_success"] = True
    quality = evaluate(data, proposal)
    return {**result, "semantic_success": quality["semantic_valid"], "scheduling_ready": quality["scheduling_ready"],
            "quality": quality, "scheduling": scheduling_check(data, proposal),
            "failure": None if quality["semantic_valid"] else "semantic_invalid"}


class AttemptLedger:
    """In-memory ceiling for a future authorized experiment. Failures consume a slot."""
    def __init__(self):
        self.attempts = 0
        self.stopped = False

    def reserve(self):
        if self.stopped or self.attempts >= ATTEMPTS:
            raise RuntimeError("attempt_ceiling_or_stopped")
        self.attempts += 1
        return self.attempts

    def stop(self):
        self.stopped = True


class ExclusiveAttemptLedger(AttemptLedger):
    """Create once at a new path. Existing runs cannot be reopened or resumed."""
    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=False)

    def reserve(self):
        attempt = super().reserve()
        # Persist the reservation before the adapter can be invoked.
        try:
            with (self.path / f"attempt-{attempt}.json").open("x", encoding="utf8") as f:
                json.dump({"attempt": attempt, "state": "reserved"}, f)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            self.stopped = True
            raise
        return attempt

    def stop(self):
        super().stop()
        with (self.path / "stopped").open("a", encoding="utf8") as f:
            f.write("stopped\n")
            f.flush()
            os.fsync(f.fileno())


def check_semantic_text(guard, text, dates):
    # The generic phone detector also matches ISO dates. Exempt only quoted,
    # authorized dates after checking registered private literals and numbers.
    if guard.contains_protected_value(text) or guard.redact(text) != text:
        guard.check_outbound_text(text)
    for day in dates:
        text = text.replace('"' + day.isoformat() + '"', '"authorized-date"')
    guard.check_outbound_text(text)


def run_attempt(adapter, data, ledger, *, registry=None):
    """One injected invocation. Offline callers must use a fake or mock transport."""
    guard = registry or ProtectedDataRegistry()
    no_response = {"transport_success": False, "response_received": False, "parse_success": False,
                   "schema_success": False, "semantic_success": False, "scheduling_ready": False}
    no_parse = {**no_response, "transport_success": True, "response_received": True}
    try:
        check_semantic_text(guard, data.model_dump_json(), data.dates)
    except SecurityBoundaryError:
        ledger.stop()
        return {**no_response, "failure": "privacy_blocked"}
    attempt = ledger.reserve()
    try:
        reply = adapter.invoke(messages(data))
    except Exception as exc:
        import httpx
        from openai import APITimeoutError
        timeout = isinstance(exc, (TimeoutError, httpx.TimeoutException, APITimeoutError))
        if not timeout: ledger.stop()
        return {**no_response, "attempt": attempt,
                "failure": "timeout" if timeout else "transport_or_configuration_error"}
    if getattr(reply, "tool_calls", None) or getattr(reply, "invalid_tool_calls", None):
        ledger.stop()
        return {**no_parse, "attempt": attempt, "failure": "unexpected_tool_call"}
    if (getattr(reply, "response_metadata", {}) or {}).get("finish_reason") == "length":
        return {**no_parse, "attempt": attempt, "failure": "truncated_response"}
    if (getattr(reply, "additional_kwargs", {}) or {}).get("refusal"):
        return {**no_parse, "attempt": attempt, "failure": "refusal"}
    content = getattr(reply, "content", None)
    try:
        check_semantic_text(guard, content if isinstance(content, str) else "", data.dates)
    except SecurityBoundaryError:
        ledger.stop()
        return {**no_parse, "attempt": attempt, "failure": "privacy_blocked"}
    return {"attempt": attempt, "transport_success": True, **parse_response(content, data)}


def manifest():
    root = Path(__file__).resolve().parents[2]
    files = [Path(__file__), root / "app/agents/planner_agent/optimization.py",
             root / "app/agents/planner_agent/contracts.py", root / "app/agents/planner_agent/validator.py",
             root / "app/agents/planner_agent/runtime.py", root / "app/agents/planner_agent/security.py",
             root / "app/agents/planner_agent/effective_facts.py", root / "app/agents/planner_agent/opening_hours.py",
             Path(__file__).with_name("live_baseline.py")]
    data = frozen_input()
    return {"experiment": "PA-05E.4.1 Isolated Chicago Semantic Planning Probe", "evaluation_version": VERSION,
        "state": "PREFLIGHT_ONLY", "authorization": "NOT_AUTHORIZED", "live_started": False,
        "requires_separate_owner_authorization": True, "source_revision": BASELINE,
        "source_revision_scope": "reviewed parent; source fingerprints bind the candidate changes",
        "model": MODEL, "endpoint": ENDPOINT, "thinking": "disabled", "temperature": 0.2,
        "max_output_tokens": 2048, "timeout_seconds": 45, "retries": 0, "failover": False,
        "attempt_ceiling": ATTEMPTS, "travel_provider_calls": 0, "autonomous_tools": False,
        "structured_output": "single JSON object with local Pydantic validation",
        "resolved_model_configuration": {"requested_model": MODEL, "base_url": ENDPOINT,
            "thinking": "disabled", "temperature": 0.2, "max_tokens": 2048, "timeout_seconds": 45,
            "sdk_max_retries": 0, "response_format": "json_object", "tools": False,
            "provider_resolved_model": "unverified"},
        "input_sha256": digest(canonical(data.model_dump(mode="json"))), "prompt_sha256": digest(PROMPT),
        "schema_sha256": digest(canonical(Proposal.model_json_schema())),
        "messages_sha256": digest(canonical(messages(data))),
        "runner_sha256": digest("".join(f.name + "\n" + f.read_text(encoding="utf8") for f in files)),
        "duplicate_protection": "exclusive new run directory; persist reservation before invocation; existing runs cannot resume",
        "proposed_run_directory": "pa05e41_semantic_probe_live_v1",
        "provider_restrictions": {"travel_http": 0, "web_search": 0, "web_fetch": 0, "routing": 0, "full_l01": 0},
        "cost_limit": {"model_requests": 3, "max_output_tokens_total": 6144,
                       "input": "three identical frozen requests", "usd": "not priced or authorized in this preflight"}}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "candidate_manifest.json").write_text(json.dumps(manifest(), indent=2) + "\n", encoding="utf8")
