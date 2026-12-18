import asyncio
from dataclasses import replace
import json

import httpx
import pytest

from app.agents.planner_agent.contracts import LifecycleConfig, PlannerBudget, ResearchBudget
from app.agents.planner_agent import runtime
from evals.planner.pa05d1_offline import NAMES, comparison, fixture


@pytest.mark.parametrize("asynchronous", [False, True])
def test_pre_resolution_and_cache_reuse(asynchronous):
    seen = {}
    def driver(tools, ws, router, life, message):
        seen["ids"] = tuple(ws.evidence_by_place_id)
        seen["message"] = message
        seen["repeat"] = tools["get_place_details"].invoke({"candidate_name": NAMES[0]})
        seen["queries"] = router.usage.place_queries
        seen["hits"] = router.usage.cache_hits
    out = fixture(asynchronous=asynchronous, driver=driver)
    assert len(seen["ids"]) == 2 and seen["repeat"]["navigable"]
    assert seen["queries"] == 2 and seen["hits"] >= 1
    assert "Required public entity resolution" in seen["message"]
    assert out["http_requests"] == 2


@pytest.mark.parametrize("asynchronous", [False, True])
def test_budget_priority_and_deduplication(asynchronous):
    budget = replace(PlannerBudget(), research=replace(ResearchBudget(), max_place_queries=1))
    out = fixture(names=(NAMES[0], NAMES[0], NAMES[1]), budget=budget,
                  asynchronous=asynchronous, driver=lambda *a: None)
    events = out["metrics"].reliability_diagnostics
    resolutions = [e for e in events if e["kind"] == "required_resolution"]
    assert out["resolved"] == out["place_queries"] == out["http_requests"] == 1
    assert [e["status"] for e in resolutions] == ["resolved", "budget_exceeded"]


def test_only_authorized_public_activities_and_private_collisions():
    seen = {}
    def driver(tools, ws, router, life, message):
        seen["ids"] = tuple(ws.evidence_by_place_id)
        seen["message"] = message
        seen["first"] = tools["search_web"].invoke({"query": "secret hobby opening hours"})
        seen["repeat"] = tools["search_web"].invoke({"query": "  SECRET hobby opening hours  "})
        seen["public"] = tools["search_web"].invoke({"query": "Civic Museum opening hours"})
    out = fixture(public=(0, 2), private_interests=("Civic Museum", "secret hobby"), driver=driver)
    assert len(seen["ids"]) == 1 and "Harbor Library" not in seen["message"]
    assert seen["first"]["reason_code"] == "PRIVACY_REJECTION"
    assert seen["repeat"]["reason_code"] == "REPEATED_BLOCKED_REQUEST"
    assert seen["public"]["status"] != "blocked"
    diagnostics = json.dumps(out["metrics"].reliability_diagnostics)
    assert "secret hobby" not in diagnostics.casefold() and "Civic Museum" not in diagnostics


@pytest.mark.parametrize("mode", ["ambiguous", "missing", "timeout"])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_unresolved_identity_does_not_fall_back(mode, asynchronous):
    def handler(req):
        if req.url.params.get("type") == "city":
            pytest.fail("No broad discovery fallback")
        if mode == "timeout":
            raise httpx.ReadTimeout("synthetic", request=req)
        if mode == "missing":
            return httpx.Response(200, json={"results": []})
        name = req.url.params["text"].split(", ")[0]
        row = {"place_id": "one", "name": name, "city": "Harbor City", "country": "Exampleland",
               "street": "Main Road", "formatted": "1 Main Road, Harbor City, Exampleland",
               "lat": 40, "lon": -70, "result_type": "building"}
        return httpx.Response(200, json={"results": [row, dict(row, place_id="two")]})
    out = fixture(names=NAMES[:1], handler=handler, asynchronous=asynchronous, driver=lambda *a: None)
    statuses = [e["status"] for e in out["metrics"].reliability_diagnostics
                if e["kind"] == "required_resolution"]
    assert statuses == [{"ambiguous": "ambiguous", "missing": "missing_identity_evidence",
                         "timeout": "provider_timeout"}[mode]]
    assert out["resolved"] == 0 and out["http_requests"] == 1


def test_identity_invalidation_after_pre_resolution():
    seen = {}
    def driver(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        router.reject_exact_identity((pid,))
        seen["detail"] = tools["get_place_details"].invoke({"place_id": pid})
        seen["draft"] = tools["update_draft_itinerary"].invoke(
            {"stops": [{"day": 1, "place_id": pid, "start_hour": 9}]})
    out = fixture(driver=driver)
    assert seen["detail"]["status"] == "invalidated"
    assert seen["draft"]["status"] != "draft_updated"
    assert not out["final_valid"]


def test_missing_facts_never_complete():
    out = fixture(variant="C")
    assert out["first_draft_turn"] == 10
    assert out["final_valid"]  # candidate validity alone does not satisfy facts
    assert out["completion"] == "incomplete"
    assert out["validation_tool_calls"] == 1


def test_discovery_starvation_and_comparison():
    a, b, c = comparison()
    assert [x["resolved"] for x in (a, b, c)] == [0, 2, 2]
    assert [x["place_queries"] for x in (a, b, c)] == [6, 6, 6]
    assert a["fallback_queries"] == 3
    assert b["first_draft_turn"] == 12 and c["first_draft_turn"] == 10
    assert b["duplicates_prevented"] == c["duplicates_prevented"] == 3
    assert c["validation_tool_calls"] == 1
    assert all(x["completion"] == "incomplete" for x in (a, b, c))


def test_cancel_during_pre_resolution():
    event = asyncio.Event()
    def handler(req):
        event.set()
    out = fixture(asynchronous=True, cancel_event=event, handler=handler, driver=lambda *a: None)
    assert out["metrics"].termination_reason.value == "caller_cancelled"
    assert out["http_requests"] <= 1
    assert out["metrics"].cleanup_completed


def test_deadline_during_pre_resolution():
    import time
    budget = replace(PlannerBudget(), lifecycle=LifecycleConfig(overall_deadline_seconds=.12,
                                                               finalization_reserve_seconds=0))
    def handler(req):
        time.sleep(.16)
    out = fixture(asynchronous=True, budget=budget, handler=handler, driver=lambda *a: None)
    assert out["metrics"].termination_reason.value == "deadline_exceeded"
    assert out["http_requests"] <= 1


def test_default_and_explicit_opt_in():
    request, kwargs, _, _ = fixture(script=False)
    with pytest.raises(ValueError, match="requires exact lookup"):
        runtime.run_planner_agent(request, **{**kwargs, "exact_lookup_enabled": False})
    with pytest.raises(ValueError, match="requires exact lookup"):
        asyncio.run(runtime.run_planner_agent_async(request, **{**kwargs, "exact_lookup_enabled": False}))
    out = fixture(variant="A", driver=lambda *a: None)
    assert not out["metrics"].reliability_diagnostics
    assert out["http_requests"] == 0


def test_observer_drops_private_model_content():
    from app.agents.planner_agent.planning_reliability import ReliabilityObserver
    observer = ReliabilityObserver()
    observer.record("model_attempt_finished", {"reported_input_tokens": 12,
        "reported_output_tokens": 3, "content_preview": "private text", "tool_calls": ["secret"]})
    assert observer.model_events == [{"kind": "model_attempt_finished",
        "reported_input_tokens": 12, "reported_output_tokens": 3}]

@pytest.mark.parametrize("asynchronous", [False, True])
def test_real_graph_with_scripted_chat_model(asynchronous):
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    class ScriptedChatModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self
    def call(name, args, index):
        return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{index}"}])
    model = ScriptedChatModel(responses=[
        call("update_draft_itinerary", {"stops": [
            {"day": 1, "place_id": "geoapify:1", "start_hour": 9},
            {"day": 1, "place_id": "geoapify:2", "start_hour": 12}]}, 1),
        call("validate_draft_itinerary", {}, 2),
        call("submit_planner_outcome", {"status": "incomplete", "summary": "Facts remain unknown."}, 3),
        AIMessage(content="Incomplete")])
    request, kwargs, _, http = fixture(script=False)
    kwargs["model"] = model
    result = (asyncio.run(runtime.run_planner_agent_async(request, **kwargs)) if asynchronous
              else runtime.run_planner_agent(request, **kwargs))
    assert result.metrics.first_draft_turn == 1, result.metrics.termination_reason
    assert result.metrics.validation_attempt_count >= 2
    assert result.status.value == "incomplete"
    assert len(http) == 2
    assert len([e for e in result.metrics.reliability_diagnostics
                if e["kind"] == "model_attempt_finished"]) == 4

def test_verified_local_evidence_is_reused():
    first = fixture(driver=lambda *a: None)
    places = tuple(first["workspace"].evidence_by_place_id.values())
    second = fixture(local_places=places, driver=lambda *a: None)
    assert second["resolved"] == 2
    assert second["place_queries"] == second["http_requests"] == 0
    assert second["metrics"].cache_hits >= 2


def test_convergence_reserve_blocks_research_and_allows_draft():
    seen = {}
    def driver(tools, ws, router, life, message):
        for _ in range(9):
            life.model_usage.reserve_attempt(role="main", max_role_calls=12, max_total_calls=None)
        seen["blocked"] = tools["search_places"].invoke({"query": "another gallery"})
        seen["draft"] = tools["update_draft_itinerary"].invoke({"stops": [
            {"day": 1, "place_id": pid, "start_hour": 9 + i*3}
            for i, pid in enumerate(ws.evidence_by_place_id)]})
    out = fixture(driver=driver)
    assert seen["blocked"]["reason_code"] == "CONVERGENCE_RESERVE"
    assert seen["draft"]["status"] == "draft_updated"
    assert out["http_requests"] == 2
    http = [e for e in out["metrics"].reliability_diagnostics if e["kind"] == "provider_http"]
    assert http == [{"kind": "provider_http", "requests": 2, "by_stage": {"geocoding": 2}}]


def test_public_name_does_not_authorize_arbitrary_fact_query():
    seen = {}
    def driver(tools, ws, router, life, message):
        seen["bad"] = tools["search_web"].invoke({"query": "Civic Museum ticket price"})
        seen["again"] = tools["search_web"].invoke({"query": "civic museum ticket price"})
    fixture(public=(0, 2, 3), private_interests=("Civic Museum",), driver=driver)
    assert seen["bad"]["reason_code"] == "PRIVACY_REJECTION"
    assert seen["again"]["reason_code"] == "REPEATED_BLOCKED_REQUEST"


@pytest.mark.parametrize("asynchronous", [False, True])
def test_discovery_cannot_steal_a_reserved_exact_slot(asynchronous):
    from tests.test_pa05_exact_entity_resolution import setup_router, NAME, DEST
    router, _, _, calls = setup_router()
    router._budget = replace(router._budget, max_place_queries=1)
    key = router._exact_key(NAME, DEST)
    owner, future = router._begin_exact(key, (), "alookup_exact" if asynchronous else "lookup_exact")
    assert owner
    try:
        result = (asyncio.run(router.asearch_places(destination=DEST, query="museum")) if asynchronous
                  else router.search_places(destination=DEST, query="museum"))
        assert result[2] == "budget_exceeded" and not calls
    finally:
        router._finish_exact(key, future, ((), [], "empty"))

def test_opt_in_observer_preserves_verified_grounding():
    from app.agents.planner_agent import EvaluationObserver
    observer = EvaluationObserver()
    out = fixture(observer=observer, driver=lambda *a: None)
    assert out["resolved"] == 2
    assert set(observer.final_grounding["places"]) == {"geoapify:1", "geoapify:2"}
    assert len(observer.final_grounding["entity_matches"]) == 2

def test_anchor_tracks_verified_and_invalidated_required_entities():
    from app.agents.planner_agent.context_management import build_domain_state_anchor
    seen = {}
    def driver(tools, ws, router, life, message):
        def anchor():
            return build_domain_state_anchor(workspace=ws, todos=None, goal="Plan",
                                             remaining_research_summary={})
        seen["before"] = anchor()
        router.reject_exact_identity(("geoapify:1",))
        seen["after"] = anchor()
    fixture(driver=driver)
    assert "Civic Museum=resolved(geoapify:1)" in seen["before"]
    assert "Civic Museum=invalidated" in seen["after"]
