"""Isolated live evaluation. Provider execution requires separate Owner authorization."""

from dataclasses import dataclass, replace
from datetime import date, datetime
from urllib.parse import urlsplit

from app.agents.planner_agent import (
    AnonymousMemberPreference, HardConstraintSpec, LifecycleConfig, PlannerBudget,
    PlannerRequest, SoftPreferenceSummary, TripPlanningBrief, build_deepseek_chat_model,
)
from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
from app.agents.planner_agent.contracts import GoalRequirement
from app.agents.planner_agent.providers import DeepSeekFetchAdapter, DeepSeekSearchAdapter, GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter


def provider_catalog():
    """Load credential configuration only inside an authorized live path."""
    from app.agents.base import provider_catalog as load_catalog
    return load_catalog()


@dataclass(frozen=True)
class LiveCase:
    case_id: str
    destination: str
    start: date
    end: date
    currency: str
    budget_per_person: float
    profiles: tuple[tuple[str, ...], ...]
    required: tuple[str, ...]
    research: tuple[str, ...]
    acceptance: tuple[str, ...]
    dietary_tags: tuple[str, ...] = ()

    def brief(self) -> TripPlanningBrief:
        constraints = [HardConstraintSpec(
            constraint_id="budget", kind="budget_ceiling",
            params={"max_total_per_person": self.budget_per_person, "currency": self.currency},
            safe_summary="Respect the trip budget",
        )]
        if self.dietary_tags:
            constraints.append(HardConstraintSpec(
                constraint_id="diet", kind="dietary",
                params={"required_tags": list(self.dietary_tags)}, safe_summary="Respect dietary needs",
            ))
        return TripPlanningBrief(
            trip_id=f"live-{self.case_id}", trip_name=self.case_id, destination=self.destination,
            start_date=self.start, end_date=self.end, currency=self.currency,
            participant_count=len(self.profiles), hard_constraints=tuple(constraints),
            soft_preferences=SoftPreferenceSummary(interests=tuple(dict.fromkeys(
                interest for profile in self.profiles for interest in profile))),
            member_preferences=tuple(AnonymousMemberPreference(
                member_slot=f"slot-{i}", interests=profile,
            ) for i, profile in enumerate(self.profiles)),
        )


LIVE_CASES = (
    LiveCase("L01", "Chicago", date(2026, 12, 22), date(2026, 12, 23), "USD", 180,
             (("architecture", "museums"),), ("Art Institute of Chicago", "Chicago Architecture Center"),
             ("Verify opening hours, admission and routes for the applicable dates",),
             ("Distinct usable activities on both days", "Applicable cost and route evidence or explicit gaps")),
    LiveCase("L02", "New York", date(2027, 5, 11), date(2027, 5, 12), "USD", 200,
             (("art museums",), ("parks", "walking"), ("food markets",)),
             ("Respect per-person budget", "Include a vegetarian meal"),
             ("Find accessible alternatives across interests and verify hours and routes",),
             ("Evaluate each member's coverage", "Verify vegetarian meal and budget applicability"),
             ("vegetarian",)),
    LiveCase("L03", "Tokyo", date(2027, 6, 8), date(2027, 6, 8), "JPY", 9000,
             (("regional noodles", "small independent restaurants"),),
             ("Include a niche food stop within budget",),
             ("Resolve restaurant branch identity and verify menu prices and opening hours",),
             ("Correct branch and dated price evidence in JPY", "Unknown prices remain unknown")),
)


@dataclass(frozen=True)
class FactReview:
    """Independent reviewer record; missing evidence remains unverified."""
    entity: str
    source_url: str | None = None
    retrieved_at: datetime | None = None
    applicable_date: date | None = None
    opening_hours: str | None = None
    price: float | None = None
    currency: str | None = None
    audience: str | None = None
    route_evidence: str | None = None
    conflicting_sources: tuple[str, ...] = ()
    conflict_resolution: str | None = None
    unknown_fields: tuple[str, ...] = ()
    verdict: str = "unverified"

    def verification_status(self, *, date_required: date, fields: tuple[str, ...]) -> str:
        """Require independently reviewed, applicable evidence for each requested fact."""
        url = urlsplit(self.source_url or "")
        allowed = {"opening_hours", "price", "currency", "audience", "route_evidence"}
        if not set(fields) <= allowed:
            raise ValueError("Unsupported review field")
        if self.verdict == "rejected":
            return "rejected"
        if (self.verdict != "verified" or not self.entity.strip()
                or url.scheme not in {"https", "http"} or not url.hostname
                or self.retrieved_at is None or self.retrieved_at.tzinfo is None
                or self.applicable_date != date_required or self.unknown_fields
                or (self.conflicting_sources and not self.conflict_resolution)):
            return "unverified"
        if any(getattr(self, field) is None or getattr(self, field) == "" for field in fields):
            return "unverified"
        if "price" in fields and (self.price < 0 or not self.currency or not self.audience):
            return "unverified"
        return "verified"


def _geoapify_keys() -> tuple[str, str]:
    """Resolve place/geocoding and routing keys for isolated evaluation."""
    import os

    places = os.environ.get("GEOAPIFY_API_KEY0", "").strip()
    routing = os.environ.get("GEOAPIFY_API_KEY1", "").strip()
    if places or routing:
        if not places or not routing:
            raise RuntimeError("Both Geoapify evaluation keys are required")
        return places, routing
    shared = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not shared:
        raise RuntimeError("Geoapify evaluation configuration required")
    return shared, shared


def _geoapify_live_keys() -> tuple[str, str, str | None]:
    """Use key 1 for places, key 2 for routing, and key 0 for failover."""
    import os

    keys = tuple(os.environ.get(f"GEOAPIFY_API_KEY{i}", "").strip() for i in range(3))
    if keys[2]:
        if not all(keys) or len(set(keys)) != 3:
            raise RuntimeError("Three distinct Geoapify evaluation keys are required")
        return keys[1], keys[2], keys[0]
    places, routing = _geoapify_keys()
    return places, routing, None


class _GeoapifyFailover:
    """Evaluation-only fallback on explicit authentication or rate-limit errors."""

    def __init__(self, primary, backup, counts, service):
        self.primary, self.backup = primary, backup
        self.counts, self.service = counts, service
        self.provider_name = primary.provider_name

    def _fallback(self):
        self.counts[self.service] = self.counts.get(self.service, 0) + 1

    async def _async(self, method, **kwargs):
        from app.agents.planner_agent.providers import ProviderAuthError, ProviderRateLimitError
        try:
            return await getattr(self.primary, method)(**kwargs)
        except (ProviderAuthError, ProviderRateLimitError):
            self._fallback()
            return await getattr(self.backup, method)(**kwargs)

    def _sync(self, method, **kwargs):
        from app.agents.planner_agent.providers import ProviderAuthError, ProviderRateLimitError
        try:
            return getattr(self.primary, method)(**kwargs)
        except (ProviderAuthError, ProviderRateLimitError):
            self._fallback()
            return getattr(self.backup, method)(**kwargs)

    def _exact(self, method, **kwargs):
        from app.agents.planner_agent.providers import ProviderUnavailableError
        lookup = getattr(self.primary, method, None)
        if not callable(lookup):
            raise ProviderUnavailableError(self.provider_name, "exact_lookup_unsupported",
                "Primary provider does not support exact lookup.")
        # Exact lookup never rotates keys or falls back after an error.
        return lookup(**kwargs)

    def lookup_exact(self, **kwargs):
        return self._exact("lookup_exact", **kwargs)

    async def alookup_exact(self, **kwargs):
        return await self._exact("alookup_exact", **kwargs)

    async def asearch_places(self, **kwargs):
        return await self._async("asearch_places", **kwargs)

    async def aget_place_details(self, **kwargs):
        return await self._async("aget_place_details", **kwargs)

    async def aget_route(self, **kwargs):
        return await self._async("aget_route", **kwargs)

    def search_places(self, **kwargs):
        return self._sync("search_places", **kwargs)

    def get_place_details(self, **kwargs):
        return self._sync("get_place_details", **kwargs)

    def get_route(self, **kwargs):
        return self._sync("get_route", **kwargs)


def compose_live(case_id: str, *, owner_authorized: bool = False, frozen_exact: bool = False) -> dict:
    """Construct isolated dependencies only. Does not invoke a model or provider."""
    if not owner_authorized:
        raise PermissionError("Live evaluation requires separate Owner authorization")
    from app.agents.base import APPROVED_DEEPSEEK_MODELS
    case = next((case for case in LIVE_CASES if case.case_id == case_id), None)
    if case is None:
        raise ValueError("Unknown synthetic live case")
    config = provider_catalog()["deepseek"]
    if frozen_exact:
        import os
        places_key, routing_key = (os.environ.get(f"GEOAPIFY_API_KEY{i}", "").strip() for i in (1, 2))
        if not places_key or not routing_key or places_key == routing_key:
            raise RuntimeError("Distinct KEY1 and KEY2 are required")
        backup_key = None
    else:
        places_key, routing_key, backup_key = _geoapify_live_keys()
    if (not config.api_key or config.model not in APPROVED_DEEPSEEK_MODELS
            or (config.base_url or "").rstrip("/") != "https://api.deepseek.com"):
        raise RuntimeError("Approved DeepSeek and Geoapify configuration required")
    brief = case.brief()
    counts = {}
    places = GeoapifyPlacesAdapter(api_key=places_key)
    routing = GeoapifyRoutingAdapter(api_key=routing_key)
    if backup_key:
        places = _GeoapifyFailover(places, GeoapifyPlacesAdapter(api_key=backup_key), counts, "places")
        routing = _GeoapifyFailover(routing, GeoapifyRoutingAdapter(api_key=backup_key), counts, "routing")
    return dict(
        model=build_deepseek_chat_model(api_key=config.api_key, model_name=config.model,
            base_url=config.base_url, temperature=0.2, max_output_tokens=2048, thinking_mode="disabled"),
        trip_reader=InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"eval-member-1"}}),
        place_reader=InMemoryPlaceEvidenceReader({}),
        web_search_providers=(DeepSeekSearchAdapter(api_key=config.api_key),),
        web_extract_providers=(DeepSeekFetchAdapter(api_key=config.api_key),),
        geo_provider=places,
        routing_provider=routing,
        protected_secrets=tuple(dict.fromkeys(k for k in (config.api_key, places_key, routing_key, backup_key) if k)),
        _geoapify_failover_counts=counts,
    )


def live_run_budget() -> PlannerBudget:
    budget = PlannerBudget()
    return replace(budget, research=replace(budget.research, max_retries=0),
                   lifecycle=LifecycleConfig(overall_deadline_seconds=120))


def live_request(case_id: str) -> PlannerRequest:
    case = next((case for case in LIVE_CASES if case.case_id == case_id), None)
    if case is None:
        raise ValueError("Unknown synthetic live case")
    brief = case.brief()
    if case_id == "L01":
        # Structured caller requirements avoid relying on the goal parser.
        requirements = tuple(GoalRequirement("activity", name) for name in case.required)
        requirements += tuple(GoalRequirement("fact", name, fact_type, audience="adult" if fact_type == "price" else None)
                              for name in case.required for fact_type in ("opening_hours", "price"))
        # These are public caller requirements, not independently reviewed facts.
        # Keep the wording outside the goal parser's command grammar so the
        # structured requirements remain the single completion checks.
        goal = (f"Plan a two-day {case.destination} architecture and museum trip within the stated budget. "
                f"The locations to include are {' and '.join(case.required)}. "
                "For each location, evidence needed includes opening hours and adult admission price.")
    else:
        requirements = ()
        goal = "; ".join((*case.required, *case.research))
    return PlannerRequest(
        trip_id=brief.trip_id, actor_membership_id="eval-member-1",
        goal=goal, budget=live_run_budget(), requirements=requirements,
        public_requirements=requirements,
    )


def live_dry_run() -> dict:
    """Inspect the proposed limits without credentials or network access."""
    from dataclasses import asdict
    plan = {
        "case_ids": ["L01"],
        "model": "deepseek-v4-flash",
        "endpoint": "https://api.deepseek.com",
        "thinking": "disabled",
        "temperature": 0.2,
        "max_output_tokens": 2048,
        "case_dates": [LIVE_CASES[0].start.isoformat(), LIVE_CASES[0].end.isoformat()],
        "model_visible_goal": live_request("L01").goal,
        "caller_requirements": [asdict(r) for r in live_request("L01").requirements],
        "per_case_budget": asdict(live_run_budget()),
        "maximum_cases": 1,
        "maximum_main_attempts": live_run_budget().max_model_calls,
        "maximum_summary_attempts": live_run_budget().max_summary_model_calls,
        "maximum_research_requests": sum((
            live_run_budget().research.max_web_searches, live_run_budget().research.max_web_extractions,
            live_run_budget().research.max_place_queries, live_run_budget().research.max_route_queries,
        )),
        "provider_limits": {
            "deepseek_search": live_run_budget().research.max_web_searches,
            "deepseek_fetch": live_run_budget().research.max_web_extractions,
            "geoapify_places_and_details": live_run_budget().research.max_place_queries,
            "geoapify_routing": live_run_budget().research.max_route_queries,
        },
        "execution_enabled": False,
        "fact_verification": "independent review required",
    }
    import hashlib, json
    plan["configuration_fingerprint"] = hashlib.sha256(
        json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return plan


def evaluate_live_reviews(requirements, reviews: tuple[FactReview, ...]) -> tuple[dict, ...]:
    """Evaluate manually reviewed evidence. Missing or ambiguous reviews stay unverified."""
    results = []
    for requirement in requirements:
        entity = requirement["entity"]
        day = date.fromisoformat(requirement["date"])
        matches = [r for r in reviews if r.entity.strip().casefold() == entity.strip().casefold()
                   and r.applicable_date == day]
        status = (matches[0].verification_status(date_required=day, fields=tuple(requirement["fields"]))
                  if len(matches) == 1 else "unverified")
        if status == "verified":
            for field, claimed in (requirement.get("claimed_values") or {}).items():
                if claimed is not None and getattr(matches[0], field, None) != claimed:
                    status = "claim_mismatch"
        results.append(dict(requirement, status=status))
    return tuple(results)


def _review_requirements(saved_result: dict) -> list[dict]:
    """List evidence to review for the actual draft. No provider claims are assumed true."""
    requirements = []
    for day in (saved_result.get("draft_itinerary") or {}).get("days", []):
        for activity in day["activities"]:
            requirements.append({"entity": activity["place_name"], "date": day["day_date"],
                "fields": ["opening_hours", "price", "currency", "audience"],
                "scheduled_start_hour": activity["start_hour"], "duration_min": activity["duration_min"],
                "claimed_values": {"price": activity["price_per_person"],
                    "currency": activity.get("cost_currency") or saved_result["draft_itinerary"]["currency"]}})
        for origin, destination in zip(day["activities"], day["activities"][1:]):
            requirements.append({"entity": f"{origin['place_id']} -> {destination['place_id']}",
                                 "date": day["day_date"], "fields": ["route_evidence"]})
    return requirements


def _model_cost_estimate(events) -> dict | None:
    from .runner import DEEPSEEK_FLASH_PRICING_USD_PER_1M
    if any(e["event_type"] in {"model_attempt_failed", "summary_attempt_failed"} for e in events):
        return None
    usage = [e["payload"] for e in events
             if e["event_type"] in {"model_attempt_finished", "summary_attempt_finished"}]
    keys = ("reported_cache_hit_tokens", "reported_cache_miss_tokens", "reported_output_tokens")
    if not usage or any(type(u.get(k)) is not int for u in usage for k in keys):
        return None
    hit, miss, output = (sum(u[k] for u in usage) for k in keys)
    return {name + "_usd": round((hit * rate["cache_hit_input"] + miss * rate["cache_miss_input"]
                                  + output * rate["output"]) / 1_000_000, 9)
            for name, rate in DEEPSEEK_FLASH_PRICING_USD_PER_1M.items()}


async def run_live_evaluation(*, output_dir, owner_authorized: bool = False, case_id: str = "L01"):
    """Run one isolated live case after separate Owner authorization. Never retries a case."""
    import asyncio
    import json
    from pathlib import Path
    from zoneinfo import ZoneInfo
    from app.agents.planner_agent import EvaluationObserver, run_planner_agent_async
    from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
    from .checkpoint import CheckpointStore, atomic_json, atomic_text
    from .runner import _git_info, _runtime_source_sha256

    if owner_authorized is not True:
        raise PermissionError("Live evaluation requires separate Owner authorization")
    if case_id != "L01":
        raise ValueError("Only L01 is enabled for the initial live evaluation")
    case = LIVE_CASES[0]
    if datetime.now(ZoneInfo("America/Chicago")).date() > case.start:
        raise ValueError("L01 travel dates have passed; freeze a new reviewed configuration first")
    if provider_catalog()["deepseek"].model != "deepseek-v4-flash":
        raise ValueError("Live evaluation requires the reviewed DeepSeek model configuration")
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Live evaluation requires a new report directory")
    composition = compose_live(case_id, owner_authorized=True)
    failover_counts = composition.pop("_geoapify_failover_counts", {})
    plan = live_dry_run()
    sha, dirty = _git_info()
    runtime_hash = _runtime_source_sha256()
    store = CheckpointStore(output_dir)
    observer = EvaluationObserver()
    http_events = []
    try:
        with capture_http_diagnostics() as http_events:
            result = await run_planner_agent_async(
                live_request(case_id), **composition, observer=observer)
        atomic_json(store.root / "http_diagnostics.json", http_events)
        events = [e.to_dict() for e in observer.events]
        store.save(1, case_id=case_id, config_id="live_l01", trial=1,
                   run_result=result, observer=observer, events=events, runtime_sha=sha,
                   dirty_worktree=dirty, runtime_source_hash=runtime_hash,
                   fingerprint=plan["configuration_fingerprint"],
                   canaries=composition["protected_secrets"], outbound_leaks=())
        saved = json.loads((store.cases / "case-0001.json").read_text(encoding="utf-8"))
        projected = saved["runtime_result"]
        metrics = projected.get("metrics") or {}
        review = _review_requirements(projected)
        summary = {"status": "REVIEW_PENDING", "runtime_status": projected["status"],
                   "runtime_validation_valid": projected["validation"]["is_valid"],
                   "metrics": metrics, "review_requirements": review,
                   "independent_reviews": list(evaluate_live_reviews(review, ())),
                   "estimated_model_cost_usd": _model_cost_estimate(saved["events"]),
                   "provider_billing_usd": None, "independent_quality": "unknown"}
        manifest = {"status": "REVIEW_PENDING", "case_id": case_id, "git_sha": sha,
                    "dirty_worktree": dirty, "runtime_source_sha256": saved["runtime_source_sha256"],
                    "configuration_fingerprint": plan["configuration_fingerprint"],
                    "configuration": plan, "model_metadata": saved["model_metadata"],
                    "provider_billing_usd": None, "execution_authorized": True,
                    "geoapify_failover_counts": failover_counts}
        atomic_json(store.root / "summary.json", summary)
        atomic_text(store.root / "cases.jsonl", json.dumps({"case_id": case_id,
            "runtime_status": projected["status"], "independent_quality": "unknown"}) + "\n")
        atomic_text(store.root / "traces.jsonl", json.dumps({"case_id": case_id,
            "events": saved["events"]}, ensure_ascii=False) + "\n")
        atomic_text(store.root / "failure_analysis.md",
                    "# L01 live evaluation\n\nIndependent source review is pending. "
                    "Runtime validation alone does not establish factual accuracy or billing.\n")
        atomic_json(store.root / "manifest.json", manifest)
        store.state("REVIEW_PENDING", checkpoint="checkpoints/case-0001.json")
        return summary
    except (Exception, asyncio.CancelledError) as exc:
        atomic_json(store.root / "http_diagnostics.json", http_events)
        if observer.events and not (store.cases / "case-0001.json").exists():
            store.save_partial(case_id=case_id, observer=observer, canaries=composition["protected_secrets"],
                runtime_sha=sha, runtime_source_hash=runtime_hash, fingerprint=plan["configuration_fingerprint"])
        store.state("INFRASTRUCTURE_ERROR", error_type=type(exc).__name__,
                    checkpoint_present=any(store.cases.glob("case-*.json")),
                    usage_complete=False)
        raise


if __name__ == "__main__":
    import json
    print(json.dumps(live_dry_run(), indent=2))
