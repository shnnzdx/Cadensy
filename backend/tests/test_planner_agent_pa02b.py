"""PA-02B acceptance tests: Effective Facts, Semantic Verification, Opening Hours, Routing, Cost Intervals, and Repair."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent import (
    AdaptiveResearchRouter,
    ConstraintEvaluationStatus,
    CostEstimate,
    CostKind,
    CostScope,
    DeepSeekFetchAdapter,
    DeepSeekSearchAdapter,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    EvidenceStatus,
    EvidenceStore,
    FactProvenance,
    FactSourceKind,
    GeoapifyRoutingAdapter,
    HardConstraintSpec,
    InMemoryPlaceEvidenceReader,
    InMemoryTripFactsReader,
    OpeningHoursStatus,
    PlaceEvidence,
    PlannedLeg,
    PlannerOutcomeStatus,
    PlannerRequest,
    PricingUnit,
    ProtectedDataRegistry,
    ResearchBudget,
    RouteEvidence,
    TransportMode,
    TripPlanningBrief,
    VerificationLevel,
    aggregate_cost_intervals,
    evaluate_interval_budget_ceiling,
    evaluate_opening_hours,
    resolve_effective_activity_facts,
    run_planner_agent,
    validate_draft_itinerary,
)


def _kyoto_unknown_price_places() -> tuple[PlaceEvidence, ...]:
    prov = FactProvenance(
        source=FactSourceKind.GEOAPIFY_PLACES,
        source_ref="geoapify:kyoto",
        verified=True,
    )
    return (
        PlaceEvidence(
            place_id="geoapify:museum-1",
            name="Kyoto Craft Museum",
            destination="Kyoto",
            category="entertainment.museum",
            address="Okazaki, Kyoto",
            latitude=35.0120,
            longitude=135.7810,
            price_per_person=None,  # Unknown in Geoapify!
            duration_min=90,
            opens_hour=None,
            closes_hour=None,
            opening_hours_text="Mo-Su 09:00-17:00",
            is_meal_venue=False,
            tags=("museum", "culture"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="geoapify:garden-2",
            name="Nanzenji Garden",
            destination="Kyoto",
            category="leisure.park",
            address="Nanzenji, Kyoto",
            latitude=35.0112,
            longitude=135.7936,
            price_per_person=10.0,
            duration_min=90,
            opens_hour=None,
            closes_hour=None,
            opening_hours_text="Mo-Su 08:30-17:00",
            is_meal_venue=False,
            tags=("park", "garden"),
            provenance=prov,
        ),
    )


def _brief_with_budget(ceiling: float = 60.0) -> TripPlanningBrief:
    return TripPlanningBrief(
        trip_id="trip-pa02b",
        trip_name="Kyoto Craft Day",
        destination="Kyoto",
        start_date=date(2026, 10, 12),  # Monday
        end_date=date(2026, 10, 12),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-budget",
                kind="budget_ceiling",
                params={"max_total_per_person": ceiling},
                safe_summary="Budget ceiling",
            ),
        ),
    )


# ---------------------------------------------------------------------------
# A. Knowledge Utilization (B01): PlaceEvidence unknown -> Web Research upgrades Draft & Validator
# ---------------------------------------------------------------------------


def test_b01_web_research_price_flows_consistently_to_effective_facts_and_validator() -> None:
    places = {p.place_id: p for p in _kyoto_unknown_price_places()}
    brief = _brief_with_budget(ceiling=50.0)
    draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Craft & Garden",
                activities=(
                    DraftActivity(
                        place_id="geoapify:museum-1",
                        place_name="Kyoto Craft Museum",
                        start_hour=9.5,
                        duration_min=90,
                    ),
                    DraftActivity(
                        place_id="geoapify:garden-2",
                        place_name="Nanzenji Garden",
                        start_hour=13.0,
                        duration_min=90,
                    ),
                ),
                planned_legs=(
                    PlannedLeg(
                        origin_place_id="geoapify:museum-1",
                        destination_place_id="geoapify:garden-2",
                        mode=TransportMode.WALK,
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
    )

    store = EvidenceStore()
    # Before web research: museum-1 has unknown price -> budget_ceiling is INSUFFICIENT_DATA
    before = validate_draft_itinerary(
        brief=brief, draft=draft, verified_places=places, evidence_store=store
    )
    assert before.is_valid is False
    assert before.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # Web research discovers verified adult ticket price: 25 USD per person
    page = store.register_extracted_page(
        url="https://craft-kyoto.example.jp/tickets",
        title="Kyoto Craft Museum Tickets",
        content_excerpt="Kyoto Craft Museum Adult admission is 25 USD per person.",
        source_provider="deepseek_fetch",
    )
    fact, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=25.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Adult admission is 25 USD per person",
        currency="USD",
        unit="per_person",
        audience="adult",
        subject_entity_name="Kyoto Craft Museum",
    )
    assert fact.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE

    # Original PlaceEvidence was NEVER mutated!
    assert places["geoapify:museum-1"].price_per_person is None

    # Effective Fact Resolver & Validator BOTH see 25 + 10 = 35 USD <= 50 USD -> SATISFIED!
    eff = resolve_effective_activity_facts(
        place=places["geoapify:museum-1"],
        day_date=date(2026, 10, 12),
        trip_currency="USD",
        participant_count=2,
        evidence_store=store,
    )
    assert eff.cost.min_amount == 25.0 and eff.cost.max_amount == 25.0

    after = validate_draft_itinerary(
        brief=brief, draft=draft, verified_places=places, evidence_store=store
    )
    assert after.is_valid is True
    assert after.known_cost_per_person == 35.0
    assert after.constraint_evaluations[0].status is ConstraintEvaluationStatus.SATISFIED


# ---------------------------------------------------------------------------
# B. Semantic Integrity (B02): Child ticket, Currency, Unit, Entity checks
# ---------------------------------------------------------------------------


def test_b02_semantic_verification_rejects_child_ticket_wrong_currency_wrong_unit_wrong_entity() -> None:
    store = EvidenceStore()
    page = store.register_extracted_page(
        url="https://tickets.example.jp/info",
        title="Kyoto Craft Museum Info",
        content_excerpt=(
            "Kyoto Craft Museum: Children under 12 pay 15 USD. "
            "Guided audio tour is 30 EUR per hour."
        ),
        source_provider="deepseek_fetch",
    )

    # 1. Child ticket citation cannot support adult price
    child_as_adult, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=15.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Children under 12 pay 15 USD",
        currency="USD",
        unit="per_person",
        audience="adult",
    )
    assert child_as_adult.status is EvidenceStatus.SUPPORTED
    assert child_as_adult.verification_level is VerificationLevel.SOURCE_CITED

    # 2. Same number (30) but wrong currency (claimed USD, excerpt says EUR)
    wrong_curr, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=30.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Guided audio tour is 30 EUR per hour",
        currency="USD",
        unit="per_person",
    )
    assert wrong_curr.verification_level is VerificationLevel.SOURCE_CITED

    # 3. Mismatched pricing unit (per hour claimed as per_person)
    wrong_unit, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=30.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Guided audio tour is 30 EUR per hour",
        currency="EUR",
        unit="per_person",
    )
    assert wrong_unit.verification_level is VerificationLevel.SOURCE_CITED

    # 4. Wrong entity (excerpt is about Kyoto Craft Museum, not Tokyo Tower)
    wrong_entity, _ = store.record_candidate_fact(
        subject_place_id="geoapify:tokyo-tower",
        fact_type="price",
        value=15.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Children under 12 pay 15 USD",
        currency="USD",
        unit="per_person",
        audience="child",
        subject_entity_name="Tokyo Tower",
    )
    assert wrong_entity.verification_level is VerificationLevel.SOURCE_CITED

    # None of these SOURCE_CITED facts may unlock strict budget SATISFIED!
    places = {p.place_id: p for p in _kyoto_unknown_price_places()}
    brief = _brief_with_budget(ceiling=100.0)
    draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Museum",
                activities=(
                    DraftActivity(
                        place_id="geoapify:museum-1",
                        place_name="Kyoto Craft Museum",
                        start_hour=10.0,
                        duration_min=90,
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
    )
    report = validate_draft_itinerary(
        brief=brief, draft=draft, verified_places=places, evidence_store=store
    )
    assert report.is_valid is False
    assert report.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA


# ---------------------------------------------------------------------------
# C. Context-aware Conflict Resolution (Weekday/Weekend + Historical Resolution)
# ---------------------------------------------------------------------------


def test_context_aware_conflict_resolution_non_overlapping_and_resolved_history() -> None:
    store = EvidenceStore()
    hit_wk = store.register_web_hit(
        title="Museum Prices",
        url="https://blog-a.example.com/prices",
        snippet="Weekday adult ticket is 20 USD per person. Weekend adult ticket is 30 USD per person.",
        source_provider="deepseek_search",
        published_at="2026-01-10",
    )
    # 1. Weekday vs Weekend prices do NOT conflict!
    f_weekday, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=20.0,
        source_evidence_id=hit_wk.evidence_id,
        supporting_excerpt="Weekday adult ticket is 20 USD per person",
        currency="USD",
        unit="per_person",
        audience="adult",
        applicable_days="weekday",
    )
    f_weekend, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=30.0,
        source_evidence_id=hit_wk.evidence_id,
        supporting_excerpt="Weekend adult ticket is 30 USD per person",
        currency="USD",
        unit="per_person",
        audience="adult",
        applicable_days="weekend",
    )
    assert f_weekday.status is EvidenceStatus.SUPPORTED
    assert f_weekend.status is EvidenceStatus.SUPPORTED
    assert len(store.conflicts_by_id) == 0

    # 2. Same weekday scope disagrees across equal-authority blog B -> CONFLICTING
    hit_b = store.register_web_hit(
        title="Blog B",
        url="https://blog-b.example.com/prices",
        snippet="Weekday adult ticket is 25 USD per person.",
        source_provider="tavily_search",
        published_at="2026-01-10",
    )
    f_conflict, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=25.0,
        source_evidence_id=hit_b.evidence_id,
        supporting_excerpt="Weekday adult ticket is 25 USD per person",
        currency="USD",
        unit="per_person",
        audience="adult",
        applicable_days="weekday",
    )
    assert f_conflict.status is EvidenceStatus.CONFLICTING
    assert len(store.conflicts_by_id) == 1
    assert not next(iter(store.conflicts_by_id.values())).resolved

    # 3. Newer verified evidence resolves the old conflict (history kept, resolved=True!)
    hit_new = store.register_web_hit(
        title="Updated Official Notice",
        url="https://craft-kyoto.example.jp/2026-prices",
        snippet="Effective 2026: Weekday adult ticket is 22 USD per person.",
        source_provider="deepseek_search",
        published_at="2026-09-01",
        authority=4,
    )
    f_resolved, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=22.0,
        source_evidence_id=hit_new.evidence_id,
        supporting_excerpt="Weekday adult ticket is 22 USD per person",
        currency="USD",
        unit="per_person",
        audience="adult",
        applicable_days="weekday",
    )
    assert f_resolved.status is EvidenceStatus.SUPPORTED
    assert next(iter(store.conflicts_by_id.values())).resolved is True

    # Effective Fact Resolver now returns 22 USD without being blocked by the resolved historical conflict!
    places = {p.place_id: p for p in _kyoto_unknown_price_places()}
    eff = resolve_effective_activity_facts(
        place=places["geoapify:museum-1"],
        day_date=date(2026, 10, 12),  # Monday (weekday)
        trip_currency="USD",
        evidence_store=store,
    )
    assert eff.cost.min_amount == 22.0
    assert "price" not in eff.unresolved_conflict_types


# ---------------------------------------------------------------------------
# D. Date-aware Opening Hours (B03)
# ---------------------------------------------------------------------------


def test_b03_date_aware_opening_hours_covers_closed_split_exception_overnight_and_unsupported() -> None:
    # 1. Closed day (Sunday off)
    sun = evaluate_opening_hours(
        schedule_expr="Mo-Sa 09:00-17:00; Su off",
        day_date=date(2026, 10, 11),  # Sunday
        start_hour=10.0,
        end_hour=11.5,
    )
    assert sun.status is OpeningHoursStatus.CLOSED

    # 2. Split shift / midday closure (11:30-13:00 spans 12:00-13:30 break -> CLOSED)
    split = evaluate_opening_hours(
        schedule_expr="Mo-Fr 09:00-12:00,13:30-17:00",
        day_date=date(2026, 10, 12),  # Monday
        start_hour=11.5,
        end_hour=13.0,
    )
    assert split.status is OpeningHoursStatus.CLOSED

    # 3. Explicit date exception (2026 Oct 12 off overrides Mo-Fr open)
    exc = evaluate_opening_hours(
        schedule_expr="Mo-Fr 09:00-17:00; 2026 Oct 12 off",
        day_date=date(2026, 10, 12),
        start_hour=10.0,
        end_hour=11.0,
    )
    assert exc.status is OpeningHoursStatus.CLOSED

    # 4. Overnight opening (Fr-Sa 20:00-02:00 -> Saturday 00:30-01:30 is OPEN)
    overnight = evaluate_opening_hours(
        schedule_expr="Fr-Sa 20:00-02:00",
        day_date=date(2026, 10, 10),  # Saturday
        start_hour=0.5,
        end_hour=1.5,
    )
    assert overnight.status is OpeningHoursStatus.OPEN

    # 5. Unsupported syntax AND unverified PH holiday rule -> honestly UNKNOWN
    bad = evaluate_opening_hours(
        schedule_expr="open when sunny???",
        day_date=date(2026, 10, 12),
        start_hour=10.0,
        end_hour=11.0,
    )
    assert bad.status is OpeningHoursStatus.UNKNOWN

    holiday = evaluate_opening_hours(
        schedule_expr="Mo-Su 09:00-17:00; PH off",
        day_date=date(2026, 10, 12),
        start_hour=10.0,
        end_hour=11.0,
        country_holiday_calendar_verified=False,
    )
    assert holiday.status is OpeningHoursStatus.UNKNOWN


# ---------------------------------------------------------------------------
# E. Geoapify Routing, Directional Cache, Travel Time & Mixed Transport (B04-B06)
# ---------------------------------------------------------------------------


def test_b04_b06_routing_adapter_directional_cache_budget_and_mixed_transport() -> None:
    calls: list[httpx.Request] = []

    def routing_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        mode = request.url.params.get("mode")
        if mode == "walk":
            return httpx.Response(
                200,
                json={"features": [{"properties": {"distance": 1200, "time": 960}}]},
            )
        if mode == "drive":
            return httpx.Response(
                200,
                json={"features": [{"properties": {"distance": 12000, "time": 1200}}]},
            )
        if mode == "approximated_transit":
            return httpx.Response(
                200,
                json={"features": [{"properties": {"distance": 8500, "time": 1800}}]},
            )
        return httpx.Response(503)

    adapter = GeoapifyRoutingAdapter(
        api_key="geo-route-key", transport=httpx.MockTransport(routing_handler)
    )
    router = AdaptiveResearchRouter(
        budget=ResearchBudget(max_route_queries=3),
        evidence_store=EvidenceStore(),
        protected_registry=ProtectedDataRegistry(),
        routing_provider=adapter,
    )

    # 1. Walk A -> B
    r_ab = router.get_route(
        origin_place_id="A",
        destination_place_id="B",
        origin_lat=35.01,
        origin_lon=135.78,
        destination_lat=35.02,
        destination_lon=135.79,
        mode=TransportMode.WALK,
    )
    assert r_ab.status == "ok" and r_ab.route is not None
    assert r_ab.route.walking_distance_m == 1200.0
    assert calls[0].headers["x-api-key"] == "geo-route-key"

    # 2. Repeat A -> B (walk) -> cache hit!
    r_ab_dup = router.get_route(
        origin_place_id="A",
        destination_place_id="B",
        origin_lat=35.01,
        origin_lon=135.78,
        destination_lat=35.02,
        destination_lon=135.79,
        mode=TransportMode.WALK,
    )
    assert r_ab_dup.deduplicated_from_cache is True
    assert len(calls) == 1

    # 3. Reverse B -> A (walk) -> directional miss (MUST make new HTTP call!)
    r_ba = router.get_route(
        origin_place_id="B",
        destination_place_id="A",
        origin_lat=35.02,
        origin_lon=135.79,
        destination_lat=35.01,
        destination_lon=135.78,
        mode=TransportMode.WALK,
    )
    assert r_ba.deduplicated_from_cache is False
    assert len(calls) == 2

    # 4. Drive A -> B -> walking_distance_m is None (NOT 12000m!)
    r_drive = router.get_route(
        origin_place_id="A",
        destination_place_id="B",
        origin_lat=35.01,
        origin_lon=135.78,
        destination_lat=35.02,
        destination_lon=135.79,
        mode=TransportMode.DRIVE,
    )
    assert r_drive.status == "ok" and r_drive.route is not None
    assert r_drive.route.route_distance_m == 12000.0
    assert r_drive.route.walking_distance_m is None

    # 5. Budget exhausted on 4th uncached request (max_route_queries=3)
    r_over = router.get_route(
        origin_place_id="A",
        destination_place_id="B",
        origin_lat=35.01,
        origin_lon=135.78,
        destination_lat=35.02,
        destination_lon=135.79,
        mode=TransportMode.APPROXIMATED_TRANSIT,
    )
    assert r_over.status == "budget_exceeded"

    # 6. Approximated transit explicitly records schedule limitation
    transit_route = adapter.get_route(
        origin_place_id="A",
        destination_place_id="B",
        origin_lat=35.01,
        origin_lon=135.78,
        destination_lat=35.02,
        destination_lon=135.79,
        mode=TransportMode.APPROXIMATED_TRANSIT,
    )
    assert transit_route.walking_distance_m is None
    assert any("NOT verified against real-time" in lim for lim in transit_route.limitations)


# ---------------------------------------------------------------------------
# F. Cost Interval Reasoning & Whole-day Walk Limit (B07)
# ---------------------------------------------------------------------------


def test_b07_cost_intervals_currencies_and_whole_day_walk_limit() -> None:
    # 1. Reliable lower bound > ceiling -> VIOLATED
    agg_over = aggregate_cost_intervals(
        [
            CostEstimate(
                kind=CostKind.EXACT,
                scope=CostScope.ACTIVITY,
                currency="USD",
                unit=PricingUnit.PER_PERSON,
                min_amount=60.0,
                max_amount=60.0,
                reliable_lower_bound=True,
                reliable_upper_bound=True,
            ),
            CostEstimate(
                kind=CostKind.UNKNOWN,
                scope=CostScope.MEAL,
                currency="USD",
                unit=PricingUnit.UNKNOWN,
            ),
        ],
        trip_currency="USD",
    )
    st_over, _ = evaluate_interval_budget_ceiling(agg_over, ceiling=50.0)
    assert st_over is ConstraintEvaluationStatus.VIOLATED

    # 2. Complete reliable upper bound <= ceiling -> SATISFIED
    agg_ok = aggregate_cost_intervals(
        [
            CostEstimate(
                kind=CostKind.RANGE,
                scope=CostScope.ACTIVITY,
                currency="USD",
                unit=PricingUnit.PER_PERSON,
                min_amount=15.0,
                max_amount=25.0,
                reliable_lower_bound=True,
                reliable_upper_bound=True,
            ),
            CostEstimate(
                kind=CostKind.EXACT,
                scope=CostScope.MEAL,
                currency="USD",
                unit=PricingUnit.PER_PERSON,
                min_amount=20.0,
                max_amount=20.0,
                reliable_lower_bound=True,
                reliable_upper_bound=True,
            ),
        ],
        trip_currency="USD",
    )
    st_ok, _ = evaluate_interval_budget_ceiling(agg_ok, ceiling=50.0)
    assert st_ok is ConstraintEvaluationStatus.SATISFIED

    # 3. Estimated-only cost -> INSUFFICIENT_DATA
    agg_est = aggregate_cost_intervals(
        [
            CostEstimate(
                kind=CostKind.ESTIMATED,
                scope=CostScope.MEAL,
                currency="USD",
                unit=PricingUnit.PER_PERSON,
                min_amount=15.0,
                max_amount=20.0,
            ),
        ],
        trip_currency="USD",
    )
    st_est, _ = evaluate_interval_budget_ceiling(agg_est, ceiling=50.0)
    assert st_est is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # 4. Different currencies without FX rate -> INSUFFICIENT_DATA (never mixed!)
    agg_fx = aggregate_cost_intervals(
        [
            CostEstimate(
                kind=CostKind.EXACT,
                scope=CostScope.ACTIVITY,
                currency="EUR",
                unit=PricingUnit.PER_PERSON,
                min_amount=20.0,
                max_amount=20.0,
                reliable_lower_bound=True,
                reliable_upper_bound=True,
            ),
        ],
        trip_currency="USD",
    )
    assert agg_fx.unconvertible_currencies == ("EUR",)
    st_fx, _ = evaluate_interval_budget_ceiling(agg_fx, ceiling=50.0)
    assert st_fx is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # 5. Whole-day walk_limit cannot be SATISFIED solely from inter-activity walking
    places = {p.place_id: p for p in _kyoto_unknown_price_places()}
    walk_brief = TripPlanningBrief(
        trip_id="trip-walk",
        trip_name="Walk Test",
        destination="Kyoto",
        start_date=date(2026, 10, 12),
        end_date=date(2026, 10, 12),
        currency="USD",
        participant_count=1,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-walk",
                kind="walk_limit",
                params={"max_km_per_day": 5.0},
                safe_summary="Walk limit",
            ),
        ),
    )
    route_ev = RouteEvidence(
        route_evidence_id="ev-route-1",
        origin_place_id="geoapify:museum-1",
        destination_place_id="geoapify:garden-2",
        origin_lat=35.0120,
        origin_lon=135.7810,
        destination_lat=35.0112,
        destination_lon=135.7936,
        direction_key="geoapify:museum-1->geoapify:garden-2",
        mode=TransportMode.WALK,
        route_distance_m=1500.0,
        walking_distance_m=1500.0,
        estimated_duration_sec=1200.0,
        provider="geoapify_routing",
        retrieval_timestamp="2026-10-01T00:00:00+00:00",
    )
    draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Walk Day",
                activities=(
                    DraftActivity(
                        place_id="geoapify:museum-1",
                        place_name="Kyoto Craft Museum",
                        start_hour=9.5,
                        duration_min=90,
                    ),
                    DraftActivity(
                        place_id="geoapify:garden-2",
                        place_name="Nanzenji Garden",
                        start_hour=12.0,
                        duration_min=90,
                    ),
                ),
                planned_legs=(
                    PlannedLeg(
                        origin_place_id="geoapify:museum-1",
                        destination_place_id="geoapify:garden-2",
                        mode=TransportMode.WALK,
                        route_evidence_id="ev-route-1",
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
    )
    walk_report = validate_draft_itinerary(
        brief=walk_brief,
        draft=draft,
        verified_places=places,
        route_evidence_by_id={"ev-route-1": route_ev},
    )
    assert walk_report.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA


# ---------------------------------------------------------------------------
# G. End-to-End LangChain/LangGraph Trajectory:
#    Research Price -> Draft -> Get Route -> Validate (INSUFFICIENT_TRAVEL_TIME) -> Repair -> Validate (PASS)
# ---------------------------------------------------------------------------


def test_b08_end_to_end_agent_research_routing_feedback_and_repair_trajectory() -> None:
    def ds_search_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Kyoto Craft Museum Tickets",
                        "url": "https://craft-kyoto.example.jp/tickets",
                        "snippet": "Kyoto Craft Museum Adult admission is 25 USD per person.",
                        "authority": 3,
                    }
                ]
            },
        )

    def ds_fetch_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "title": "Kyoto Craft Museum",
                "content": "Kyoto Craft Museum Adult admission is 25 USD per person. Open 09:00-17:00.",
            },
        )

    def routing_handler(request: httpx.Request) -> httpx.Response:
        # 45-minute walk (2700 seconds) between museum-1 and garden-2
        return httpx.Response(
            200,
            json={"features": [{"properties": {"distance": 3200, "time": 2700}}]},
        )

    brief = _brief_with_budget(ceiling=50.0)
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"mem-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_unknown_price_places()})

    class RepairTrajectoryModel(BaseChatModel):
        step: int = 0
        page_ev_id: str | None = None
        route_ev_id: str | None = None
        first_validation_errors: list[str] = []

        @property
        def _llm_type(self) -> str:
            return "pa02b_repair_trajectory"

        def bind_tools(self, tools: Any, **kwargs: Any) -> RepairTrajectoryModel:
            return self

        def _generate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kwargs: Any,
        ) -> ChatResult:
            self.step += 1
            for m in messages:
                if isinstance(m, ToolMessage):
                    data = json.loads(str(m.content))
                    if m.name == "read_web_page" and "evidence_id" in data:
                        self.page_ev_id = data["evidence_id"]
                    elif m.name == "get_route" and "route_evidence_id" in data:
                        self.route_ev_id = data["route_evidence_id"]
                    elif m.name == "validate_draft_itinerary" and not self.first_validation_errors:
                        self.first_validation_errors = [e["code"] for e in data.get("errors", [])]

            if self.step == 1:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {"id": "p1", "name": "search_places", "args": {"limit": 5}},
                                    {
                                        "id": "p2",
                                        "name": "search_web",
                                        "args": {"query": "Kyoto Craft Museum adult ticket price"},
                                    },
                                ],
                            )
                        )
                    ]
                )
            if self.step == 2:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "p3",
                                        "name": "read_web_page",
                                        "args": {"url": "https://craft-kyoto.example.jp/tickets"},
                                    },
                                    {
                                        "id": "p4",
                                        "name": "get_route",
                                        "args": {
                                            "origin_place_id": "geoapify:museum-1",
                                            "destination_place_id": "geoapify:garden-2",
                                            "mode": "walk",
                                        },
                                    },
                                ],
                            )
                        )
                    ]
                )
            if self.step == 3:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "p5",
                                        "name": "record_research_fact",
                                        "args": {
                                            "subject_place_id": "geoapify:museum-1",
                                            "fact_type": "price",
                                            "value": 25.0,
                                            "source_evidence_id": self.page_ev_id,
                                            "supporting_excerpt": "Adult admission is 25 USD per person",
                                            "currency": "USD",
                                            "unit": "per_person",
                                            "audience": "adult",
                                            "subject_entity_name": "Kyoto Craft Museum",
                                        },
                                    }
                                ],
                            )
                        )
                    ]
                )
            if self.step == 4:
                # Initial draft: only 15 min gap (10:30 -> 10:45) for a 45-min walk!
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "p6",
                                        "name": "update_draft_itinerary",
                                        "args": {
                                            "days": [
                                                {
                                                    "day_index": 1,
                                                    "day_date": "2026-10-12",
                                                    "theme": "Initial Tight Schedule",
                                                    "activities": [
                                                        {
                                                            "place_id": "geoapify:museum-1",
                                                            "start_hour": 9.0,
                                                            "duration_min": 90,
                                                        },
                                                        {
                                                            "place_id": "geoapify:garden-2",
                                                            "start_hour": 10.75,
                                                            "duration_min": 90,
                                                        },
                                                    ],
                                                    "planned_legs": [
                                                        {
                                                            "origin_place_id": "geoapify:museum-1",
                                                            "destination_place_id": "geoapify:garden-2",
                                                            "mode": "walk",
                                                            "route_evidence_id": self.route_ev_id,
                                                            "buffer_min": 10,
                                                        }
                                                    ],
                                                }
                                            ]
                                        },
                                    }
                                ],
                            )
                        )
                    ]
                )
            if self.step == 5:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[{"id": "p7", "name": "validate_draft_itinerary", "args": {}}],
                            )
                        )
                    ]
                )
            if self.step == 6:
                # Repair: shift garden-2 to 11:30 (60 min gap >= 45 min walk + 10 min buffer)
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "p8",
                                        "name": "update_draft_itinerary",
                                        "args": {
                                            "days": [
                                                {
                                                    "day_index": 1,
                                                    "day_date": "2026-10-12",
                                                    "theme": "Repaired Feasible Day",
                                                    "activities": [
                                                        {
                                                            "place_id": "geoapify:museum-1",
                                                            "start_hour": 9.0,
                                                            "duration_min": 90,
                                                        },
                                                        {
                                                            "place_id": "geoapify:garden-2",
                                                            "start_hour": 11.5,
                                                            "duration_min": 90,
                                                        },
                                                    ],
                                                    "planned_legs": [
                                                        {
                                                            "origin_place_id": "geoapify:museum-1",
                                                            "destination_place_id": "geoapify:garden-2",
                                                            "mode": "walk",
                                                            "route_evidence_id": self.route_ev_id,
                                                            "buffer_min": 10,
                                                        }
                                                    ],
                                                }
                                            ]
                                        },
                                    }
                                ],
                            )
                        )
                    ]
                )
            if self.step == 7:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[{"id": "p9", "name": "validate_draft_itinerary", "args": {}}],
                            )
                        )
                    ]
                )
            if self.step == 8:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "p10",
                                        "name": "submit_planner_outcome",
                                        "args": {
                                            "status": "completed",
                                            "summary": "Repaired transfer time and verified $35/person total under $50 ceiling.",
                                        },
                                    }
                                ],
                            )
                        )
                    ]
                )
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Done."))])

    model = RepairTrajectoryModel()
    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="mem-org",
            goal="Plan a craft and garden day in Kyoto under $50/person.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
        web_search_providers=(
            DeepSeekSearchAdapter(api_key="ds-k", transport=httpx.MockTransport(ds_search_handler)),
        ),
        web_extract_providers=(
            DeepSeekFetchAdapter(api_key="ds-k", transport=httpx.MockTransport(ds_fetch_handler)),
        ),
        routing_provider=GeoapifyRoutingAdapter(
            api_key="geo-k", transport=httpx.MockTransport(routing_handler)
        ),
    )

    assert "INSUFFICIENT_TRAVEL_TIME" in model.first_validation_errors
    assert result.status is PlannerOutcomeStatus.COMPLETED
    assert result.validation.is_valid is True
    assert result.draft_itinerary is not None
    assert result.draft_itinerary.cost_lower_bound == 35.0
    assert result.draft_itinerary.cost_upper_bound == 35.0
    assert result.validation.known_cost_per_person == 35.0
    assert result.validation.constraint_evaluations[0].status is ConstraintEvaluationStatus.SATISFIED


# ---------------------------------------------------------------------------
# FIX-01: Semantic Verification Integrity Regression Tests
# ---------------------------------------------------------------------------


def test_fix01_semantic_verification_clause_hours_free_date_and_entity_binding() -> None:
    store = EvidenceStore()
    page = store.register_extracted_page(
        url="https://craft-kyoto.example.jp/info",
        title="Kyoto Craft Museum Visitor Info",
        content_excerpt=(
            "Kyoto Craft Museum: Adults $30; Children $10. "
            "Children under 6 are free; Free wifi and free parking available. "
            "Open 09:00-17:00 daily. Special holiday closure on 2026-12-25."
        ),
        source_provider="deepseek_fetch",
    )

    # 1. "Adults $30; Children $10" CANNOT support adult ticket $10!
    f_child_price, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=10.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Adults $30; Children $10",
        currency="USD",
        unit="per_person",
        audience="adult",
        verified_entity_names=("Kyoto Craft Museum",),
    )
    assert f_child_price.verification_level is VerificationLevel.SOURCE_CITED

    # 2. Source "Open 09:00-17:00" CANNOT support extracted "Mo-Su 08:00-23:00"!
    f_bad_hours, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="opening_hours",
        value="Mo-Su 08:00-23:00",
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Open 09:00-17:00 daily",
        verified_entity_names=("Kyoto Craft Museum",),
    )
    assert f_bad_hours.verification_level is VerificationLevel.SOURCE_CITED

    # 3. "Children under 6 are free" and "Free wifi" CANNOT prove adult free admission!
    f_child_free, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=0.0,
        is_free=True,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Children under 6 are free; Free wifi and free parking available",
        currency="USD",
        audience="adult",
        verified_entity_names=("Kyoto Craft Museum",),
    )
    assert f_child_free.verification_level is VerificationLevel.SOURCE_CITED

    # 4. Unapplicable explicit date ("2026-10-12" not in source) -> SOURCE_CITED!
    f_bad_date, _ = store.record_candidate_fact(
        subject_place_id="geoapify:museum-1",
        fact_type="price",
        value=30.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Adults $30; Children $10",
        currency="USD",
        unit="per_person",
        audience="adult",
        applicable_date="2026-10-12",
        verified_entity_names=("Kyoto Craft Museum",),
    )
    assert f_bad_date.verification_level is VerificationLevel.SOURCE_CITED

    # 5. Omitted or forged subject_entity_name when workspace entity is a DIFFERENT place -> SOURCE_CITED!
    f_wrong_entity, _ = store.record_candidate_fact(
        subject_place_id="geoapify:garden-2",
        fact_type="price",
        value=30.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Adults $30; Children $10",
        currency="USD",
        unit="per_person",
        audience="adult",
        subject_entity_name="Kyoto Craft Museum",  # Forged by model
        verified_entity_names=("Nanzenji Garden",),  # Authoritative from workspace
    )
    assert f_wrong_entity.verification_level is VerificationLevel.SOURCE_CITED

    # 6. Unverified subject_place_id (not in workspace) -> SOURCE_CITED!
    f_unverified_id, _ = store.record_candidate_fact(
        subject_place_id="geoapify:unknown-999",
        fact_type="price",
        value=30.0,
        source_evidence_id=page.evidence_id,
        supporting_excerpt="Adults $30; Children $10",
        currency="USD",
        unit="per_person",
        audience="adult",
        entity_identity_verified=False,
    )
    assert f_unverified_id.verification_level is VerificationLevel.SOURCE_CITED


# ---------------------------------------------------------------------------
# FIX-02: Budget Coverage Completeness Regression Test
# ---------------------------------------------------------------------------


def test_fix02_unknown_ground_transport_cost_prevents_budget_satisfied() -> None:
    prov = FactProvenance(
        source=FactSourceKind.GEOAPIFY_PLACES,
        source_ref="geoapify:kyoto",
        verified=True,
    )
    p1 = PlaceEvidence(
        place_id="p-act",
        name="Art Gallery",
        destination="Kyoto",
        category="museum",
        address="Kyoto",
        latitude=35.01,
        longitude=135.78,
        price_per_person=50.0,
        duration_min=90,
        opens_hour=9.0,
        closes_hour=18.0,
        opening_hours_text="Mo-Su 09:00-18:00",
        is_meal_venue=False,
        tags=("museum",),
        provenance=prov,
    )
    p2 = PlaceEvidence(
        place_id="p-meal",
        name="Kaiseki Dining",
        destination="Kyoto",
        category="restaurant",
        address="Kyoto",
        latitude=35.02,
        longitude=135.79,
        price_per_person=40.0,
        duration_min=60,
        opens_hour=11.0,
        closes_hour=21.0,
        opening_hours_text="Mo-Su 11:00-21:00",
        is_meal_venue=True,
        tags=("restaurant",),
        provenance=prov,
    )
    places = {"p-act": p1, "p-meal": p2}
    brief = _brief_with_budget(ceiling=100.0)

    # Activities + meals = $90 <= $100, but ground transport (drive) has unknown cost -> INSUFFICIENT_DATA!
    draft_unknown_drive = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Gallery & Dinner",
                activities=(
                    DraftActivity(place_id="p-act", place_name="Art Gallery", start_hour=10.0, duration_min=90),
                    DraftActivity(place_id="p-meal", place_name="Kaiseki Dining", start_hour=13.0, duration_min=60, is_meal=True),
                ),
                planned_legs=(
                    PlannedLeg(
                        origin_place_id="p-act",
                        destination_place_id="p-meal",
                        mode=TransportMode.DRIVE,
                        estimated_cost=None,  # Unknown ground transport cost!
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=90.0,
        has_unknown_prices=False,
    )
    rep_drive = validate_draft_itinerary(brief=brief, draft=draft_unknown_drive, verified_places=places)
    assert rep_drive.is_valid is False
    assert rep_drive.known_cost_per_person == 90.0
    assert rep_drive.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # Same when transport mode is unplanned (planned_legs=()) -> also INSUFFICIENT_DATA!
    draft_unplanned = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Gallery & Dinner",
                activities=(
                    DraftActivity(place_id="p-act", place_name="Art Gallery", start_hour=10.0, duration_min=90),
                    DraftActivity(place_id="p-meal", place_name="Kaiseki Dining", start_hour=13.0, duration_min=60, is_meal=True),
                ),
                planned_legs=(),
            ),
        ),
        estimated_known_cost_per_person=90.0,
        has_unknown_prices=False,
    )
    rep_unplanned = validate_draft_itinerary(brief=brief, draft=draft_unplanned, verified_places=places)
    assert rep_unplanned.is_valid is False
    assert rep_unplanned.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA


# ---------------------------------------------------------------------------
# FIX-03: Effective Facts & Final Draft Consistency Regression Test
# ---------------------------------------------------------------------------


def test_fix03_final_draft_reprojects_effective_facts_without_resubmitting_draft() -> None:
    def ds_search_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Kyoto Craft Museum Updated Prices",
                        "url": "https://craft-kyoto.example.jp/prices",
                        "snippet": "Kyoto Craft Museum Adult admission is 30 USD per person.",
                        "authority": 4,
                    }
                ]
            },
        )

    prov = FactProvenance(
        source=FactSourceKind.GEOAPIFY_PLACES,
        source_ref="geoapify:museum-1",
        verified=True,
    )
    museum_initial_20 = PlaceEvidence(
        place_id="geoapify:museum-1",
        name="Kyoto Craft Museum",
        destination="Kyoto",
        category="museum",
        address="Kyoto",
        latitude=35.0120,
        longitude=135.7810,
        price_per_person=20.0,  # Initial price $20
        duration_min=90,
        opens_hour=9.0,
        closes_hour=17.0,
        opening_hours_text="Mo-Su 09:00-17:00",
        is_meal_venue=False,
        tags=("museum",),
        provenance=prov,
    )
    brief = _brief_with_budget(ceiling=50.0)
    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"mem-org"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": (museum_initial_20,)})

    class LateEvidenceModel(BaseChatModel):
        step: int = 0
        web_ev_id: str | None = None

        @property
        def _llm_type(self) -> str:
            return "fix03_late_evidence"

        def bind_tools(self, tools: Any, **kwargs: Any) -> LateEvidenceModel:
            return self

        def _generate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kwargs: Any,
        ) -> ChatResult:
            self.step += 1
            for m in messages:
                if isinstance(m, ToolMessage) and m.name == "search_web":
                    hits = json.loads(str(m.content)).get("results") or []
                    if hits:
                        self.web_ev_id = hits[0]["evidence_id"]

            if self.step == 1:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[{"id": "f1", "name": "search_places", "args": {"limit": 5}}],
                            )
                        )
                    ]
                )
            if self.step == 2:
                # Agent drafts with initial $20 price
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "f2",
                                        "name": "update_draft_itinerary",
                                        "args": {
                                            "days": [
                                                {
                                                    "day_index": 1,
                                                    "day_date": "2026-10-12",
                                                    "theme": "Museum",
                                                    "activities": [
                                                        {
                                                            "place_id": "geoapify:museum-1",
                                                            "start_hour": 10.0,
                                                            "duration_min": 90,
                                                        }
                                                    ],
                                                }
                                            ]
                                        },
                                    }
                                ],
                            )
                        )
                    ]
                )
            if self.step == 3:
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {"id": "f3", "name": "search_web", "args": {"query": "Kyoto Craft Museum price"}}
                                ],
                            )
                        )
                    ]
                )
            if self.step == 4:
                # Agent records new $30 price and submits WITHOUT calling update_draft_itinerary again!
                return ChatResult(
                    generations=[
                        ChatGeneration(
                            message=AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": "f4",
                                        "name": "record_research_fact",
                                        "args": {
                                            "subject_place_id": "geoapify:museum-1",
                                            "fact_type": "price",
                                            "value": 30.0,
                                            "source_evidence_id": self.web_ev_id,
                                            "supporting_excerpt": "Adult admission is 30 USD per person",
                                            "currency": "USD",
                                            "unit": "per_person",
                                            "audience": "adult",
                                        },
                                    },
                                    {
                                        "id": "f5",
                                        "name": "submit_planner_outcome",
                                        "args": {"status": "completed", "summary": "Done."},
                                    },
                                ],
                            )
                        )
                    ]
                )
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Finished."))])

    res = run_planner_agent(
        PlannerRequest(trip_id=brief.trip_id, actor_membership_id="mem-org", goal="Plan museum day."),
        model=LateEvidenceModel(),
        trip_reader=trip_reader,
        place_reader=place_reader,
        web_search_providers=(
            DeepSeekSearchAdapter(api_key="ds-k", transport=httpx.MockTransport(ds_search_handler)),
        ),
    )

    assert res.status is PlannerOutcomeStatus.COMPLETED
    assert res.draft_itinerary is not None
    # Both Draft projection AND Validation Report reflect updated $30 (NOT stale $20!)
    assert res.draft_itinerary.cost_lower_bound == 30.0
    assert res.draft_itinerary.cost_upper_bound == 30.0
    assert res.draft_itinerary.days[0].activities[0].price_per_person == 30.0
    assert res.validation.known_cost_per_person == 30.0


# ---------------------------------------------------------------------------
# FIX-04: Walking Constraint Semantics Regression Tests
# ---------------------------------------------------------------------------


def test_fix04_walking_semantics_unspecified_mode_drive_and_preserved_lower_bound() -> None:
    prov = FactProvenance(
        source=FactSourceKind.GEOAPIFY_PLACES,
        source_ref="geoapify:kyoto",
        verified=True,
    )
    p_a = PlaceEvidence(
        place_id="p-a",
        name="East Temple",
        destination="Kyoto",
        category="landmark",
        address="East Kyoto",
        latitude=34.9899,
        longitude=135.7731,
        price_per_person=5.0,
        duration_min=60,
        opens_hour=9.0,
        closes_hour=18.0,
        opening_hours_text="Mo-Su 09:00-18:00",
        is_meal_venue=False,
        tags=("landmark",),
        provenance=prov,
    )
    p_b = PlaceEvidence(
        place_id="p-b",
        name="West Grove",
        destination="Kyoto",
        category="park",
        address="West Kyoto",
        latitude=35.0170,
        longitude=135.6713,  # ~9.75 km from p_a
        price_per_person=0.0,
        duration_min=60,
        opens_hour=9.0,
        closes_hour=18.0,
        opening_hours_text="Mo-Su 09:00-18:00",
        is_meal_venue=False,
        tags=("park",),
        provenance=prov,
    )
    p_c = PlaceEvidence(
        place_id="p-c",
        name="North Shrine",
        destination="Kyoto",
        category="landmark",
        address="North Kyoto",
        latitude=35.0394,
        longitude=135.7292,
        price_per_person=0.0,
        duration_min=60,
        opens_hour=9.0,
        closes_hour=18.0,
        opening_hours_text="Mo-Su 09:00-18:00",
        is_meal_venue=False,
        tags=("landmark",),
        provenance=prov,
    )
    places = {"p-a": p_a, "p-b": p_b, "p-c": p_c}
    walk_brief = TripPlanningBrief(
        trip_id="trip-fix04",
        trip_name="Walk Semantics",
        destination="Kyoto",
        start_date=date(2026, 10, 12),
        end_date=date(2026, 10, 12),
        currency="USD",
        participant_count=1,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-walk",
                kind="walk_limit",
                params={"max_km_per_day": 5.0},
                safe_summary="Walk limit",
            ),
        ),
    )

    # 1. Unspecified transport mode between far stops (9.75 km) -> INSUFFICIENT_DATA (NOT VIOLATED!)
    draft_unspec = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Unspecified Mode",
                activities=(
                    DraftActivity(place_id="p-a", place_name="East Temple", start_hour=9.0, duration_min=60),
                    DraftActivity(place_id="p-b", place_name="West Grove", start_hour=12.0, duration_min=60),
                ),
                planned_legs=(),
            ),
        ),
        estimated_known_cost_per_person=5.0,
        has_unknown_prices=False,
    )
    rep_unspec = validate_draft_itinerary(brief=walk_brief, draft=draft_unspec, verified_places=places)
    assert rep_unspec.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # 2. Explicit DRIVE leg (12 km) -> driving distance NOT counted as walking -> INSUFFICIENT_DATA (NOT VIOLATED!)
    drive_route = RouteEvidence(
        route_evidence_id="ev-drive-1",
        origin_place_id="p-a",
        destination_place_id="p-b",
        origin_lat=p_a.latitude,
        origin_lon=p_a.longitude,
        destination_lat=p_b.latitude,
        destination_lon=p_b.longitude,
        direction_key="p-a->p-b",
        mode=TransportMode.DRIVE,
        route_distance_m=12000.0,
        walking_distance_m=None,
        estimated_duration_sec=1500.0,
        provider="geoapify_routing",
        retrieval_timestamp="2026-10-01T00:00:00+00:00",
    )
    draft_drive = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Drive Mode",
                activities=(
                    DraftActivity(place_id="p-a", place_name="East Temple", start_hour=9.0, duration_min=60),
                    DraftActivity(place_id="p-b", place_name="West Grove", start_hour=12.0, duration_min=60),
                ),
                planned_legs=(
                    PlannedLeg(
                        origin_place_id="p-a",
                        destination_place_id="p-b",
                        mode=TransportMode.DRIVE,
                        route_evidence_id="ev-drive-1",
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=5.0,
        has_unknown_prices=False,
    )
    rep_drive = validate_draft_itinerary(
        brief=walk_brief,
        draft=draft_drive,
        verified_places=places,
        route_evidence_by_id={"ev-drive-1": drive_route},
    )
    assert rep_drive.constraint_evaluations[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # 3. Leg 1 verified WALK (6.0 km > 5.0 km) + Leg 2 unknown/unplanned -> unknown leg MUST NOT erase known lower bound -> VIOLATED!
    long_walk_route = RouteEvidence(
        route_evidence_id="ev-walk-6km",
        origin_place_id="p-a",
        destination_place_id="p-b",
        origin_lat=p_a.latitude,
        origin_lon=p_a.longitude,
        destination_lat=p_b.latitude,
        destination_lon=p_b.longitude,
        direction_key="p-a->p-b",
        mode=TransportMode.WALK,
        route_distance_m=6000.0,
        walking_distance_m=6000.0,
        estimated_duration_sec=4500.0,
        provider="geoapify_routing",
        retrieval_timestamp="2026-10-01T00:00:00+00:00",
    )
    draft_mixed_unknown = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Walk + Unknown Leg",
                activities=(
                    DraftActivity(place_id="p-a", place_name="East Temple", start_hour=9.0, duration_min=60),
                    DraftActivity(place_id="p-b", place_name="West Grove", start_hour=12.0, duration_min=60),
                    DraftActivity(place_id="p-c", place_name="North Shrine", start_hour=15.0, duration_min=60),
                ),
                planned_legs=(
                    PlannedLeg(
                        origin_place_id="p-a",
                        destination_place_id="p-b",
                        mode=TransportMode.WALK,
                        route_evidence_id="ev-walk-6km",
                    ),
                    # p-b -> p-c intentionally unplanned/unknown!
                ),
            ),
        ),
        estimated_known_cost_per_person=5.0,
        has_unknown_prices=False,
    )
    rep_mixed = validate_draft_itinerary(
        brief=walk_brief,
        draft=draft_mixed_unknown,
        verified_places=places,
        route_evidence_by_id={"ev-walk-6km": long_walk_route},
    )
    assert rep_mixed.constraint_evaluations[0].status is ConstraintEvaluationStatus.VIOLATED
