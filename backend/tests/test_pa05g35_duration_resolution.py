"""Duration provenance and offline draft progression regressions."""
import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from app.agents.planner_agent.contracts import (
    ActivityIntent, FactProvenance, FactSourceKind, PlaceEvidence,
)
from app.agents.planner_agent.duration_resolution import category_duration, resolve_duration
from app.agents.planner_agent.draft_progression import DraftProgression
from app.agents.planner_agent.semantic_refs import SemanticPlaceRefs
from evals.planner import pa05g3_eval as shared
from evals.planner import pa05g35_duration_eval as replay
from evals.planner.pa05e21_graph import network_fence


def place(category=None, **kwargs):
    return PlaceEvidence(place_id="p", name="Place", destination="City", category=category,
                         address=None, latitude=40, longitude=-8, price_per_person=None,
                         duration_min=None, opens_hour=None, closes_hour=None,
                         opening_hours_text=None, is_meal_venue=False, **kwargs)


@pytest.mark.parametrize(("category", "minutes"), [
    ("large_museum", 120), ("entertainment.museum", 90),
    ("entertainment.culture.gallery", 60), ("architecture_exterior", 25),
    ("public_landmark", 30), ("tourism.attraction.viewpoint", 30),
    ("leisure.park", 45), ("historic_neighborhood", 75),
    ("catering.restaurant", 75), ("catering.cafe", 40), ("public_market", 60),
])
def test_supported_categories(category, minutes):
    p = place(category)
    assert category_duration(p) == minutes
    r = resolve_duration(p)
    assert (r.minutes, r.source, r.uncertainty) == (minutes, "category_estimate", "high")
    assert p.duration_min is None


@pytest.mark.parametrize(("category", "tags", "kind"), [
    ("tourism.tour", (), "unknown"), ("catering.restaurant", ("reservation",), "unknown"),
    ("leisure.park", ("cruise",), "unknown"), ("entertainment.museum", (), "fixed"),
    ("entertainment.culture.theatre", (), "unknown"), ("transport", (), "unknown"),
    ("building.historic", (), "unknown"), ("entertainment", (), "unknown"),
    ("catering", (), "unknown"), ("commercial.marketplace", (), "unknown"),
    ("tourism.sights", (), "unknown"), ("museum", ("restaurant",), "unknown"),
    ("museum", ("catering",), "unknown"), ("restaurant", ("booked_activity",), "unknown"),
])
def test_no_unsafe_fallback(category, tags, kind):
    assert resolve_duration(place(category, tags=tags, duration_type=kind)) is None


def test_precedence_and_untrusted_evidence():
    p = place("museum")
    intent = ActivityIntent("p", "Art", estimated_duration_min=150, uncertainty="medium")
    assert resolve_duration(p, intent).source == "model_estimate"
    assert resolve_duration(p, intent).minutes == 150
    assert resolve_duration(replace(p, duration_min=110), intent).source == "place_fact"
    user = replace(p, duration_min=105, provenance=FactProvenance(FactSourceKind.CADENSY_TRIP_STORE, "trip"))
    assert resolve_duration(user, intent).source == "user_provided"
    assert resolve_duration(replace(p, duration_type="fixed"), intent) is None
    assert resolve_duration(replace(p, provenance=FactProvenance(
        FactSourceKind.GEOAPIFY_PLACES, "unverified", verified=False)), intent) is None
    assert resolve_duration(p, replace(intent, estimated_duration_min=True)).source == "category_estimate"


def test_readiness_feedback_is_scoped_and_repair_is_bounded():
    p = place("unclassified", duration_type="self_paced")
    ws = SimpleNamespace(draft_itinerary=None, semantic_place_refs=SemanticPlaceRefs({"P01": "p"}),
                         evidence_by_place_id={"p": p},
                         evidence_store=SimpleNamespace(is_place_eligible=lambda _: True))
    life = SimpleNamespace(model_usage=SimpleNamespace(main_model_attempts=1),
                           clock=SimpleNamespace(elapsed_ms=lambda: 0))
    progression = DraftProgression(ws, life, None, SimpleNamespace())
    progression.open = lambda: True
    progression.duration_gaps = {"p"}
    events = [{"kind": "readiness", "missing_duration": 1}]
    first = progression.draft_status(events)
    assert first["reason"] == "missing_visit_durations"
    assert first["affected_refs"] == ["P01"] and first["next_action"] == "provide_duration_estimates"
    assert progression.draft_status(events)["next_action"] == "report_unresolved"
    ws.evidence_by_place_id["p"] = replace(p, duration_type="fixed")
    assert progression.draft_status(events)["reason"] == "missing_fixed_duration"
    assert progression.draft_status(events)["next_action"] == "report_unresolved"
    ws.draft_itinerary = SimpleNamespace(days=[SimpleNamespace(activities=[1])])
    ws.last_validation = SimpleNamespace(is_valid=True)
    assert progression.draft_status(events)["preserved_existing"]


def test_frozen_public_reproduction():
    with network_fence() as blocked:
        a, b, c = (replay.run_arm("G31-A", arm) for arm in "ABC")
    assert not blocked
    assert a["readiness"]["missing_duration"] == 6 and not a["installed"]
    assert b["installed"] and b["required_anchors_preserved"] and b["verified_route_legs"] > 0
    assert b["model_duration_count"] == 6
    assert c["category_duration_count"] == 0 and not c["installed"]
    assert c["model_visible_feedback"][0]["draft_status"]["reason"] == "external_evidence_gap"


def test_fixed_and_mixed_controls_through_real_runtime():
    with network_fence() as blocked:
        fixed = replay.run_arm("G31-B", "D")
        mixed = replay.run_arm("G31-B", "E")
    assert not blocked
    assert not fixed["installed"] and fixed["readiness"]["missing_fixed"] == 2
    assert fixed["model_visible_feedback"][0]["draft_status"]["reason"] == "missing_fixed_duration"
    assert mixed["installed"] and mixed["verified_route_legs"] > 0
    assert mixed["readiness"]["duration_sources"] == {
        "place_fact": 1, "model_estimate": 1, "category_estimate": 1}
    assert mixed["unresolved_duration_count"] == 2
    assert any(row["duration_source"] == "category_estimate" for row in mixed["itinerary"])
    assert "UNFILLED_PLANNING_NEEDS" in mixed["validation_findings"]
    assert mixed["outcome_tier"] == "provisional_draft"


def test_positive_control_through_real_adapters(monkeypatch):
    from app.agents.planner_agent import PlannerRequest, PlannerBudget, build_deepseek_chat_model, run_planner_agent
    from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
    from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
    from evals.planner.pa05g1_cases import FrozenPlaceReader, FrozenTripReader

    scenario = shared.build_g31_scenarios()["G31-B"]
    seen = []
    tamper_checks = []
    original_validate = DraftProgression._validate
    def validate_with_tamper_check(self, problem, draft, **kwargs):
        for day_index, day in enumerate(draft.days):
            for index, activity in enumerate(day.activities):
                if activity.duration_source != "category_estimate":
                    continue
                for altered in (replace(activity, duration_min=activity.duration_min + 5),
                                replace(activity, duration_source="place_fact")):
                    activities = list(day.activities)
                    activities[index] = altered
                    days = list(draft.days)
                    days[day_index] = replace(day, activities=tuple(activities))
                    report = original_validate(self, problem, replace(draft, days=tuple(days)), **kwargs)
                    tamper_checks.append({f.code for f in report.errors})
                return original_validate(self, problem, draft, **kwargs)
        return original_validate(self, problem, draft, **kwargs)
    monkeypatch.setattr(DraftProgression, "_validate", validate_with_tamper_check)

    def omit_durations(response):
        payload = response.json()
        for choice in payload["choices"]:
            for call in choice["message"].get("tool_calls") or ():
                if call["function"]["name"] == "update_planning_skeleton":
                    args = json.loads(call["function"]["arguments"])
                    for day in args["days"]:
                        for activity in day["activities"]:
                            activity.pop("duration", None)
                    call["function"]["arguments"] = json.dumps(args)
        return httpx.Response(200, json=payload)

    inner = shared.make_dynamic_deepseek_mock_transport(scenario)
    async def model(request):
        seen.append(json.loads(request.content))
        return omit_durations(await inner.handle_async_request(request))

    ledger = shared.SharedExecutionLedger(shared.LIVE_BUDGET)
    gate = shared.G3CostAndWireGate(ledger=ledger, max_total_calls=3, max_case_calls=3, max_spend_usd=.2)
    geo = shared.make_geoapify_mock_transport(scenario)
    with network_fence() as blocked:
        evidence, result = shared._execute_one_case(
            scenario=scenario, ledger=ledger, model_gate=gate, deepseek_key="offline-deepseek-key",
            places_key="offline-geoapify-key", routing_key="offline-geoapify-key",
            provider_sync_transport=geo, provider_async_transport=geo,
            model_async_transport=httpx.MockTransport(model))
    assert not blocked and evidence["error"] is None
    assert result.draft_itinerary
    activities = [a for d in result.draft_itinerary.days for a in d.activities]
    assert any(a.duration_source == "category_estimate" for a in activities)
    assert any("INVALID_DURATION_ESTIMATE" in codes for codes in tamper_checks)
    assert any("CONFLICTING_DURATION_FACT" in codes for codes in tamper_checks)
    assert evidence["routes"]["verified_route_legs"] > 0
    assert len(seen) <= 3
    first = json.dumps(seen[0])
    assert "recommend_editable_duration" in first and "geoapify:" not in first
    assert "Submit compact days directly" in first
    sync_inner = shared.make_dynamic_deepseek_mock_transport(scenario)
    def sync_model(request):
        return omit_durations(sync_inner.handle_request(request))
    geo = shared.make_geoapify_mock_transport(scenario)
    request = PlannerRequest(trip_id=scenario.brief.trip_id, actor_membership_id="eval-member",
        goal=scenario.goal, requirements=scenario.requirements, public_requirements=scenario.requirements,
        public_planning_interests=scenario.public_planning_interests,
        budget=PlannerBudget(max_model_calls=3, max_tool_calls=12, recursion_limit=120))
    with network_fence() as blocked, httpx.Client(transport=httpx.MockTransport(sync_model)) as client:
        chat = build_deepseek_chat_model(api_key="offline-deepseek-key", model_name="deepseek-flash",
            base_url=shared.ENDPOINT, http_client=client, max_output_tokens=2048, thinking_mode="disabled")
        sync = run_planner_agent(request, model=chat, trip_reader=FrozenTripReader(scenario.brief),
            place_reader=FrozenPlaceReader(()),
            geo_provider=GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=geo, async_transport=geo),
            routing_provider=GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=geo, async_transport=geo),
            **shared.RUNTIME_OPTIONS)
    assert not blocked and sync.draft_itinerary
    def schedule(draft):
        return [(d.day_date, a.place_id, a.start_hour, a.duration_min, a.duration_source)
                for d in draft.days for a in d.activities]
    assert schedule(sync.draft_itinerary) == schedule(result.draft_itinerary)
