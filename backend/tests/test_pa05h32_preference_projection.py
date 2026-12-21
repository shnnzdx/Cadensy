"""P0-A/C: actual product worker + PostgreSQL + HTTP-wire privacy controls.

All names and response bodies are synthetic. No model/provider network.
"""
import asyncio
import json
from dataclasses import replace
from threading import Event
from uuid import uuid4

import httpx
import pytest

from app.agents.planner_agent.capabilities import CadensyPlaceCacheReader, SqlAlchemyTripFactsReader
from app.agents.planner_agent.contracts import PlannerRequest
from app.agents.planner_agent.preference_projection import (
    authorized_interest_topics, project_product_preferences, specific_place_requests)
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
from app.db.models import Plan
from app.domain import auth
from app.domain.plans import planner_integration as integration
from app.jobs.planning_generation import execute_claim
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion
from evals.planner.pa05g3_eval import (
    _extract_authorized_context_from_llm_body, build_g31_scenarios, make_geoapify_mock_transport)
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_planner_pa04b_integration import product


def _custom(label, consent=False):
    return {"kind": "custom", "label": label, "model_disclosure": consent}


def _named(name, intent, model=False, provider=False):
    return {"name": name, "intent": intent, "model_disclosure": model, "provider_lookup": provider}


def _trip_and_members(product, first, second, places=()):
    factory, client, headers, _, _ = product
    owner = {"Authorization": headers["Authorization"]}
    response = client.post("/api/trips", headers=owner, json={
        "name": "Synthetic preference trip", "destination": "Chicago",
        "preferred_start_date": "2027-07-10", "preferred_end_date": "2027-07-10",
        "expected_group_size": 2, "currency": "USD"})
    assert response.status_code == 200, response.text
    trip = response.json()
    owner["X-Trip-Id"] = trip["id"]
    with factory.begin() as db:
        account = auth.register(db, name="PrivateMember Canary 734", email=f"{uuid4().hex}@example.test",
                                password="test-password-123")
    member = {"Authorization": f"Bearer {account.token}"}
    invite = client.post(f"/api/trips/{trip['id']}/invite", headers=owner)
    assert invite.status_code == 200, invite.text
    join = client.post(f"/api/invites/{invite.json()['token']}/account-join", headers=member, json={})
    assert join.status_code == 200, join.text
    member["X-Trip-Id"] = trip["id"]
    for h, selections in ((owner, first), (member, second)):
        response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=h, json={
            "currency": "USD", "interest_selections": selections,
            "place_requests": places if h is owner else [], "hard_constraints_confirmation": "none"})
        assert response.status_code == 200, response.text
    return factory, client, owner, trip, None


def _execute(product, monkeypatch, *, draft=False, scenario=None, select_count=2):
    factory, client, headers, trip, _ = product
    data = scenario or build_g31_scenarios()["G31-A"]
    # Mock the actual adapters, including city/category discovery and exact
    # entity geocoding; inspect provider wire query values as well as HTTP body.
    wire = make_geoapify_mock_transport(data)
    model_wire, provider_wire, runtime = [], [], []
    def provider_handler(request):
        provider_wire.append(str(request.url) + " " + request.content.decode("utf8", errors="replace"))
        if request.url.path == "/v2/place-details":
            features = [f for f in data.place_features
                        if f["properties"]["place_id"] == request.url.params.get("id")]
            return httpx.Response(200, json={"type":"FeatureCollection","features":features})
        return wire.handle_request(request)
    provider_http = httpx.MockTransport(provider_handler)
    def model_handler(request):
        model_wire.append(request.content)
        n = len(model_wire)
        if n == 1:
            return _mock_chat_completion(tool_calls=[{"id": "brief", "name": "get_trip_planning_brief", "args": {}}])
        if n == 2 and draft:
            ctx = _extract_authorized_context_from_llm_body(model_wire[0])
            rows = [*ctx.get("required_anchors", []), *ctx.get("optional_shortlist", [])]
            ids = tuple(dict.fromkeys(r["place_id"] for r in rows))[:select_count]
            return _mock_chat_completion(tool_calls=[{"id": "skeleton", "name": "update_planning_skeleton",
                "args": {"days": [{"day": 1, "activities": [
                    {"id": p, "purpose": "Cultural visit", "duration": 60, "uncertainty": "medium"}
                    for p in ids]}]}}])
        if n == 3 and draft:
            return _mock_chat_completion(tool_calls=[{"id": "finish", "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": "Review"}}])
        return _mock_chat_completion(content="Review finished.")
    sync_http = httpx.Client(transport=httpx.MockTransport(model_handler))
    async_http = httpx.AsyncClient(transport=httpx.MockTransport(model_handler))
    def compose(f):
        return dict(model=build_deepseek_chat_model(api_key="synthetic-key",
            http_client=sync_http, http_async_client=async_http),
            trip_reader=SqlAlchemyTripFactsReader(f), place_reader=CadensyPlaceCacheReader(f),
            geo_provider=GeoapifyPlacesAdapter(api_key="offline-geoapify-key",
                transport=provider_http, async_transport=provider_http),
            routing_provider=GeoapifyRoutingAdapter(api_key="offline-geoapify-key",
                transport=provider_http, async_transport=provider_http),
            **integration.product_planner_options())
    original = integration.run_planner_agent_async
    async def observe(request, **kwargs):
        result = await original(request, **kwargs)
        runtime.append((request, result))
        return result
    monkeypatch.setattr(integration, "compose_next", compose)
    monkeypatch.setattr(integration, "run_planner_agent_async", observe)
    try:
        run = enqueue(product, "h32-projection-run-001")
        execute_claim(factory, claim(factory), "worker-one", Event())
    finally:
        sync_http.close()
        asyncio.run(async_http.aclose())
    assert runtime and len(model_wire) >= 2
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    ctx = _extract_authorized_context_from_llm_body(model_wire[0])
    tool = [json.loads(m["content"]) for m in json.loads(model_wire[1])["messages"]
            if m.get("role") == "tool"]
    assert len(tool) == 1
    return status, ctx, tool[0], model_wire, provider_wire, runtime[0]


@pytest.mark.parametrize("mode", ["public", "private", "mixed"])
def test_actual_product_projection_all_model_turns(product, monkeypatch, mode):
    if mode == "public":
        first = [_custom("Shared Culture Topic", True), _custom("Avoid loud nightlife", True)]
        second = [_custom("shared culture topic", True)]
        expected = {"shared culture topic", "avoid loud nightlife"}
    elif mode == "private":
        first = [_custom("SharedPrivateCanary209"), _custom("HiddenVenueCanary310")]
        second = [_custom("SharedPrivateCanary209")]
        expected = set()
    else:
        first = [_custom("Architecture", True), _custom("Avoid loud nightlife", True),
                 _custom("email privatewire@example.test", True)]
        second = [_custom("architecture"), _custom("Architecture PrivateCanary482"),
                  _custom("HiddenVenueCanary310")]
        expected = {"architecture", "avoid loud nightlife"}
    with network_fence() as blocked:
        product = _trip_and_members(product, first, second)
        factory, _, _, trip, _ = product
        brief = SqlAlchemyTripFactsReader(factory).read_trip_brief(
            trip_id=trip["id"], actor_membership_id=trip["membership_id"])
        # Historical path, before projection: generic goal + empty model topics.
        baseline = PlannerRequest(trip["id"], trip["membership_id"],
            "Plan the confirmed trip dates using the authorized trip preferences.")
        assert not baseline.public_planning_interests
        projected = project_product_preferences(baseline, brief)
        assert projected.public_planning_interests == authorized_interest_topics(brief)
        _, ctx, tool, model, provider, (request, _) = _execute(product, monkeypatch)
    assert not blocked
    assert request.public_planning_interests == projected.public_planning_interests
    assert set(t.casefold() for t in ctx["authorized_interests"]) == expected
    assert set(t.casefold() for t in tool["soft_preferences"]["interests"]) == expected
    assert tool["member_preferences"] == [] and tool["hard_constraints"] == []
    all_model = b"\n".join(model).decode().casefold()
    for name in ("PrivateMember Canary 734", "SharedPrivateCanary209", "HiddenVenueCanary310",
                 "Architecture PrivateCanary482", "privatewire@example.test",
                 *[p.member_slot for p in brief.member_preferences]):
        assert name.casefold() not in all_model
    all_provider = " ".join(provider).casefold()
    for name in ("SharedPrivateCanary209", "HiddenVenueCanary310", "PrivateCanary482",
                 "privatewire", "Shared+Culture+Topic", "Avoid+loud+nightlife"):
        assert name.casefold() not in all_provider
    print("projection", mode, "baseline topics=0", "authorized topics", len(expected),
          "model turns", len(model), "provider calls", len(provider))


@pytest.mark.parametrize("mode", ["private_required", "public_unresolved", "optional_unresolved"])
def test_named_place_unresolved_and_privacy(product, monkeypatch, mode):
    name = "PrivateRequestCanary109" if mode == "private_required" else "SyntheticUnlocatedPlace"
    intent = "prefer_to_visit" if mode == "optional_unresolved" else "must_visit"
    allowed = mode != "private_required"
    places = [_named(name, intent, model=allowed, provider=True)]
    with network_fence() as blocked:
        product = _trip_and_members(product, [_custom("Culture", True)], [], places)
        status, ctx, tool, model, provider, (request, result) = _execute(product, monkeypatch)
    assert not blocked
    assert not ctx["required_anchors"]
    assert len(request.requirements) == (1 if intent == "must_visit" else 0)
    if intent == "must_visit":
        assert status["state"] == "blocked"
        assert "REQUIRED_PLACE_UNRESOLVED" in status["disclosures"]
        assert any(c.code == "REQUIRED_PLACE_UNRESOLVED" for c in result.completion_checks)
    else:
        assert "OPTIONAL_PLACE_UNRESOLVED" in result.input_disclosure_codes
        assert not result.completion_checks
    all_model = b"\n".join(model).decode()
    all_provider = " ".join(provider)
    assert (name in all_model) is allowed
    assert (name in all_provider) is allowed


def test_no_implicit_place_and_short_private_overlap_is_not_queryable():
    from app.agents.planner_agent.contracts import AnonymousMemberPreference, SpecificPlaceRequest, TripPlanningBrief
    from app.agents.planner_agent.goal_visibility import model_visible_goal
    brief = TripPlanningBrief("t", "Trip", "Chicago", None, None, "USD", 2, member_preferences=(
        AnonymousMemberPreference("a", interest_selections=({"kind":"custom", "label":"Venue Canary",
            "model_disclosure":False},), place_requests=(SpecificPlaceRequest("ABC", "prefer_to_visit"),)),
        AnonymousMemberPreference("b", interest_selections=({"kind":"custom", "label":"Must Visit AnotherVenue",
            "model_disclosure":True},), place_requests=(SpecificPlaceRequest("ABC Museum", "must_visit", True, True),)),
    ))
    request = project_product_preferences(PlannerRequest("t", "a", "Plan itinerary."), brief)
    assert len(request.requirements) == 1
    assert request.requirements[0].subject == "ABC Museum"
    registry = ProtectedDataRegistry()
    registry.register_group(brief, product_preferences=True)
    goal = model_visible_goal(request, brief, registry, ())
    assert "ABC Museum" not in goal and "abc museum" not in registry.public_place_names
    with pytest.raises(SecurityBoundaryError):
        registry.check_outbound_text("ABC Museum")



@pytest.mark.parametrize("mode", ["alias_required", "similar_not_identity", "preferred", "required_unscheduled"])
def test_verified_place_identity_alias_and_optional_semantics(product, monkeypatch, mode):
    # Use a synthetic query variation for a mock-provider record. The
    # legitimate alias is explicit provider evidence, not fuzzy name matching.
    base = build_g31_scenarios()["G31-A"]
    name = "Synthetic Museum Alias" if mode != "similar_not_identity" else "Synthetic Museum Shop"
    exact_row = dict(base.exact_rows_by_query["art institute of chicago"][0])
    exact_row["name:alt"] = "Synthetic Museum Alias"
    case = replace(base, exact_rows_by_query={name.casefold(): [exact_row]})
    intent = "prefer_to_visit" if mode == "preferred" else "must_visit"
    with network_fence() as blocked:
        product = _trip_and_members(product, [_custom("Architecture", True)], [],
                                    [_named(name, intent, True, True)])
        status, ctx, tool, model, provider, (request, result) = _execute(
            product, monkeypatch, draft=mode == "alias_required", scenario=case, select_count=1)
    assert not blocked
    if mode == "alias_required":
        assert status["state"] == "succeeded", (status, ctx, result)
        anchors = ctx["required_anchors"]
        assert len(anchors) == 1 and anchors[0]["name"] == exact_row["name"]
        assert anchors[0]["duration_guidance"] == "recommend_editable_duration"
        assert any(c.code == "REQUIRED_PLACE_SCHEDULED" for c in result.completion_checks)
        assert any("/v2/place-details" in url for url in provider)
    elif mode == "similar_not_identity":
        assert not ctx["required_anchors"]
        assert "REQUIRED_PLACE_UNRESOLVED" in status["disclosures"]
        assert not any("/v2/place-details" in url for url in provider)
    elif mode == "required_unscheduled":
        assert len(ctx["required_anchors"]) == 1
        assert status["state"] == "blocked"
        assert "REQUIRED_PLACE_NOT_SCHEDULED" in status["disclosures"], status
    else:
        assert not ctx["required_anchors"] and not request.requirements
        assert "OPTIONAL_PLACE_UNRESOLVED" not in result.input_disclosure_codes
        assert any(row.get("explicit_preferred") for row in ctx["optional_shortlist"]), ctx


def test_historical_projection_ablation_wire_before_and_after(product, monkeypatch):
    """Reconstruct only the old projection seam; do not replay prior live data."""
    from app.agents.planner_agent import tools
    first, second = [_custom("PublicTravelCanary Topic", True)], [_custom("IndependentPrivateCanary801")]
    with network_fence() as blocked:
        before = _trip_and_members(product, first, second)
        with monkeypatch.context() as m:
            # Reviewed #187 product path constructed a generic request; the
            # original brief-tool interest serialization was always [].
            m.setattr(integration, "project_product_preferences", lambda request, brief: request)
            serialize = tools._serialize_brief
            def old_brief(*args, **kwargs):
                out = serialize(*args, **kwargs)
                out["soft_preferences"]["interests"] = []
                return out
            m.setattr(tools, "_serialize_brief", old_brief)
            _, before_ctx, before_tool, before_model, before_provider, _ = _execute(before, m)
        after = _trip_and_members(product, first, second)
        _, after_ctx, after_tool, after_model, after_provider, _ = _execute(after, monkeypatch)
    assert not blocked
    assert before_ctx["authorized_interests"] == before_tool["soft_preferences"]["interests"] == []
    assert after_ctx["authorized_interests"] == after_tool["soft_preferences"]["interests"] == ["PublicTravelCanary Topic"]
    assert len(before_model) == len(after_model) == 2
    assert len(before_provider) == len(after_provider)
    assert all(b"IndependentPrivateCanary801" not in msg for msg in [*before_model, *after_model])
