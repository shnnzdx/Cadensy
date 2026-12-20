"""Reusable synthetic 12-case product evaluation (NOT replay of consumed live runs).

Real Preferences V2 + disposable PostgreSQL, worker, Planner, deterministic
scheduling, admission and final validation; scripted HTTP model and fixture
place/route boundaries. No actual travel facts, model or provider requests.
"""
import asyncio
from dataclasses import dataclass
from threading import Event
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, SqlAlchemyTripFactsReader
from app.agents.planner_agent.contracts import FactProvenance, FactSourceKind, PlaceEvidence, RouteEvidence, TransportMode
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.db.models import Plan, PlanItem
from app.domain import auth
from app.domain.plans import planner_integration as integration
from app.jobs.planning_generation import execute_claim
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion
from evals.planner.pa05g3_eval import _extract_authorized_context_from_llm_body
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_planner_pa04b_integration import product


@dataclass(frozen=True)
class Scenario:
    name: str
    city: str
    expected: str = "succeeded"
    members: int = 1
    interests: tuple[str, ...] = ("Culture",)
    pace: str = "Balanced"
    walking: bool = False
    must_visit: bool = False
    budget: int | None = None
    count: int = 4
    unknown_hours: bool = False
    gap: bool = False


CASES = (
    Scenario("CHI-01 ordinary two-member", "Chicago", members=2),
    Scenario("CHI-02 planned walking", "Chicago", walking=True),
    Scenario("CHI-03 must visit", "Chicago", must_visit=True),
    Scenario("CHI-04 known budget violation", "Chicago", expected="blocked", budget=5),
    Scenario("LIS-05 open-ended", "Lisbon"),
    Scenario("LIS-06 compound custom", "Lisbon", interests=("Local culture", "Food and cafes", "Scenic viewpoints and neighborhoods")),
    Scenario("LIS-07 sparse candidates", "Lisbon", expected="blocked", count=0),
    Scenario("LIS-08 relaxed", "Lisbon", pace="Relaxed"),
    Scenario("PAR-09 mixed members", "Paris", members=2, interests=("Culture", "Art")),
    Scenario("PAR-10 art-focused", "Paris", interests=("Art",)),
    Scenario("PAR-11 unknown hours", "Paris", unknown_hours=True),
    Scenario("PAR-12 large schedule gap", "Paris", gap=True),
)


def _selections(labels):
    return [{"kind": "general" if label == "Culture" else "custom",
             "label": label, "model_disclosure": True} for label in labels]


def _create_trip(product, case):
    factory, client, headers, _, composition = product
    owner_headers = {"Authorization": headers["Authorization"]}
    currency = "USD" if case.city == "Chicago" else "EUR"
    resp = client.post("/api/trips", headers=owner_headers, json={
        "name": case.name, "destination": case.city, "currency": currency,
        "preferred_start_date": "2027-07-10", "preferred_end_date": "2027-07-10",
        "expected_group_size": case.members})
    assert resp.status_code == 200, resp.text
    trip = resp.json()
    owner_headers["X-Trip-Id"] = trip["id"]
    participant_headers = []
    if case.members == 2:
        with factory.begin() as db:
            login = auth.register(db, name="H32 private member canary", email=f"{uuid4().hex}@example.test",
                                  password="test-password-123")
        invite = client.post(f"/api/trips/{trip['id']}/invite", headers=owner_headers)
        assert invite.status_code == 200, invite.text
        member = {"Authorization": f"Bearer {login.token}"}
        joined = client.post(f"/api/invites/{invite.json()['token']}/account-join", headers=member, json={})
        assert joined.status_code == 200, joined.text
        participant_headers.append({**member, "X-Trip-Id": trip["id"]})
    if case.walking:
        constraint = client.post(f"/api/trips/{trip['id']}/constraints", headers=owner_headers, json={
            "kind":"walk_limit", "params":{"max_km_per_day":1.0,"scope":"planned_transfers"},
            "importance":"required","visibility":"planning_only"})
        assert constraint.status_code == 200, constraint.text
    for index, header in enumerate([owner_headers, *participant_headers]):
        prefs = {"currency": currency, "travel_style": case.pace,
                 "interest_selections": _selections(case.interests),
                 "hard_constraints_confirmation": "specific" if case.walking and index == 0 else "none"}
        if index:
            prefs["interest_selections"] = [{"kind":"custom","label":"H32_SECRET_MEMBER_PREFERENCE_793",
                                               "model_disclosure":False}]
        else:
            if case.budget is not None:
                prefs["maximum_budget"] = case.budget
            if case.must_visit:
                prefs["place_requests"] = [{"name":"Synthetic Required Museum",
                    "intent":"must_visit","model_disclosure":True,"provider_lookup":True}]
        response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=header, json=prefs)
        assert response.status_code == 200, response.text
    return factory, client, owner_headers, trip, composition


def _places(case):
    coordinates = {"Chicago":(41.88,-87.62),"Lisbon":(38.71,-9.14),"Paris":(48.86,2.35)}
    lat, lon = coordinates[case.city]
    return tuple(PlaceEvidence(
        place_id=f"geoapify:fixture-{case.city.lower()}-{i}", name="Synthetic Required Museum" if i == 0 else f"Synthetic venue {i}",
        destination=case.city, city=case.city, category="museum" if i % 2 == 0 else "gallery",
        address=f"{i} Fixture Street, {case.city}", street="Fixture Street", result_type="poi",
        country={"Chicago":"United States","Lisbon":"Portugal","Paris":"France"}[case.city],
        provenance=FactProvenance(source=FactSourceKind.GEOAPIFY_PLACES, source_ref=f"geoapify:fixture-{case.city.lower()}-{i}"),
        latitude=lat+i*.001, longitude=lon+i*.001,
        price_per_person=15, duration_min=60, duration_type="self_paced",
        opens_hour=None if case.unknown_hours else 6, closes_hour=None if case.unknown_hours else 23,
        opening_hours_text=None, is_meal_venue=False, tags=("culture","art") if case.city == "Paris" else ("culture",)
    ) for i in range(case.count))


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_offline_product_evaluation(product, monkeypatch, case):
    with network_fence() as blocked:
        scenario = _create_trip(product, case)
        factory, client, headers, trip, _ = scenario
        places = _places(case)
        by_id = {p.place_id:p for p in places}
        outbound = []
        route_calls = []
        observed = {}

        class FixturePlaces:
            provider_name = "fixture"
            def search_places(self, **kwargs):
                return places

        class FixtureRoutes:
            provider_name = "fixture"
            def get_route(self, **kwargs):
                a, b = by_id[kwargs["origin_place_id"]], by_id[kwargs["destination_place_id"]]
                mode = kwargs.get("mode", TransportMode.WALK)
                route_calls.append((a.place_id,b.place_id))
                return RouteEvidence(f"route:{a.place_id}:{b.place_id}", a.place_id, b.place_id,
                    a.latitude, a.longitude, b.latitude, b.longitude, f"{a.place_id}->{b.place_id}:{mode.value}",
                    mode, 300, 300, "fixture", "2027-07-01T00:00:00", walking_distance_m=300)

        def model(request):
            outbound.append(request.content)
            turn = len(outbound)
            ctx = _extract_authorized_context_from_llm_body(request.content)
            if turn == 1:
                observed["ctx"] = ctx
                anchors = ctx.get("required_anchors", [])
                optional = ctx.get("optional_shortlist", [])
                rows = list(dict.fromkeys(r["place_id"] for r in [*anchors,*optional]))[:2]
                observed["selected"] = rows
                windows = [[9,11], [18,20] if case.gap else [12,14]]
                activities = [{"id":r,"purpose":"Visit a cultural venue","duration":60,
                               "uncertainty":"medium","priority":3 if i < len(anchors) else 2,
                               "window":windows[i]} for i,r in enumerate(rows)]
                if not rows:
                    return _mock_chat_completion(content="No identified candidates.")
                return _mock_chat_completion(tool_calls=[{"id":"skeleton","name":"update_planning_skeleton",
                    "args":{"days":[{"day":1,"activities":activities}]}}])
            if turn == 2:
                return _mock_chat_completion(tool_calls=[{"id":"brief","name":"get_trip_planning_brief","args":{}}])
            if turn == 3:
                return _mock_chat_completion(tool_calls=[{"id":"finish","name":"submit_planner_outcome",
                    "args":{"status":"incomplete","summary":"Review the itinerary"}}])
            return _mock_chat_completion(content="Done.")

        http = httpx.Client(transport=httpx.MockTransport(model))
        ahttp = httpx.AsyncClient(transport=httpx.MockTransport(model))
        def compose(f):
            return dict(model=build_deepseek_chat_model(api_key="fixture",http_client=http,http_async_client=ahttp),
                trip_reader=SqlAlchemyTripFactsReader(f),
                place_reader=InMemoryPlaceEvidenceReader({case.city: places}),
                geo_provider=FixturePlaces(),routing_provider=FixtureRoutes(),**integration.product_planner_options())
        monkeypatch.setattr(integration,"compose_next",compose)
        try:
            run = enqueue(scenario, "h32-offline-matrix-001")
            execute_claim(factory,claim(factory),"worker-one",Event())
        finally:
            http.close()
            asyncio.run(ahttp.aclose())
        status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
        ctx = observed.get("ctx",{})
        with factory() as db:
            plan = db.get(Plan,trip["plan_id"])
            items = list(db.scalars(select(PlanItem).where(PlanItem.plan_id==plan.id).order_by(PlanItem.start_hour)))
            assert bool(plan.planning_publication) == (case.expected=="succeeded"), (case,status)
            assert bool(items) == (case.expected=="succeeded"), (case,status)
            gap_minutes = round((items[1].start_hour-items[0].start_hour)*60-items[0].duration_min) if len(items)>1 else None
            titles = [i.title for i in items]
        final_codes = []
        if case.expected == "succeeded":
            final = client.get(f"/api/trips/{trip['id']}/final-plan/validate",headers=headers).json()
            final_codes = [i["code"] for i in final.get("blocking_issues",[])]
            if case.unknown_hours:
                assert final["validation_status"]=="blocked" and "opening_hours_unverified" in final_codes
            if case.walking:
                assert not {"walk_limit","walking_distance_unknown"}.intersection(final_codes),final
            if case.must_visit:
                assert any("Synthetic Required Museum" in str(t) for t in titles),titles
            if case.gap:
                assert gap_minutes is not None and gap_minutes >= 300,gap_minutes
        assert status["state"]==case.expected,(case,status,ctx)
        assert all(b"H32_SECRET_MEMBER_PREFERENCE_793" not in body and b"H32 private member canary" not in body for body in outbound)
        assert outbound
        if case.count and case.budget is None:
            assert len(ctx.get("optional_shortlist",[]))+len(ctx.get("required_anchors",[]))>0,ctx
        if case.must_visit:
            assert len(ctx.get("required_anchors",[])) == 1,ctx
        if case.budget is not None:
            # Known minimum individual visit price exceeds the ceiling: all candidates may be filtered.
            assert not titles
        print("H32 case:",case.name,"state",status["state"],"shortlist",ctx.get("shortlist_count"),
              "anchors",len(ctx.get("required_anchors",[])),"cards",len(titles),"model",len(outbound),
              "route",len(route_calls),"gap_min",gap_minutes,"final_codes",final_codes)
    assert not blocked,blocked
