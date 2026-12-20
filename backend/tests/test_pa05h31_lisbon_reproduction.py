"""Product-shaped synthetic Lisbon controls; NEVER replay the consumed Stage B run.

The historical journey retained custom interests, relaxed pace, one traveler,
zero route attempts and a generic blocked reason. The model responses, places,
constraint values (none here), and provider results below are reconstructed test
fixtures, not recovered original evidence. Actual Preferences V2, brief reader,
Planner, worker, eligibility, publication and current validation remain in use.
"""
from collections import Counter
from dataclasses import replace
import asyncio
import json
from threading import Event

import httpx
import pytest
from sqlalchemy import func, select

from app.agents.planner_agent.capabilities import CadensyPlaceCacheReader, SqlAlchemyTripFactsReader
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.workspace_eligibility import workspace_eligibility
from app.db.models import Plan, PlanItem, PlanningGenerationRun, TimeCard
from app.domain.plans import planner_integration as integration
from app.jobs.planning_generation import execute_claim, _phase
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion
from evals.planner.pa05g3_eval import (
    build_g31_scenarios, make_geoapify_mock_transport, _geo_feature,
    _extract_authorized_context_from_llm_body,
)
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_planner_pa04b_integration import product


# The dates and public preference shape match the retained product driver;
# the places are intentionally fictional and all market facts are synthetic.
INTERESTS = ["Local culture", "Food and cafes", "Scenic viewpoints and neighborhoods"]


def _scenario(mode):
    base = build_g31_scenarios()["G31-B"]
    if mode == "g31_custom_counterfactual":
        return base  # Earlier mock-provider fixture, NOT Stage B candidate evidence.
    categories = ("tourism.sights.castle", "heritage") if mode == "duration_missing" else ("entertainment.museum",)
    hours = "Mo-Su 01:00-02:00" if mode == "closed" else "Mo-Su 06:00-23:00"
    nplaces = 0 if mode == "empty_candidates" else 1 if mode == "insufficient_candidates" else 4
    features = tuple(_geo_feature(
        str(i), f"Synthetic Lisbon venue {i}" if mode in {"filtered_candidates", "ordinary_general"} else f"Synthetic Local Culture venue {i}",
        city="Lisbon", country="Portugal", country_code="pt",
        lat=38.71 + i * .001, lon=-9.13 - i * .001, categories=categories,
        address_line1=f"Synthetic address {i}", address_line2="Fixture", opening_hours=hours,
    ) for i in range(nplaces))
    coords = [(round(f["properties"]["lat"], 4), round(f["properties"]["lon"], 4)) for f in features]
    routes = {(*a, *b): (400.0, 300.0) for a in coords for b in coords if a != b}
    return replace(base, place_features=features, route_matrix=routes)


def _script(mode, observations):
    def model(request):
        turn = observations["model_calls"] = observations["model_calls"] + 1
        ctx = _extract_authorized_context_from_llm_body(request.content)
        if turn == 1:
            observations["visible_candidates"] = tuple(c["place_id"] for c in ctx.get("optional_shortlist", ()))

        refs = observations["visible_candidates"]
        # Capture actual wire ToolMessages to prove the recovery contract, not
        # merely the Python return value before serialization.
        if mode in {"submit_before_draft", "submit_recovered"}:
            for msg in json.loads(request.content).get("messages", []):
                if msg.get("role") != "tool":
                    continue
                try:
                    value = json.loads(msg["content"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(value, dict) and value.get("reason_code") == "DRAFT_NOT_READY":
                    observations["readiness_feedback"] = value["draft_status"]
        if mode == "no_proposal":
            return _mock_chat_completion(content="Stopped without planning.")
        if mode in {"invalid_tools", "invalid_after_draft"} and (mode == "invalid_tools" or turn > 1):
            response = _mock_chat_completion(tool_calls=[{"id": f"invalid-{turn}", "name": "update_planning_skeleton", "args": {}}]).json()
            response["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = '{"days": ['
            return httpx.Response(200, json=response)
        if mode == "call_limit" or (mode == "call_limit_with_draft" and turn > 1):
            return _mock_chat_completion(tool_calls=[{"id": f"brief-{turn}", "name": "get_trip_planning_brief", "args": {}}])
        if (turn == 1 and mode not in {"submit_before_draft", "submit_recovered"}) or (
                turn == 2 and mode == "submit_recovered"):
            if mode == "submit_recovered":
                assert observations["readiness_feedback"]["next_action"] == "submit_skeleton"
            count = 2 if mode in {"multi_activity", "missing_route"} else 1
            days = []
            for day in (1, 2):
                activities = []
                for ref in refs[(day-1)*count:day*count]:
                    activity = {"id": ref, "purpose": "Synthetic visit", "priority": 2}
                    if mode not in {"duration_missing", "category_fallback"}:
                        activity.update(duration=60, uncertainty="medium")
                    activities.append(activity)
                days.append({"day": day, "activities": activities})
            return _mock_chat_completion(tool_calls=[{"id": "skeleton", "name": "update_planning_skeleton", "args": {"days": days}}])
        if turn <= 2:
            status = "needs_clarification" if mode == "clarification_after_draft" else "incomplete"
            return _mock_chat_completion(tool_calls=[{"id": "submit", "name": "submit_planner_outcome",
                "args": {"status": status, "summary": "Synthetic outcome"}}])
        return _mock_chat_completion(content="Stopped.")
    return model


def _new_trip(product, mode):
    factory, client, headers, _, _ = product
    new_headers = {"Authorization": headers["Authorization"]}
    with network_fence() as blocked:
        response = client.post("/api/trips", headers=new_headers, json={
            "name": "Synthetic Lisbon journey", "destination": "Lisbon", "preferred_start_date": "2027-06-12",
            "preferred_end_date": "2027-06-13", "expected_group_size": 1, "currency": "EUR",
        })
        assert response.status_code == 200, response.text
        trip = response.json()
        new_headers["X-Trip-Id"] = trip["id"]
        selections = ([{"kind": "general", "semantic_key": "general_culture", "label": "Culture"}]
                      if mode == "ordinary_general" else [{"kind": "custom", "label": name} for name in INTERESTS])
        prefs = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=new_headers, json={
            "currency": "EUR", "travel_style": "Relaxed", "top_interests": [s["label"] for s in selections],
            "interest_selections": selections,
            "hard_constraints_confirmation": "none",
        })
        assert prefs.status_code == 200, prefs.text
        brief = SqlAlchemyTripFactsReader(factory).read_trip_brief(
            trip_id=trip["id"], actor_membership_id=trip["membership_id"])
        assert brief.participant_count == 1 and not brief.hard_constraints
        assert tuple(brief.planned_dates) == (brief.start_date, brief.end_date)
        assert brief.member_preferences[0].submitted
        assert [s["label"] for s in brief.member_preferences[0].interest_selections] == [s["label"] for s in selections]
        assert "relaxed" in {s.lower() for s in brief.soft_preferences.travel_styles}
    assert not blocked
    return factory, client, new_headers, trip, None


@pytest.mark.parametrize("mode", [
    "no_proposal", "submit_before_draft", "submit_recovered", "duration_missing", "category_fallback", "one_per_day",
    "multi_activity", "empty_candidates", "insufficient_candidates", "filtered_candidates", "missing_route",
    "closed", "invalid_tools", "invalid_after_draft", "clarification_after_draft", "call_limit",
    "call_limit_with_draft", "g31_custom_counterfactual", "ordinary_general",
])
def test_lisbon_product_failure_matrix(product, monkeypatch, mode):
    product = _new_trip(product, mode)
    factory, client, headers, trip, _ = product
    scenario = _scenario(mode)
    provider = make_geoapify_mock_transport(scenario, fail_routing_mode="unavailable" if mode == "missing_route" else None)
    HTTP = Counter()
    def provider_handler(request):
        HTTP[request.url.path] += 1
        return provider.handle_request(request)
    transport = httpx.MockTransport(provider_handler)
    observations = {"model_calls": 0, "visible_candidates": (), "handoffs": [], "progress_tools": []}
    async_http = httpx.AsyncClient(transport=httpx.MockTransport(_script(mode, observations)))
    sync_http = httpx.Client(transport=httpx.MockTransport(_script(mode, observations)))
    def compose(f):
        return dict(model=build_deepseek_chat_model(api_key="synthetic", http_client=sync_http,
            http_async_client=async_http), trip_reader=SqlAlchemyTripFactsReader(f),
            place_reader=CadensyPlaceCacheReader(f),
            geo_provider=GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=transport, async_transport=transport),
            routing_provider=GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=transport, async_transport=transport),
            **integration.product_planner_options())
    original = integration.run_planner_agent_async
    async def observe(*args, **kwargs):
        # Transparent observation only: pass every candidate to the original sink.
        for k in ("internal_candidate_sink", "internal_provisional_sink"):
            sink = kwargs[k]
            def traced(candidate, sink=sink, k=k):
                observations["handoffs"].append((k, candidate))
                sink(candidate)
            kwargs[k] = traced
        observer = kwargs["observer"]
        progress = observer.progress
        def traced_progress(tool):
            observations["progress_tools"].append(tool)
            return progress(tool)
        observer.progress = traced_progress
        result = await original(*args, **kwargs)
        observations["result"] = result
        return result
    monkeypatch.setattr(integration, "compose_next", compose)
    monkeypatch.setattr(integration, "run_planner_agent_async", observe)
    try:
        with network_fence() as blocked:
            admitted = enqueue(product, "lisbon-matrix-001")
            job = claim(factory)
            assert job[0] == admitted["run_id"]
            execute_claim(factory, job, "worker-one", Event())
    finally:
        sync_http.close()
        asyncio.run(async_http.aclose())
    assert not blocked
    result = observations["result"]
    events = result.metrics.reliability_diagnostics
    route_count = HTTP["/v1/routing"]
    public = client.get(f"/api/trips/{trip['id']}/generation-runs/current", headers=headers).json()
    with factory() as db:
        row = db.get(PlanningGenerationRun, admitted["run_id"])
        plan = db.get(Plan, trip["plan_id"])
        counts = tuple(db.scalar(select(func.count()).select_from(t).where(t.plan_id == plan.id)) for t in (PlanItem, TimeCard))
        metrics, state = dict(row.metrics or {}), row.state
        publication = plan.planning_publication
        assert public["state"] == state
        assert (publication is not None and bool(plan.workspace_cards_initialized)) == (state == "succeeded")
    assert HTTP["/v1/geocode/search"] == 1 and HTTP["/v2/places"] == 4
    assert observations["model_calls"] == result.metrics.main_model_attempts
    # Evidence from the actual runtime, candidate sinks and authoritative rows.
    # Used only for test failures / offline test output, not as public diagnostics.
    evidence = (mode, state, result.status.value, result.metrics.termination_reason.value,
        result.metrics.termination_detail, counts, route_count, len(observations["handoffs"]),
        [e for e in events if e.get("kind") in {"readiness", "candidate_rejected", "draft_installed", "deferred"}],
        [e.code for e in result.validation.findings], metrics)
    print("Lisbon synthetic matrix:", mode, state, result.status.value,
          result.metrics.termination_reason.value, "cards", counts[0],
          "model attempts", observations["model_calls"], "routing attempts", route_count,
          "handoffs", len(observations["handoffs"]), "validation codes", [e.code for e in result.validation.findings])
    # The trusted generation-run record—not the external status—must separate
    # these otherwise indistinguishable failures without retaining private data.
    attribution = metrics["stage_attribution"]
    assert attribution["candidate_handoffs"] == len(observations["handoffs"]), evidence
    assert attribution["inputs_loaded"] and attribution["discovery_completed"], evidence
    assert attribution["shortlist_count"] == len(observations["visible_candidates"]), evidence
    assert attribution["termination_reason"] == result.metrics.termination_reason.value, evidence
    assert attribution["termination_detail"] == result.metrics.termination_detail, evidence
    assert attribution["draft_installed"] is (result.draft_itinerary is not None), evidence
    assert metrics["main_attempts"] == observations["model_calls"]
    assert metrics["provider_http_attempts"] == sum(HTTP.values()), evidence
    assert metrics["provider_calls"] > 0 and metrics["provider_call_ms"] > 0, evidence
    assert metrics["validation_calls"] > 0 and metrics["validation_call_ms"] > 0, evidence
    assert metrics["provider_wall_ms"] <= metrics["provider_call_ms"], evidence
    assert "stage_attribution" not in public and "metrics" not in public
    expected_failure = {
        "no_proposal": "no_semantic_proposal",
        "submit_before_draft": "no_semantic_proposal",
        "duration_missing": "duration_unresolved",
        "empty_candidates": "shortlist_empty",
        "insufficient_candidates": "workspace_rejected",
        "missing_route": "workspace_rejected",
        "closed": "optimization_rejected",
        "invalid_tools": "tool_recovery_exhausted",
        "invalid_after_draft": "tool_recovery_exhausted",
        "clarification_after_draft": "handoff_not_eligible",
        "call_limit": "no_semantic_proposal",
    }
    if mode in expected_failure:
        assert attribution["failure_reason"] == expected_failure[mode], evidence
    else:
        assert attribution["last_observed_stage"] == "authoritative_persistence", evidence
        assert attribution["workspace_eligible"] and attribution["publication_validated"], evidence
        assert metrics["optimization_calls"] > 0 and metrics["optimization_call_ms"] > 0, evidence
    if state != "succeeded":
        assert counts == (0, 0), evidence
    else:
        assert counts[0] > 0 and counts[0] == counts[1], evidence
        current = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers)
        assert current.status_code == 200 and not current.json()["approval_complete"]
        assert current.json()["validation_status"] == "passed", current.json()
        assert client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers).status_code == 200

    if mode in {"no_proposal", "submit_before_draft", "duration_missing", "empty_candidates", "invalid_tools", "call_limit"}:
        assert state != "succeeded" and result.draft_itinerary is None, evidence
        assert not observations["handoffs"] and route_count == 0, evidence
    if mode == "submit_before_draft":
        assert attribution["outcome_submitted"] and not attribution["draft_installed"], evidence
        assert state == "blocked" and public["safe_reason_code"] == "PLANNING_BLOCKED", evidence
        assert attribution["outcome_submission_attempted"]
        assert "submit_planner_outcome" in observations["progress_tools"]
        assert _phase("submit_planner_outcome") is None
        assert observations["readiness_feedback"]["reason"] == "missing_skeleton"
        assert observations["readiness_feedback"]["next_action"] == "submit_skeleton"
        assert sum(e.get("kind") == "readiness_repair_requested" for e in events) == 1
    if mode == "submit_recovered":
        assert observations["readiness_feedback"]["reason"] == "missing_skeleton"
        assert sum(e.get("kind") == "readiness_repair_requested" for e in events) == 1
        assert any(e.get("kind") == "readiness_repair_response" for e in events)
        assert state == "succeeded", evidence
    if mode == "duration_missing":
        assert any(e.get("missing_duration", 0) > 0 for e in events), evidence
        assert attribution["readiness_missing_duration"] == 2, evidence
    if mode in {"empty_candidates", "filtered_candidates", "g31_custom_counterfactual"}:
        # Historical #187 evidence is unchanged. Current implementation
        # counterfactual uses the identical eligible/retrieved fixture.
        funnel = next(e for e in events if e.get("kind") == "discovery_funnel")
        assert funnel["strict_shortlist"] == 0 and funnel["verified_matches"] == 0
        if mode == "empty_candidates":
            assert not observations["visible_candidates"] and funnel["shortlist"] == 0
            assert funnel["eligible"] == 0
        else:
            assert 0 < funnel["shortlist"] <= 4 and state == "succeeded", evidence
            assert funnel["shortlist"] == funnel["potential_matches"] + funnel["neutral_fallbacks"]
            assert len(observations["visible_candidates"]) == funnel["shortlist"]
            if mode == "filtered_candidates":
                assert funnel["eligible"] == attribution["eligible_candidates"] == 4
            print("Synthetic Lisbon strict/current funnel:", mode, funnel)
    if mode in {"invalid_tools", "invalid_after_draft"}:
        assert result.metrics.termination_reason.value == "invalid_tool_call_unrecovered", evidence
        assert observations["model_calls"] == (3 if mode == "invalid_after_draft" else 2), evidence
        assert state == "blocked" and not observations["handoffs"], evidence
        if mode == "invalid_after_draft":
            assert result.draft_itinerary is not None and "draft_installed" in {e.get("kind") for e in events}
    if mode in {"call_limit", "call_limit_with_draft"}:
        assert result.metrics.termination_detail == "main_model_call_limit", evidence
        assert observations["model_calls"] == 12
        if mode == "call_limit_with_draft":
            assert state == "succeeded" and "model_call_limit" in publication["review_categories"], evidence
    if mode in {"one_per_day", "category_fallback", "multi_activity", "ordinary_general",
                "submit_recovered", "filtered_candidates", "g31_custom_counterfactual"}:
        assert state == "succeeded", evidence
        draft = result.draft_itinerary
        assert draft and len(draft.days) == 2
        assert all(d.activities for d in draft.days), evidence
        if mode == "multi_activity":
            assert route_count > 0 and counts[0] >= 3, evidence
        else:
            assert counts == (2, 2) and route_count == 0, evidence
    if mode in {"missing_route", "insufficient_candidates"}:
        assert state == "blocked" and result.draft_itinerary is not None and len(observations["handoffs"]) == 1, evidence
        candidate = observations["handoffs"][0][1]
        verdict = workspace_eligibility(candidate, candidate.brief)
        assert not verdict.eligible
        if mode == "missing_route":
            assert route_count > 0 and "ROUTE_EVIDENCE_REQUIRED" in verdict.blocking_codes, (verdict, evidence)
            assert attribution["eligibility_blockers"] == ["ROUTE_EVIDENCE_REQUIRED"], evidence
            assert attribution["route_evidence_missing"] and metrics["provider_http_failures"] >= route_count, evidence
        else:
            assert route_count == 0 and "EMPTY_DAY" in verdict.blocking_codes, (verdict, evidence)
            assert attribution["eligibility_blockers"] == ["EMPTY_DAY"], evidence
    if mode == "closed":
        assert state == "blocked" and result.draft_itinerary is None and not observations["handoffs"], evidence
        assert any(e.get("kind") == "candidate_rejected" and e.get("optimization_status") == "infeasible"
                   for e in events), evidence
    if mode == "clarification_after_draft":
        assert state != "succeeded" and result.draft_itinerary is not None, evidence
        assert not observations["handoffs"]
