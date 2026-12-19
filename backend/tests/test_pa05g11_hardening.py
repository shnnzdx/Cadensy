"""PA-05G.1.1 Engineering Hardening regression tests (Tasks A, B, C, D).

Covers:
- Task A: Public entity privacy projection (10 regression scenarios + outbound guard)
- Task B: Program-level fixed-duration activity protection (11 regression scenarios)
- Task C: Accurate model call accounting (9 regression scenarios)
- Task D: Latency (headers vs body) and token (cache hit/miss/total/unknown) observability
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    ExecutionTerminationReason,
    FactProvenance,
    FactSourceKind,
    HardConstraintSpec,
    LifecycleConfig,
    PlaceEvidence,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    PlannerRunResult,
    SoftPreferenceSummary,
    TripPlanningBrief,
    ValidationReport,
    build_deepseek_chat_model,
    run_planner_agent,
    run_planner_agent_async,
    validate_draft_itinerary,
)
from app.agents.planner_agent.contracts import ActivityIntent, GoalRequirement, PlanningDayIntent, PlanningSkeleton
from app.agents.planner_agent.privacy_projection import project_outcome
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
from app.agents.planner_agent.tools import PlanningWorkspace
from evals.planner import pa05g1_cases as cases_mod
from evals.planner import pa05g1_eval as ev


def _place(
    pid: str,
    name: str,
    *,
    duration_min: int | None = None,
    duration_type: str = "unknown",
    verified: bool = True,
    source: FactSourceKind = FactSourceKind.GEOAPIFY_PLACES,
    opens_hour: float | None = 9.0,
    closes_hour: float | None = 18.0,
) -> PlaceEvidence:
    return PlaceEvidence(
        place_id=pid,
        name=name,
        destination="Test City",
        category="museum",
        address="100 Main St",
        latitude=41.88,
        longitude=-87.62,
        price_per_person=None,
        duration_min=duration_min,
        opens_hour=opens_hour,
        closes_hour=closes_hour,
        opening_hours_text="09:00-18:00" if opens_hour is not None else None,
        is_meal_venue=False,
        tags=("architecture", "museum"),
        city="Test City",
        street="100 Main St",
        country="United States",
        country_code="US",
        result_type="poi",
        provenance=FactProvenance(source=source, source_ref=pid, verified=verified),
        duration_type=duration_type,
    )


def _brief(
    *,
    interests: tuple[str, ...] = ("architecture", "museums"),
    notes: tuple[str, ...] = (),
    days: int = 1,
) -> TripPlanningBrief:
    return TripPlanningBrief(
        trip_id="trip-pa05g11",
        trip_name="Test Trip",
        destination="Test City",
        start_date=date(2027, 6, 10),
        end_date=date(2027, 6, 10 + days - 1),
        currency="USD",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=interests, notes=notes),
        member_preferences=(
            AnonymousMemberPreference(member_slot="slot-0", interests=interests),
        ),
    )


def _workspace_with_place(
    brief: TripPlanningBrief,
    place: PlaceEvidence,
    *,
    secrets: tuple[str, ...] = (),
    invalidate: bool = False,
) -> PlanningWorkspace:
    ws = PlanningWorkspace(
        run_id="run-pa05g11",
        trip_id=brief.trip_id,
        actor_membership_id="actor-1",
        brief=brief,
        semantic_planning_enabled=True,
    )
    ws.protected_registry.register([brief.trip_id, "actor-1", *secrets])
    ws.protected_registry.register_group(brief)
    ws.evidence_by_place_id[place.place_id] = place
    ws.evidence_store.register_place_source(place)
    if invalidate:
        ws.evidence_store.invalidate_places([place.place_id])
    return ws


def _project_single(ws: PlanningWorkspace, place_id: str, place_name: str, rationale: str = "") -> PlannerRunResult:
    draft = DraftItinerary(
        destination=ws.brief.destination,
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2027, 6, 10),
                theme="Architecture Day",
                activities=(
                    DraftActivity(
                        place_id=place_id,
                        place_name=place_name,
                        start_hour=10.0,
                        duration_min=90,
                        rationale=rationale,
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
        assumptions=("Secret note for Alice",),
    )
    res = PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE,
        summary="Draft ready",
        draft_itinerary=draft,
        validation=ValidationReport(is_valid=False),
        task_plan=(),
    )
    return project_outcome(res, ws)


# ===========================================================================
# Task A — Public Entity Privacy Projection (10 regression cases)
# ===========================================================================


def test_task_a_verified_public_entity_names_preserved_despite_interest_overlap():
    # 1. Chicago Architecture Center with "architecture" interest
    cac = _place("geo:cac", "Chicago Architecture Center", duration_type="self_paced")
    ws = _workspace_with_place(_brief(interests=("architecture", "museums")), cac)
    out = _project_single(ws, "geo:cac", "Chicago Architecture Center", rationale="Matches architecture interest")
    act = out.draft_itinerary.days[0].activities[0]
    assert act.place_name == "Chicago Architecture Center"
    assert "[private]" not in act.place_name
    # Private free-text rationale is still suppressed when member preferences exist
    assert act.rationale == ""
    # Outbound query privacy guard for single-member interest is NOT weakened
    with pytest.raises(SecurityBoundaryError):
        ws.protected_registry.check_outbound_text("architecture")

    # 2. Public museum name overlapping with "art" / "museum" interest
    aic = _place("geo:aic", "Art Museum of Chicago", duration_type="self_paced")
    ws2 = _workspace_with_place(_brief(interests=("art", "museum")), aic)
    out2 = _project_single(ws2, "geo:aic", "Art Museum of Chicago")
    assert out2.draft_itinerary.days[0].activities[0].place_name == "Art Museum of Chicago"


def test_task_a_private_names_secrets_and_malicious_provider_still_redacted():
    # 3. Private companion name overlapping with verified place name -> STILL redacted
    park = _place("geo:park", "Alice Architecture Park")
    ws = _workspace_with_place(_brief(interests=("architecture",)), park, secrets=("Alice",))
    out = _project_single(ws, "geo:park", "Alice Architecture Park")
    assert out.draft_itinerary.days[0].activities[0].place_name == "[private] Architecture Park"

    # 4. Model-fabricated place name (differs from verified evidence.name) -> full redaction
    cac = _place("geo:cac", "Chicago Architecture Center")
    ws4 = _workspace_with_place(_brief(interests=("architecture",)), cac)
    out4 = _project_single(ws4, "geo:cac", "Fake Architecture Palace")
    assert "[private]" in out4.draft_itinerary.days[0].activities[0].place_name

    # 5. Unverified entity -> full redaction
    unv = _place("geo:unv", "Chicago Architecture Center", verified=False)
    ws5 = _workspace_with_place(_brief(interests=("architecture",)), unv)
    out5 = _project_single(ws5, "geo:unv", "Chicago Architecture Center")
    assert "[private]" in out5.draft_itinerary.days[0].activities[0].place_name

    # 6. Invalidated entity -> full redaction
    inv = _place("geo:inv", "Chicago Architecture Center", verified=True)
    ws6 = _workspace_with_place(_brief(interests=("architecture",)), inv, invalidate=True)
    out6 = _project_single(ws6, "geo:inv", "Chicago Architecture Center")
    assert "[private]" in out6.draft_itinerary.days[0].activities[0].place_name

    # 7 & 8 & 9. Private notes & companion sensitive info suppressed/redacted
    out_notes = _project_single(ws, "geo:park", "Alice Architecture Park", rationale="Alice email user@example.com")
    assert out_notes.draft_itinerary.assumptions == ()
    assert out_notes.draft_itinerary.days[0].activities[0].rationale == ""

    # 10. Malicious provider returning anomalous name containing email / secret token / control chars
    mal = _place("geo:mal", "Museum sk-secret123456789012345 user@example.com\x07")
    ws10 = _workspace_with_place(_brief(interests=("museum",)), mal)
    out10 = _project_single(ws10, "geo:mal", mal.name)
    proj_name = out10.draft_itinerary.days[0].activities[0].place_name
    assert "sk-secret" not in proj_name
    assert "user@example.com" not in proj_name
    assert "\x07" not in proj_name


# ===========================================================================
# Task B — Fixed-duration Activity Protection (11 regression cases)
# ===========================================================================


class _TestPlaceReader(cases_mod.FrozenPlaceReader):
    def get_place(self, *, destination: str, place_id: str) -> PlaceEvidence | None:
        return self.get_place_by_id(place_id)


def _run_custom_case(
    places: tuple[PlaceEvidence, ...],
    response_factories: list[Any],
    *,
    days: int = 1,
    controlled_draft_enabled: bool = True,
    async_mode: bool = True,
    max_model_calls: int = 6,
) -> PlannerRunResult:
    brief = _brief(days=days)
    reqs = tuple(GoalRequirement(kind="activity", subject=p.name) for p in places)
    req = PlannerRequest(
        trip_id=brief.trip_id,
        actor_membership_id="actor-1",
        goal="Plan the requested stops.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=max_model_calls, max_tool_calls=12),
    )
    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        i = idx["n"]
        idx["n"] += 1
        if i < len(response_factories):
            item = response_factories[i]
            return item() if callable(item) else item
        return ev._mock_chat_completion(content="Done.")

    if async_mode:
        async def _go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                model = build_deepseek_chat_model(
                    api_key="offline-test",
                    base_url=ev.ENDPOINT,
                    model_name=ev.MODEL_CONFIG["model"],
                    temperature=0.2,
                    max_output_tokens=2048,
                    thinking_mode="disabled",
                    http_async_client=client,
                )
                return await run_planner_agent_async(
                    req,
                    model=model,
                    trip_reader=cases_mod.FrozenTripReader(brief),
                    place_reader=_TestPlaceReader(places),
                    geo_provider=cases_mod.FrozenGeoPlacesProvider(places),
                    exact_lookup_enabled=controlled_draft_enabled,
                    planning_reliability_enabled=controlled_draft_enabled,
                    controlled_draft_enabled=controlled_draft_enabled,
                    evidence_planning_enabled=controlled_draft_enabled,
                    enable_summarization=False,
                )
        return asyncio.run(_go())
    else:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            model = build_deepseek_chat_model(
                api_key="offline-test",
                base_url=ev.ENDPOINT,
                model_name=ev.MODEL_CONFIG["model"],
                temperature=0.2,
                max_output_tokens=2048,
                thinking_mode="disabled",
                http_client=client,
            )
            return run_planner_agent(
                req,
                model=model,
                trip_reader=cases_mod.FrozenTripReader(brief),
                place_reader=_TestPlaceReader(places),
                geo_provider=cases_mod.FrozenGeoPlacesProvider(places),
                exact_lookup_enabled=controlled_draft_enabled,
                planning_reliability_enabled=controlled_draft_enabled,
                controlled_draft_enabled=controlled_draft_enabled,
                evidence_planning_enabled=controlled_draft_enabled,
                enable_summarization=False,
            )


def test_task_b_self_paced_and_unknown_activity_types_allow_model_estimate():
    self_paced = _place("p:self", "City Gallery", duration_type="self_paced")
    unknown = _place("p:unk", "Historic Quarter", duration_type="unknown")
    res = _run_custom_case(
        (self_paced, unknown),
        [
            ev._mock_chat_completion(tool_calls=[
                {"id": "d1", "name": "get_place_details", "args": {"place_id": "p:self"}},
                {"id": "d2", "name": "get_place_details", "args": {"place_id": "p:unk"}},
            ]),
            ev._mock_chat_completion(tool_calls=[{
                "id": "s1",
                "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Visit both"],
                    "days": [{
                        "day_date": "2027-06-10",
                        "candidate_place_ids": ["p:self", "p:unk"],
                        "activity_intents": [
                            {"place_id": "p:self", "purpose": "Art", "priority": 2, "estimated_duration_min": 120, "uncertainty": "medium"},
                            {"place_id": "p:unk", "purpose": "Walk", "priority": 1, "estimated_duration_min": 60, "uncertainty": "high"},
                        ],
                    }],
                },
            }]),
            ev._mock_chat_completion(content="Done."),
        ],
    )
    assert res.draft_itinerary is not None
    pids = {a.place_id for d in res.draft_itinerary.days for a in d.activities}
    assert pids == {"p:self", "p:unk"}


def test_task_b_fixed_duration_unknown_rejected_while_self_paced_and_sync_async_parity():
    self_paced = _place("p:self", "City Gallery", duration_type="self_paced")
    fixed_unk = _place("p:tour", "Guided Boat Tour", duration_type="fixed", duration_min=None)
    script = [
        lambda: ev._mock_chat_completion(tool_calls=[
            {"id": "d1", "name": "get_place_details", "args": {"place_id": "p:self"}},
            {"id": "d2", "name": "get_place_details", "args": {"place_id": "p:tour"}},
        ]),
        lambda: ev._mock_chat_completion(tool_calls=[{
            "id": "s1",
            "name": "update_planning_skeleton",
            "args": {
                "objectives": ["Mix self-paced and fixed tour"],
                "days": [{
                    "day_date": "2027-06-10",
                    "candidate_place_ids": ["p:self", "p:tour"],
                    "activity_intents": [
                        {"place_id": "p:self", "purpose": "Gallery", "priority": 2, "estimated_duration_min": 120, "uncertainty": "medium"},
                        {"place_id": "p:tour", "purpose": "Tour", "priority": 3, "estimated_duration_min": 90, "uncertainty": "high"},
                    ],
                }],
            },
        }]),
        lambda: ev._mock_chat_completion(content="Done."),
    ]
    for async_mode in (True, False):
        res = _run_custom_case((self_paced, fixed_unk), script, async_mode=async_mode)
        assert res.status is PlannerOutcomeStatus.INCOMPLETE
        assert res.draft_itinerary is not None
        pids = {a.place_id for d in res.draft_itinerary.days for a in d.activities}
        assert pids == {"p:self"}
        assert "p:tour" not in pids
        assert res.semantic_plan is not None
        day_sem = res.semantic_plan["days"][0]
        assert "duration_missing" in day_sem["gaps"]
        tour_sem = next(a for a in day_sem["activities"] if a["place_id"] == "p:tour")
        assert tour_sem["duration_min"] is None
        assert tour_sem["duration_source"] == "unknown"


def test_task_b_fixed_verified_and_user_provided_durations_and_validator_guard():
    fixed_verified = _place("p:tour_v", "Verified Guided Tour", duration_type="fixed", duration_min=90)
    user_dur = _place("p:user", "User Timed Stop", duration_type="fixed", duration_min=75, source=FactSourceKind.CADENSY_TRIP_STORE)
    res = _run_custom_case(
        (fixed_verified, user_dur),
        [
            ev._mock_chat_completion(tool_calls=[
                {"id": "d1", "name": "get_place_details", "args": {"place_id": "p:tour_v"}},
                {"id": "d2", "name": "get_place_details", "args": {"place_id": "p:user"}},
            ]),
            ev._mock_chat_completion(tool_calls=[{
                "id": "s1",
                "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Schedule verified and user durations"],
                    "days": [{
                        "day_date": "2027-06-10",
                        "candidate_place_ids": ["p:tour_v", "p:user"],
                        "activity_intents": [
                            {"place_id": "p:tour_v", "purpose": "Tour", "priority": 3},
                            {"place_id": "p:user", "purpose": "User stop", "priority": 2},
                        ],
                    }],
                },
            }]),
            ev._mock_chat_completion(content="Done."),
        ],
    )
    assert res.draft_itinerary is not None
    acts = {a.place_id: a for d in res.draft_itinerary.days for a in d.activities}
    assert acts["p:tour_v"].duration_min == 90
    assert acts["p:user"].duration_min == 75
    assert acts["p:user"].duration_source == "user_provided"

    # Direct validator defense-in-depth: fixed-duration activity with model_estimate -> INVALID_DURATION_ESTIMATE
    fixed_unk = _place("p:tour_u", "Unverified Tour", duration_type="fixed", duration_min=None)
    brief = _brief()
    bad_draft = DraftItinerary(
        destination=brief.destination,
        currency="USD",
        days=(DraftDay(1, date(2027, 6, 10), "", (
            DraftActivity("p:tour_u", "Unverified Tour", 10.0, 90, duration_source="model_estimate", duration_uncertainty="high"),
        )),),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
    )
    skeleton = PlanningSkeleton(
        objectives=("Test",),
        days=(PlanningDayIntent(date(2027, 6, 10), "", (), ("p:tour_u",), (
            ActivityIntent("p:tour_u", "Tour", 1, None, None, 90, "high", "model_estimate"),
        )),),
    )
    rep = validate_draft_itinerary(
        brief=brief,
        draft=bad_draft,
        verified_places={"p:tour_u": fixed_unk},
        planning_skeleton=skeleton,
    )
    assert not rep.is_valid
    assert any(f.code == "INVALID_DURATION_ESTIMATE" for f in rep.errors)


def test_task_b_date_isolation_and_legacy_default_compatibility():
    # Multi-day date isolation: Day 1 estimate does not schedule on Day 2
    p = _place("p:self", "City Gallery", duration_type="self_paced")
    res = _run_custom_case(
        (p,),
        [
            ev._mock_chat_completion(tool_calls=[{"id": "d1", "name": "get_place_details", "args": {"place_id": "p:self"}}]),
            ev._mock_chat_completion(tool_calls=[{
                "id": "s1",
                "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Day 1 only"],
                    "days": [
                        {
                            "day_date": "2027-06-10",
                            "candidate_place_ids": ["p:self"],
                            "activity_intents": [{"place_id": "p:self", "purpose": "Visit", "priority": 2, "estimated_duration_min": 100, "uncertainty": "medium"}],
                        },
                        {"day_date": "2027-06-11", "candidate_place_ids": [], "activity_intents": []},
                    ],
                },
            }]),
            ev._mock_chat_completion(content="Done."),
        ],
        days=2,
    )
    assert res.draft_itinerary is not None
    d1_acts = [a for d in res.draft_itinerary.days if d.day_date == date(2027, 6, 10) for a in d.activities]
    d2_acts = [a for d in res.draft_itinerary.days if d.day_date == date(2027, 6, 11) for a in d.activities]
    assert len(d1_acts) == 1 and d1_acts[0].duration_min == 100
    assert len(d2_acts) == 0

    # Legacy default config (controlled_draft_enabled=False) still works cleanly
    legacy = _run_custom_case(
        (p,),
        [ev._mock_chat_completion(content="Legacy response.")],
        controlled_draft_enabled=False,
    )
    assert legacy.status is PlannerOutcomeStatus.INCOMPLETE
    assert legacy.semantic_plan is None


# ===========================================================================
# Task C — Accurate Model Call Accounting (9 regression cases)
# ===========================================================================


def test_task_c_six_calls_seventh_blocked_synthetic_message_not_counted_and_sync_async_parity():
    g01 = cases_mod.build_cases()["G01"]
    for async_mode in (True, False):
        wire_count = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            wire_count["n"] += 1
            return ev._mock_chat_completion(
                tool_calls=[{"id": f"c{wire_count['n']}", "name": "get_trip_planning_brief", "args": {}}]
            )

        req = g01.build_request(max_model_calls=6, max_tool_calls=12)
        if async_mode:
            async def _go():
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    model = build_deepseek_chat_model(
                        api_key="offline-test", base_url=ev.ENDPOINT, model_name=ev.MODEL_CONFIG["model"],
                        temperature=0.2, max_output_tokens=2048, thinking_mode="disabled",
                        http_async_client=client,
                    )
                    return await run_planner_agent_async(
                        req, model=model,
                        trip_reader=cases_mod.FrozenTripReader(g01.brief),
                        place_reader=cases_mod.FrozenPlaceReader(g01.places),
                        geo_provider=cases_mod.FrozenGeoPlacesProvider(g01.places),
                        enable_summarization=False,
                    )
            res = asyncio.run(_go())
        else:
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                model = build_deepseek_chat_model(
                    api_key="offline-test", base_url=ev.ENDPOINT, model_name=ev.MODEL_CONFIG["model"],
                    temperature=0.2, max_output_tokens=2048, thinking_mode="disabled",
                    http_client=client,
                )
                res = run_planner_agent(
                    req, model=model,
                    trip_reader=cases_mod.FrozenTripReader(g01.brief),
                    place_reader=cases_mod.FrozenPlaceReader(g01.places),
                    geo_provider=cases_mod.FrozenGeoPlacesProvider(g01.places),
                    enable_summarization=False,
                )
        m = res.metrics
        assert wire_count["n"] == 6
        assert m.main_model_attempts == 6
        assert m.main_model_calls == 6
        assert m.model_calls == 6  # NEVER 7!
        assert m.synthetic_middleware_messages >= 1
        assert m.blocked_model_attempts >= 1
        assert m.summary_model_calls == 0
        assert m.summary_model_attempts == 0
        assert m.termination_reason is ExecutionTerminationReason.BUDGET_EXHAUSTED


def test_task_c_timeout_http_error_schema_error_and_cancellation_accounting():
    g01 = cases_mod.build_cases()["G01"]

    def _run_with_handler(handler, *, cancel_before: bool = False):
        async def _go():
            cancel_event = asyncio.Event()
            if cancel_before:
                cancel_event.set()
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                model = build_deepseek_chat_model(
                    api_key="offline-test", base_url=ev.ENDPOINT, model_name=ev.MODEL_CONFIG["model"],
                    temperature=0.2, max_output_tokens=2048, thinking_mode="disabled",
                    http_async_client=client,
                )
                return await run_planner_agent_async(
                    g01.build_request(max_model_calls=3),
                    model=model,
                    trip_reader=cases_mod.FrozenTripReader(g01.brief),
                    place_reader=cases_mod.FrozenPlaceReader(g01.places),
                    geo_provider=cases_mod.FrozenGeoPlacesProvider(g01.places),
                    cancel_event=cancel_event,
                    enable_summarization=False,
                )
        return asyncio.run(_go())

    # Timeout
    def timeout_handler(request: httpx.Request):
        raise httpx.ReadTimeout("simulated timeout")

    r_timeout = _run_with_handler(timeout_handler)
    assert r_timeout.metrics.main_model_attempts == 1
    assert r_timeout.metrics.main_model_calls == 0
    assert r_timeout.metrics.failed_model_attempts == 1
    assert r_timeout.metrics.model_calls == 0

    # HTTP 500 error
    r_http = _run_with_handler(lambda req: httpx.Response(500, json={"error": {"message": "server error"}}))
    assert r_http.metrics.main_model_attempts == 1
    assert r_http.metrics.main_model_calls == 0
    assert r_http.metrics.failed_model_attempts == 1

    # Malformed / schema error response
    r_schema = _run_with_handler(lambda req: httpx.Response(200, content=b"not-valid-json"))
    assert r_schema.metrics.main_model_attempts == 1
    assert r_schema.metrics.main_model_calls == 0
    assert r_schema.metrics.failed_model_attempts == 1

    # Caller cancellation before first model call
    r_cancel = _run_with_handler(lambda req: ev._mock_chat_completion(content="never"), cancel_before=True)
    assert r_cancel.metrics.termination_reason is ExecutionTerminationReason.CALLER_CANCELLED
    assert r_cancel.metrics.main_model_calls == 0
    assert r_cancel.metrics.model_calls == 0


# ===========================================================================
# Task D — Latency (headers vs body) and Token Observability
# ===========================================================================


def test_task_d_wire_budget_gate_separates_headers_vs_body_latency_and_cache_tokens():
    gate = ev.WireBudgetGate(max_total_calls=4, max_case_calls=4)
    gate.begin_case("G01", ProtectedDataRegistry())

    class SlowBodyStream(httpx.AsyncByteStream):
        def __init__(self, payload: bytes, delay_s: float):
            self._payload = payload
            self._delay_s = delay_s

        async def __aiter__(self):
            await asyncio.sleep(self._delay_s)
            yield self._payload

    payload_with_cache = json.dumps({
        "id": "chatcmpl-cache",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "deepseek-chat",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": 1000,
            "completion_tokens": 50,
            "total_tokens": 1050,
            "prompt_cache_hit_tokens": 600,
            "prompt_cache_miss_tokens": 400,
        },
    }).encode("utf8")

    payload_minimal = json.dumps({
        "id": "chatcmpl-min",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "deepseek-chat",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 200, "completion_tokens": 20},
    }).encode("utf8")

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, stream=SlowBodyStream(payload_with_cache, 0.04))
        return httpx.Response(200, content=payload_minimal)

    async def _go():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={"request": [gate.aon_request], "response": [gate.aon_response]},
        ) as client:
            req_body = {
                "model": ev.MODEL_CONFIG["model"],
                "temperature": ev.MODEL_CONFIG["temperature"],
                "max_tokens": ev.MODEL_CONFIG["max_output_tokens"],
                "thinking": {"type": ev.MODEL_CONFIG["thinking"]},
                "messages": [{"role": "user", "content": "hi"}],
            }
            await client.post(ev.ENDPOINT + "/chat/completions", json=req_body)
            await client.post(ev.ENDPOINT + "/chat/completions", json=req_body)

    asyncio.run(_go())
    assert len(gate.records) == 2
    r1, r2 = gate.records
    assert r1["headers_latency_ms"] is not None
    assert r1["body_completed_latency_ms"] is not None
    assert r1["body_completed_latency_ms"] >= r1["headers_latency_ms"] + 20
    assert r1["latency_ms"] == r1["body_completed_latency_ms"]
    assert r1["input_tokens"] == 1000
    assert r1["output_tokens"] == 50
    assert r1["cache_hit_tokens"] == 600
    assert r1["cache_miss_tokens"] == 400
    assert r1["total_tokens"] == 1050

    assert r2["input_tokens"] == 200
    assert r2["output_tokens"] == 20
    assert r2["cache_hit_tokens"] == "unknown"
    assert r2["cache_miss_tokens"] == "unknown"
    assert r2["total_tokens"] == "unknown"
