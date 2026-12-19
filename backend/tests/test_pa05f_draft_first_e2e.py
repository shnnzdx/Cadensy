"""PA-05F Offline End-to-End Verification Matrix (S1-S14).

Exercises the real synchronous and asynchronous Planner runtime, LangGraph agent
loop, real tools, real unified DraftProgression controller, independent validator,
and privacy projection using controlled model outputs and frozen offline providers.
Zero real LLM calls, zero external HTTP requests.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
import pytest

from app.agents.planner_agent import (
    FactProvenance,
    FactSourceKind,
    PlaceEvidence,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    ProtectedCommitment,
    ResearchBudget,
    RouteEvidence,
    TransportMode,
    TripPlanningBrief,
    run_planner_agent,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import (
    EvidenceStatus,
    GoalRequirement,
    SoftPreferenceSummary,
    VerificationLevel,
)
from app.agents.planner_agent.providers import ProviderTimeoutError
from evals.planner.pa05e21_graph import network_fence


class _ScriptedChatModel(BaseChatModel):
    """Minimal LangChain BaseChatModel returning scripted AIMessages with tool calls."""

    responses: list[AIMessage]
    call_index: int = 0

    @property
    def _llm_type(self) -> str:
        return "pa05f-scripted-offline"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.call_index < len(self.responses):
            msg = self.responses[self.call_index]
            self.call_index += 1
        else:
            msg = AIMessage(content="Provisional itinerary ready for review.")
        return ChatResult(generations=[ChatGeneration(message=msg)])


class _StaticTripReader:
    def __init__(self, brief: TripPlanningBrief):
        self.brief = brief

    def read_trip_brief(self, *, trip_id: str, actor_membership_id: str) -> TripPlanningBrief:
        return self.brief


class _StaticPlaceReader:
    def __init__(self, places: tuple[PlaceEvidence, ...] = ()):
        self._places = places

    def search_places(self, *, destination: str, query: str = "", category: str | None = None,
                      tags: tuple[str, ...] = (), meal_only: bool = False, limit: int = 20):
        q = query.casefold()
        return tuple(p for p in self._places if not q or q in p.name.casefold())

    def get_place_by_id(self, place_id: str) -> PlaceEvidence | None:
        return next((p for p in self._places if p.place_id == place_id), None)


class _FrozenGeoProvider:
    provider_name = "frozen_geo"

    def __init__(self, places: tuple[PlaceEvidence, ...]):
        self._places = places

    def search_places(self, *, destination: str, categories=(), query: str | None = None,
                      latitude: float | None = None, longitude: float | None = None,
                      radius_m: int | None = None, limit: int = 10,
                      timeout_seconds: float = 12.0, exact_name: bool = False) -> tuple[PlaceEvidence, ...]:
        q = (query or "").casefold().strip()
        return tuple(p for p in self._places if not q or q in p.name.casefold() or p.name.casefold() in q)[:limit]

    async def asearch_places(self, **kwargs) -> tuple[PlaceEvidence, ...]:
        return self.search_places(**kwargs)

    def lookup_exact(self, *, entity_name: str, destination: str, limit: int = 5,
                     timeout_seconds: float = 12.0) -> tuple[PlaceEvidence, ...]:
        q = entity_name.casefold().strip()
        return tuple(p for p in self._places if q in p.name.casefold() or p.name.casefold() in q)[:limit]

    async def alookup_exact(self, **kwargs) -> tuple[PlaceEvidence, ...]:
        return self.lookup_exact(**kwargs)

    def get_place_details(self, *, destination: str, provider_place_id: str,
                          timeout_seconds: float = 12.0) -> PlaceEvidence | None:
        return next((p for p in self._places if p.place_id == provider_place_id), None)


class _TimeoutRoutingProvider:
    provider_name = "frozen_timeout_routing"

    def __init__(self, *, routes: dict[tuple[str, str], RouteEvidence] | None = None,
                 timeout: bool = False):
        self._routes = routes or {}
        self._timeout = timeout
        self.calls = 0

    def get_route(self, *, origin_place_id: str, destination_place_id: str,
                  origin_lat: float, origin_lon: float,
                  destination_lat: float, destination_lon: float,
                  mode: TransportMode = TransportMode.WALK,
                  departure_time_iso: str | None = None,
                  timeout_seconds: float = 12.0) -> RouteEvidence:
        self.calls += 1
        if self._timeout:
            raise ProviderTimeoutError(self.provider_name, "timeout", "Route provider timed out.")
        route = self._routes.get((origin_place_id, destination_place_id))
        if route is None:
            raise ProviderTimeoutError(self.provider_name, "timeout", "Route unavailable.")
        return route

    async def aget_route(self, **kwargs) -> RouteEvidence:
        return self.get_route(**kwargs)


class _StaticWebSearchProvider:
    provider_name = "frozen_web_search"

    def __init__(self, hits: tuple[Any, ...] = ()):
        self._hits = hits
        self.queries: list[str] = []

    def search(self, *, query: str, max_results: int = 5, **kwargs) -> tuple[Any, ...]:
        self.queries.append(query)
        return self._hits[:max_results]

    async def asearch(self, *, query: str, max_results: int = 5, **kwargs) -> tuple[Any, ...]:
        return self.search(query=query, max_results=max_results)


def _place(
    place_id: str,
    name: str,
    *,
    city: str = "Chicago",
    lat: float = 41.88,
    lon: float = -87.62,
    duration_min: int | None = None,
    opening_hours: str | None = None,
    price_per_person: float | None = None,
    source: FactSourceKind = FactSourceKind.GEOAPIFY_PLACES,
) -> PlaceEvidence:
    opens_hour = closes_hour = None
    if opening_hours and "-" in opening_hours:
        start_s, end_s = opening_hours.split("-", 1)
        opens_hour = int(start_s.split(":")[0]) + int(start_s.split(":")[1]) / 60
        closes_hour = int(end_s.split(":")[0]) + int(end_s.split(":")[1]) / 60
    return PlaceEvidence(
        place_id=place_id,
        name=name,
        destination="Chicago, IL" if city == "Chicago" else f"{city}, Portugal",
        category="museum",
        address=f"100 Main St, {city}",
        tags=("museum", "culture"),
        duration_min=duration_min,
        price_per_person=price_per_person,
        opening_hours_text=opening_hours,
        opens_hour=opens_hour,
        closes_hour=closes_hour,
        is_meal_venue=False,
        latitude=lat,
        longitude=lon,
        city=city,
        street="100 Main St",
        state="Illinois" if city == "Chicago" else "Lisbon",
        state_code="IL" if city == "Chicago" else "11",
        country="United States" if city == "Chicago" else "Portugal",
        country_code="US" if city == "Chicago" else "PT",
        result_type="poi",
        provenance=FactProvenance(source=source, source_ref=place_id, verified=True),
    )


def _brief(
    *,
    destination: str = "Chicago, IL",
    start: date = date(2027, 5, 1),
    end: date = date(2027, 5, 2),
    protected_commitments: tuple[ProtectedCommitment, ...] = (),
    interests: tuple[str, ...] = ("art", "architecture"),
) -> TripPlanningBrief:
    return TripPlanningBrief(
        trip_id="trip-pa05f",
        trip_name=f"{destination} Trip",
        destination=destination,
        currency="USD" if "Chicago" in destination else "EUR",
        start_date=start,
        end_date=end,
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=interests),
        protected_commitments=protected_commitments,
    )


def _skeleton_call(call_id: str, days: list[dict[str, Any]], objectives: list[str] | None = None) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{
            "id": call_id,
            "name": "update_planning_skeleton",
            "args": {
                "objectives": objectives or ["Build an editable first draft"],
                "days": days,
            },
        }],
    )


def _run(
    *,
    request: PlannerRequest,
    brief: TripPlanningBrief,
    places: tuple[PlaceEvidence, ...],
    responses: list[AIMessage],
    asynchronous: bool = False,
    routing_provider: Any = None,
    web_search_providers: tuple[Any, ...] = (),
    draft_first: bool = True,
    evidence_planning: bool = False,
    semantic_repair: bool = False,
):
    model = _ScriptedChatModel(responses=list(responses))
    kwargs = dict(
        model=model,
        trip_reader=_StaticTripReader(brief),
        place_reader=_StaticPlaceReader(places),
        geo_provider=_FrozenGeoProvider(places),
        routing_provider=routing_provider,
        web_search_providers=web_search_providers,
        exact_lookup_enabled=draft_first,
        planning_reliability_enabled=draft_first,
        controlled_draft_enabled=draft_first,
        evidence_planning_enabled=evidence_planning,
        semantic_repair_enabled=semantic_repair,
    )
    with network_fence() as blocked:
        result = (
            asyncio.run(run_planner_agent_async(request, **kwargs))
            if asynchronous
            else run_planner_agent(request, **kwargs)
        )
    assert not blocked, f"Unexpected external network attempt: {blocked}"
    return result


# ---------------------------------------------------------------------------
# S1: Chicago 2 days, 2 required places, reasonable self-paced duration estimates
# ---------------------------------------------------------------------------
def test_s1_chicago_two_days_provisional_draft_on_turn_one():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago", lat=41.8796, lon=-87.6237)
    p2 = _place("geoapify:chi_cac", "Chicago Architecture Center", lat=41.8877, lon=-87.6236)
    reqs = (
        GoalRequirement(kind="activity", subject="Art Institute of Chicago"),
        GoalRequirement(kind="activity", subject="Chicago Architecture Center"),
    )
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Plan two days in Chicago visiting both required cultural stops.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [
            {
                "day_date": "2027-05-01",
                "theme": "Art focus",
                "candidate_place_ids": ["geoapify:chi_art"],
                "activity_intents": [{
                    "place_id": "geoapify:chi_art",
                    "purpose": "Explore major galleries at a relaxed pace",
                    "priority": 3,
                    "estimated_duration_min": 150,
                    "uncertainty": "medium",
                }],
            },
            {
                "day_date": "2027-05-02",
                "theme": "Architecture focus",
                "candidate_place_ids": ["geoapify:chi_cac"],
                "activity_intents": [{
                    "place_id": "geoapify:chi_cac",
                    "purpose": "Learn Chicago architecture history",
                    "priority": 3,
                    "estimated_duration_min": 95,
                    "uncertainty": "medium",
                }],
            },
        ]),
        AIMessage(content="Created an editable two-day provisional draft."),
    ]
    res = _run(request=request, brief=_brief(), places=(p1, p2), responses=responses)
    assert res.draft_itinerary is not None
    assert res.status is PlannerOutcomeStatus.INCOMPLETE  # no false completion with unverified facts
    assert classify_result(res) == "provisional_draft"
    assert res.metrics.first_draft_turn == 1
    assert "update_draft_itinerary" not in res.metrics.tool_names_called
    acts = [a for d in res.draft_itinerary.days for a in d.activities]
    assert [a.place_id for a in acts] == ["geoapify:chi_art", "geoapify:chi_cac"]
    assert [a.duration_min for a in acts] == [150, 95]
    assert all(a.duration_source == "model_estimate" and a.duration_uncertainty == "medium" for a in acts)
    assert "Start times are proposals pending review." in res.assumptions


# ---------------------------------------------------------------------------
# S2: Missing price and opening hours -> provisional draft preserved, never free/open
# ---------------------------------------------------------------------------
def test_s2_missing_price_and_opening_hours_stay_explicitly_unknown():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago", price_per_person=None, opening_hours=None)
    reqs = (GoalRequirement(kind="activity", subject="Art Institute of Chicago"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit Art Institute of Chicago.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Museum visit",
                "priority": 3,
                "estimated_duration_min": 120,
                "uncertainty": "high",
            }],
        }]),
        AIMessage(content="Provisional draft ready; admission and hours remain unverified."),
    ]
    res = _run(request=request, brief=_brief(end=date(2027, 5, 1)), places=(p1,), responses=responses)
    assert res.draft_itinerary is not None
    assert res.status is PlannerOutcomeStatus.INCOMPLETE
    assert classify_result(res) == "provisional_draft"
    act = res.draft_itinerary.days[0].activities[0]
    assert act.price_per_person is None  # unknown price is NEVER treated as 0 / free
    assert "price" in act.unknown_fields
    assert "opening_hours" in act.unknown_fields


# ---------------------------------------------------------------------------
# S3: Route query timeout -> provisional draft preserved without crash or false completion
# ---------------------------------------------------------------------------
def test_s3_route_timeout_preserves_provisional_draft():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago", lat=41.8796, lon=-87.6237, duration_min=120, opening_hours="09:00-17:00", price_per_person=25.0)
    p2 = _place("geoapify:chi_cac", "Chicago Architecture Center", lat=41.8877, lon=-87.6236, duration_min=90, opening_hours="09:00-17:00", price_per_person=18.0)
    reqs = (
        GoalRequirement(kind="activity", subject="Art Institute of Chicago"),
        GoalRequirement(kind="activity", subject="Chicago Architecture Center"),
    )
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit both places in one day.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    routing = _TimeoutRoutingProvider(timeout=True)
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art", "geoapify:chi_cac"],
            "activity_intents": [
                {"place_id": "geoapify:chi_art", "purpose": "Morning museum", "priority": 3},
                {"place_id": "geoapify:chi_cac", "purpose": "Afternoon architecture", "priority": 3},
            ],
        }]),
        AIMessage(content="Provisional draft preserved despite route lookup timeout."),
    ]
    res = _run(
        request=request,
        brief=_brief(end=date(2027, 5, 1)),
        places=(p1, p2),
        responses=responses,
        routing_provider=routing,
        evidence_planning=True,
    )
    assert 1 <= routing.calls <= 2  # bounded by router retry policy, no infinite loop
    assert sum(1 for e in res.metrics.reliability_diagnostics
               if e.get("kind") == "research_result" and e.get("gap_kind") == "route") == 1
    assert res.draft_itinerary is not None
    assert res.status is PlannerOutcomeStatus.INCOMPLETE
    assert classify_result(res) == "provisional_draft"
    assert any(f.code == "ROUTE_EVIDENCE_MISSING" for f in res.validation.errors)


# ---------------------------------------------------------------------------
# S4: User has a fixed booked commitment -> never overwritten or overlapped
# ---------------------------------------------------------------------------
def test_s4_protected_booking_is_preserved_without_overlap():
    booking = ProtectedCommitment(
        item_id="booked:tour",
        day_date=date(2027, 5, 1),
        start_hour=10.0,
        duration_min=90,
        title="Booked River Cruise",
        place="Chicago Riverwalk",
        protection="booked",
        price_per_person=45.0,
        price_source="verified",
        currency="USD",
    )
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago", opening_hours="09:00-18:00")
    reqs = (GoalRequirement(kind="activity", subject="Art Institute of Chicago"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Fit Art Institute around our booked cruise.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Museum visit around fixed booking",
                "priority": 3,
                "preferred_start_hour": 10.0,
                "preferred_end_hour": 12.0,
                "estimated_duration_min": 120,
                "uncertainty": "medium",
            }],
        }]),
        AIMessage(content="Scheduled museum outside the booked cruise slot."),
    ]
    res = _run(
        request=request,
        brief=_brief(end=date(2027, 5, 1), protected_commitments=(booking,)),
        places=(p1,),
        responses=responses,
    )
    assert res.draft_itinerary is not None
    act = res.draft_itinerary.days[0].activities[0]
    # Must not overlap [10.0, 11.5]
    assert act.start_hour + act.duration_min / 60 <= 10.0 or act.start_hour >= 11.5
    assert not any(f.code == "PROTECTED_SCHEDULE_OVERLAP" for f in res.validation.errors)


# ---------------------------------------------------------------------------
# S5: Verified opening hours conflict with preferred window -> hours respected, tradeoff noted
# ---------------------------------------------------------------------------
def test_s5_verified_opening_hours_override_conflicting_preferred_window():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago", opening_hours="14:00-18:00")
    reqs = (GoalRequirement(kind="activity", subject="Art Institute of Chicago"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit Art Institute.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Prefer morning gallery visit",
                "priority": 3,
                "preferred_start_hour": 9.0,
                "preferred_end_hour": 11.0,
                "estimated_duration_min": 120,
                "uncertainty": "medium",
            }],
        }]),
        AIMessage(content="Adjusted start time to verified afternoon opening hours."),
    ]
    res = _run(request=request, brief=_brief(end=date(2027, 5, 1)), places=(p1,), responses=responses)
    assert res.draft_itinerary is not None
    act = res.draft_itinerary.days[0].activities[0]
    assert 14.0 <= act.start_hour and act.start_hour + act.duration_min / 60 <= 18.0
    assert not any(f.code == "OUTSIDE_OPENING_HOURS" for f in res.validation.errors)
    assert any("preferred time window" in t.lower() for t in res.tradeoffs)


# ---------------------------------------------------------------------------
# S6: User-specified duration -> preserved as user_provided; conflicting estimate rejected
# ---------------------------------------------------------------------------
def test_s6_user_specified_duration_preserved_and_model_override_rejected():
    p1 = _place(
        "geoapify:chi_art",
        "Art Institute of Chicago",
        duration_min=150,
        source=FactSourceKind.CADENSY_TRIP_STORE,
    )
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit Art Institute for our chosen 150 minutes.",
        budget=PlannerBudget(max_model_calls=5, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        AIMessage(content="", tool_calls=[{"id": "c0", "name": "search_places", "args": {"query": "Art Institute"}}]),
        # First attempt tries to override user-provided 150 min with 90 min -> rejected
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Museum visit",
                "priority": 3,
                "estimated_duration_min": 90,
                "uncertainty": "medium",
            }],
        }]),
        # Second attempt omits estimate -> respects user-provided 150 min
        _skeleton_call("c2", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Museum visit",
                "priority": 3,
            }],
        }]),
        AIMessage(content="Kept user-specified 150 minute stay."),
    ]
    res = _run(request=request, brief=_brief(end=date(2027, 5, 1)), places=(p1,), responses=responses)
    assert res.draft_itinerary is not None
    act = res.draft_itinerary.days[0].activities[0]
    assert act.duration_min == 150
    assert act.duration_source == "user_provided"
    assert act.duration_uncertainty is None
    assert res.semantic_plan["days"][0]["activities"][0]["duration_source"] == "user_provided"


# ---------------------------------------------------------------------------
# S7: Fixed activity with unknown length -> no fabricated estimate; semantic proposal only
# ---------------------------------------------------------------------------
def test_s7_unknown_fixed_activity_duration_returns_semantic_proposal_only():
    p1 = _place("geoapify:chi_tour", "Guided River Architecture Tour", duration_min=None)
    reqs = (GoalRequirement(kind="activity", subject="Guided River Architecture Tour"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Include the Guided River Architecture Tour.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_tour"],
            "activity_intents": [{
                "place_id": "geoapify:chi_tour",
                "purpose": "Fixed guided tour whose official duration is unknown",
                "priority": 3,
            }],
        }]),
        AIMessage(content="Cannot schedule fixed tour without verified session length."),
    ]
    res = _run(request=request, brief=_brief(end=date(2027, 5, 1)), places=(p1,), responses=responses)
    assert res.draft_itinerary is None
    assert res.status is PlannerOutcomeStatus.INCOMPLETE
    assert classify_result(res) == "semantic_proposal"
    assert res.semantic_plan["review_only"] is True
    assert res.semantic_plan["days"][0]["activities"][0]["duration_source"] == "unknown"
    assert "duration_missing" in res.semantic_plan["days"][0]["gaps"]


# ---------------------------------------------------------------------------
# S8: Place identity invalidated / conflicting -> blocked from completion and provisional tier
# ---------------------------------------------------------------------------
def test_s8_invalidated_place_identity_cannot_complete_or_count_as_provisional():
    from evals.planner.pa05d1_offline import fixture

    def driver(tools, ws, router, life, message):
        p = next(iter(ws.evidence_by_place_id))
        args = {
            "objectives": ["Visit"],
            "days": [{
                "day_date": "2027-05-01",
                "candidate_place_ids": [p],
                "activity_intents": [{
                    "place_id": p,
                    "purpose": "Visit",
                    "estimated_duration_min": 90,
                    "uncertainty": "medium",
                }],
            }],
        }
        assert tools["update_planning_skeleton"].invoke(args)["status"] == "skeleton_updated"
        assert ws.draft_itinerary is not None
        router.reject_exact_identity((p,))
        assert not ws.evidence_store.is_place_eligible(p)

    out = fixture(controlled=True, driver=driver)
    res = out["result"]
    assert res.status is PlannerOutcomeStatus.INCOMPLETE
    assert any(f.code == "INVALIDATED_ENTITY" for f in res.validation.errors)
    assert classify_result(res) not in {"completed", "verified_feasible", "provisional_draft"}
    assert res.semantic_plan is None or res.semantic_plan["days"][0]["activities"] == []


# ---------------------------------------------------------------------------
# S9: Model keeps researching without calling draft tools -> program builds draft on turn 1
# ---------------------------------------------------------------------------
def test_s9_repeated_research_without_draft_tool_still_produces_turn_one_draft():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago")
    reqs = (GoalRequirement(kind="activity", subject="Art Institute of Chicago"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit Art Institute of Chicago.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=5, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    web = _StaticWebSearchProvider(hits=())
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Art galleries",
                "priority": 3,
                "estimated_duration_min": 120,
                "uncertainty": "medium",
            }],
        }]),
        AIMessage(content="", tool_calls=[{"id": "c2", "name": "search_web", "args": {"query": "Art Institute of Chicago hours"}}]),
        AIMessage(content="", tool_calls=[{"id": "c3", "name": "search_web", "args": {"query": "Art Institute of Chicago tickets"}}]),
        AIMessage(content="Finished research; did not manually call update_draft_itinerary."),
    ]
    res = _run(
        request=request,
        brief=_brief(end=date(2027, 5, 1)),
        places=(p1,),
        responses=responses,
        web_search_providers=(web,),
        evidence_planning=True,
    )
    assert res.draft_itinerary is not None
    assert res.metrics.first_draft_turn == 1
    assert "update_draft_itinerary" not in res.metrics.tool_names_called
    assert "optimize_itinerary" not in res.metrics.tool_names_called
    assert classify_result(res) == "provisional_draft"


# ---------------------------------------------------------------------------
# S10: Main model call budget exhausted -> provisional draft still preserved
# ---------------------------------------------------------------------------
def test_s10_model_budget_exhausted_preserves_provisional_draft():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago")
    reqs = (GoalRequirement(kind="activity", subject="Art Institute of Chicago"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit Art Institute of Chicago.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=2, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    web = _StaticWebSearchProvider(hits=())
    responses = [
        _skeleton_call("c1", [{
            "day_date": "2027-05-01",
            "candidate_place_ids": ["geoapify:chi_art"],
            "activity_intents": [{
                "place_id": "geoapify:chi_art",
                "purpose": "Art galleries",
                "priority": 3,
                "estimated_duration_min": 135,
                "uncertainty": "medium",
            }],
        }]),
        # Second model call triggers another tool call and hits max_model_calls=2
        AIMessage(content="", tool_calls=[{"id": "c2", "name": "search_web", "args": {"query": "Art Institute of Chicago visitor guide"}}]),
    ]
    res = _run(
        request=request,
        brief=_brief(end=date(2027, 5, 1)),
        places=(p1,),
        responses=responses,
        web_search_providers=(web,),
        evidence_planning=True,
    )
    assert res.metrics.budget_exhausted is True
    assert res.status is PlannerOutcomeStatus.INCOMPLETE
    assert res.draft_itinerary is not None
    assert classify_result(res) == "provisional_draft"
    assert res.draft_itinerary.days[0].activities[0].duration_min == 135
    assert not any(f.code == "STALE_OPTIMIZATION_RESULT" for f in res.validation.errors)


# ---------------------------------------------------------------------------
# S11: Same place on different dates with different estimates -> date-scoped
# ---------------------------------------------------------------------------
def test_s11_same_place_different_dates_keeps_date_scoped_estimates():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago")
    reqs = (GoalRequirement(kind="activity", subject="Art Institute of Chicago"),)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Consider Art Institute on either day with different visit lengths.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [
            {
                "day_date": "2027-05-01",
                "candidate_place_ids": ["geoapify:chi_art"],
                "activity_intents": [{
                    "place_id": "geoapify:chi_art",
                    "purpose": "Short preview visit",
                    "priority": 1,
                    "estimated_duration_min": 60,
                    "uncertainty": "low",
                }],
            },
            {
                "day_date": "2027-05-02",
                "candidate_place_ids": ["geoapify:chi_art"],
                "activity_intents": [{
                    "place_id": "geoapify:chi_art",
                    "purpose": "Deep collection visit",
                    "priority": 3,
                    "estimated_duration_min": 180,
                    "uncertainty": "medium",
                }],
            },
        ]),
        AIMessage(content="Proposed date-scoped estimates."),
    ]
    res = _run(request=request, brief=_brief(), places=(p1,), responses=responses)
    assert res.draft_itinerary is not None
    assert not any(f.code == "INVALID_DURATION_ESTIMATE" for f in res.validation.errors)
    expected_by_day = {date(2027, 5, 1): (60, "low"), date(2027, 5, 2): (180, "medium")}
    scheduled = [(d.day_date, a) for d in res.draft_itinerary.days for a in d.activities]
    assert len(scheduled) == 1
    day_date, act = scheduled[0]
    assert (act.duration_min, act.duration_uncertainty) == expected_by_day[day_date]
    assert [d["activities"][0]["duration_min"] for d in res.semantic_plan["days"]] == [60, 180]


# ---------------------------------------------------------------------------
# S12: Sync vs Async runtime consistency
# ---------------------------------------------------------------------------
def test_s12_sync_and_async_runtime_produce_consistent_results():
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago")
    p2 = _place("geoapify:chi_cac", "Chicago Architecture Center")
    reqs = (
        GoalRequirement(kind="activity", subject="Art Institute of Chicago"),
        GoalRequirement(kind="activity", subject="Chicago Architecture Center"),
    )
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Two-day Chicago draft.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [
        _skeleton_call("c1", [
            {
                "day_date": "2027-05-01",
                "candidate_place_ids": ["geoapify:chi_art"],
                "activity_intents": [{
                    "place_id": "geoapify:chi_art",
                    "purpose": "Art",
                    "priority": 3,
                    "estimated_duration_min": 140,
                    "uncertainty": "medium",
                }],
            },
            {
                "day_date": "2027-05-02",
                "candidate_place_ids": ["geoapify:chi_cac"],
                "activity_intents": [{
                    "place_id": "geoapify:chi_cac",
                    "purpose": "Architecture",
                    "priority": 3,
                    "estimated_duration_min": 85,
                    "uncertainty": "low",
                }],
            },
        ]),
        AIMessage(content="Draft ready."),
    ]
    sync_res = _run(request=request, brief=_brief(), places=(p1, p2), responses=responses, asynchronous=False)
    async_res = _run(request=request, brief=_brief(), places=(p1, p2), responses=responses, asynchronous=True)

    def signature(r):
        return (
            r.status,
            classify_result(r),
            r.validation.is_valid,
            r.semantic_plan,
            [
                (d.day_date, a.place_id, a.start_hour, a.duration_min, a.duration_source, a.duration_uncertainty)
                for d in r.draft_itinerary.days
                for a in d.activities
            ],
        )

    assert signature(sync_res) == signature(async_res)


# ---------------------------------------------------------------------------
# S13: Independent non-Chicago city (Lisbon) -> zero Chicago hardcoding
# ---------------------------------------------------------------------------
def test_s13_non_chicago_city_lisbon_draft_first_e2e():
    p1 = _place("geoapify:lis_tile", "National Tile Museum", city="Lisbon", lat=38.7248, lon=-9.1136)
    p2 = _place("geoapify:lis_belem", "Belem Cultural Center", city="Lisbon", lat=38.6956, lon=-9.2083)
    reqs = (
        GoalRequirement(kind="activity", subject="National Tile Museum"),
        GoalRequirement(kind="activity", subject="Belem Cultural Center"),
    )
    request = PlannerRequest(
        trip_id="trip-lisbon",
        actor_membership_id="member-1",
        goal="Plan two relaxed cultural days in Lisbon.",
        requirements=reqs,
        public_requirements=reqs,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, research=ResearchBudget(max_place_queries=4)),
    )
    brief = _brief(destination="Lisbon, Portugal", interests=("tiles", "modern art"))
    responses = [
        _skeleton_call("c1", [
            {
                "day_date": "2027-05-01",
                "candidate_place_ids": ["geoapify:lis_tile"],
                "activity_intents": [{
                    "place_id": "geoapify:lis_tile",
                    "purpose": "Explore azulejo tile history",
                    "priority": 3,
                    "estimated_duration_min": 105,
                    "uncertainty": "medium",
                }],
            },
            {
                "day_date": "2027-05-02",
                "candidate_place_ids": ["geoapify:lis_belem"],
                "activity_intents": [{
                    "place_id": "geoapify:lis_belem",
                    "purpose": "Modern art exhibitions in Belem",
                    "priority": 3,
                    "estimated_duration_min": 110,
                    "uncertainty": "high",
                }],
            },
        ]),
        AIMessage(content="Lisbon provisional draft ready."),
    ]
    res = _run(request=request, brief=brief, places=(p1, p2), responses=responses)
    assert res.draft_itinerary is not None
    assert res.draft_itinerary.destination == "Lisbon, Portugal"
    assert classify_result(res) == "provisional_draft"
    acts = [a for d in res.draft_itinerary.days for a in d.activities]
    assert [(a.place_id, a.duration_min, a.duration_source) for a in acts] == [
        ("geoapify:lis_tile", 105, "model_estimate"),
        ("geoapify:lis_belem", 110, "model_estimate"),
    ]


# ---------------------------------------------------------------------------
# S14: Legacy default configuration compatibility (experimental flags default OFF)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("asynchronous", [False, True])
def test_s14_legacy_default_config_keeps_draft_first_disabled(asynchronous):
    p1 = _place("geoapify:chi_art", "Art Institute of Chicago", duration_min=120, opening_hours="09:00-17:00", price_per_person=25.0)
    request = PlannerRequest(
        trip_id="trip-pa05f",
        actor_membership_id="member-1",
        goal="Visit Art Institute.",
        budget=PlannerBudget(max_model_calls=3, max_tool_calls=8, research=ResearchBudget(max_place_queries=4)),
    )
    responses = [AIMessage(content="Legacy default run without draft-first.")]
    res = _run(
        request=request,
        brief=_brief(end=date(2027, 5, 1)),
        places=(p1,),
        responses=responses,
        asynchronous=asynchronous,
        draft_first=False,
    )
    assert res.semantic_plan is None
    assert res.draft_itinerary is None
    assert res.status is PlannerOutcomeStatus.INCOMPLETE
    assert res.metrics.reliability_diagnostics == ()
