"""PA-05G.3.1 — Real Provider Integration & End-to-End Offline Readiness Tests.

STRICTLY OFFLINE: zero real LLM calls, zero real Geoapify HTTP calls, zero paid calls.
Uses httpx.MockTransport + network_fence() through the actual production
GeoapifyPlacesAdapter, GeoapifyRoutingAdapter, candidate_discovery, DraftProgression,
optimizer, validator, and Planner runtime.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace as dc_replace
from datetime import date
import json
import math
from pathlib import Path

import httpx
import pytest

from app.agents.planner_agent import (
    EvidenceStatus,
    HardConstraintSpec,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    SoftPreferenceSummary,
    TransportMode,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_discovery import (
    adapt_place_reader_for_discovery,
    discover_and_shortlist,
)
from app.agents.planner_agent.candidate_quality import assess, classify_result
from app.agents.planner_agent.contracts import (
    ActivityIntent,
    DraftDay,
    DraftItinerary,
    ExecutionTerminationReason,
    IntentionalFreeTimeSlot,
    PlannedLeg,
    PlanningDayIntent,
    PlanningSkeleton,
    RouteEvidence,
)
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.agents.planner_agent.providers import (
    GeoapifyPlacesAdapter,
    ProviderUnavailableError,
)
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.tools import PlanningWorkspace
from app.agents.planner_agent.validator import validate_draft_itinerary
from evals.planner import pa05g3_eval as g3
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_cases import FrozenPlaceReader, FrozenRoutingProvider, FrozenTripReader
from evals.planner.pa05g1_eval import ENDPOINT, _mock_chat_completion
from evals.planner.pa05g22_eval import FrozenGeoDiscoveryProvider
from evals.planner.pa05g23_eval import MODEL_CONFIG, RUNTIME_OPTIONS, build_g23_cases


def test_p0_geoapify_places_adapter_contract_destination_cache_and_exclusions():
    """Verify real GeoapifyPlacesAdapter contract, destination cache isolation, honest facts, and avoid_tag."""
    scenarios = g3.build_g31_scenarios()
    lis = scenarios["G31-B"]
    par = scenarios["G31-C"]

    # Combined transport handling both Lisbon and Paris to verify zero cross-city cache contamination
    lis_t = g3.make_geoapify_mock_transport(lis)
    par_t = g3.make_geoapify_mock_transport(par)

    def combined_handler(request: httpx.Request) -> httpx.Response:
        q = str(request.url.query).lower()
        if "paris" in q or par.city_place_id in q:
            return par_t.handle_request(request)
        return lis_t.handle_request(request)

    gate = g3.ProviderWireGate(
        httpx.MockTransport(combined_handler),
        limits={"places": 12, "total": 20},
    )
    adapter = GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=gate, async_transport=gate)

    # 1. Open-ended Lisbon discovery -> exactly 1 city geocode reused across 4 thematic Places requests!
    res_lis = discover_and_shortlist(brief=lis.brief, retriever=adapter, strategy="R1", max_visible=12)
    assert gate.counts["geocoding"] == 1
    assert gate.counts["places"] == 4
    assert res_lis.provider_errors == ()
    assert len(res_lis.shortlist) >= 4
    # Honest facts: Geoapify Places never fabricates prices or visit durations
    for place in res_lis.eligible_places.values():
        assert place.provenance.verified is True
        assert place.price_per_person is None
        assert place.duration_min is None
        assert place.city == "Lisbon"
        assert place.country_code == "pt"

    # 2. Different city (Paris) on the same adapter resolves its OWN city boundary (no cross-city bleed!)
    res_par = discover_and_shortlist(brief=par.brief, retriever=adapter, strategy="R1", max_visible=12)
    assert gate.counts["geocoding"] == 2
    assert gate.counts["places"] == 8
    assert all(p.city == "Paris" for p in res_par.eligible_places.values())

    # 3. Hard avoid_tag=["museum"] excludes dotted Geoapify records LOCALLY.
    # PA-05H.3.2 keeps wire categories stable; sharing a private exclusion
    # indirectly through omitted provider categories is not authorized.
    no_museum_brief = dc_replace(
        par.brief,
        hard_constraints=(
            *par.brief.hard_constraints,
            HardConstraintSpec("no-mus", "avoid_tag", {"tags": ("museum",)}, "No museums."),
        ),
    )
    gate_nm = g3.ProviderWireGate(g3.make_geoapify_mock_transport(par))
    adapter_nm = GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=gate_nm, async_transport=gate_nm)
    res_nm = discover_and_shortlist(brief=no_museum_brief, retriever=adapter_nm, strategy="R1", max_visible=12)
    assert any("entertainment.museum" in str(req["params"].get("categories", ""))
               for req in gate_nm.requests if req["endpoint"] == "places")
    for place in res_nm.eligible_places.values():
        assert "museum" not in {t.casefold() for t in place.tags}
        assert not (place.category or "").startswith("entertainment.museum")

    # 4. Anchored Chicago discovery through real GeoapifyPlacesAdapter + exact lookup
    chi = scenarios["G31-A"]
    gate_chi = g3.ProviderWireGate(g3.make_geoapify_mock_transport(chi))
    adapter_chi = GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=gate_chi, async_transport=gate_chi)
    aic_rows = adapter_chi.lookup_exact(entity_name="Art Institute of Chicago", destination="Chicago, IL")
    cac_rows = adapter_chi.lookup_exact(entity_name="Chicago Architecture Center", destination="Chicago, IL")
    assert len(aic_rows) == 1 and len(cac_rows) == 1
    res_chi = discover_and_shortlist(
        brief=chi.brief, retriever=adapter_chi, required_anchors=(aic_rows[0], cac_rows[0]), strategy="R1",
    )
    assert gate_chi.counts["geocoding"] == 3  # 2 exact + 1 city boundary reused across 4 thematic calls
    assert gate_chi.counts["places"] == 6     # 2 anchor circles + 4 thematic batches
    assert aic_rows[0].place_id not in res_chi.eligible_places  # anchor deduplicated cleanly
    assert any(tr.rejection_reason == "duplicate_alias" for tr in res_chi.traces)
    assert any((tr.rejection_reason or "").startswith("outside_radius_km:") for tr in res_chi.traces)

    # 5. Local PlaceEvidenceReader adapter translates CandidateRetriever calls explicitly (no **kwargs)
    local_places = tuple(res_par.eligible_places.values())
    adapted = adapt_place_reader_for_discovery(FrozenPlaceReader(local_places))
    got = adapted.search_places(destination="Paris, France", categories=("entertainment.museum",), limit=5)
    assert isinstance(got, tuple)


def test_p0_geoapify_routing_adapter_all_eight_scenarios_and_partial_retention():
    """Verify real GeoapifyRoutingAdapter parsing, error handling, conflicts, and partial route retention."""
    scenarios = g3.build_g31_scenarios()
    par = scenarios["G31-C"]

    # 1. Coordinate ordering (lat,lon|lat,lon), mode, units, walking_distance_m (sync + async)
    seen_urls: list[str] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        assert request.headers.get("x-api-key") == "offline-geoapify-key"
        assert request.url.params["waypoints"] == "48.860000,2.326600|48.855400,2.345000"
        assert request.url.params["mode"] == "walk"
        return httpx.Response(
            200,
            json={"type": "FeatureCollection", "features": [{"properties": {"distance": 1800.0, "time": 1380.0}}]},
        )

    tr_ok = httpx.MockTransport(ok_handler)
    rt = GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=tr_ok, async_transport=tr_ok)
    ev_sync = rt.get_route(
        origin_place_id="geoapify:a", destination_place_id="geoapify:b",
        origin_lat=48.8600, origin_lon=2.3266, destination_lat=48.8554, destination_lon=2.3450,
        mode=TransportMode.WALK,
    )
    ev_async = asyncio.run(rt.aget_route(
        origin_place_id="geoapify:a", destination_place_id="geoapify:b",
        origin_lat=48.8600, origin_lon=2.3266, destination_lat=48.8554, destination_lon=2.3450,
        mode=TransportMode.WALK,
    ))
    assert ev_sync.status is EvidenceStatus.SUPPORTED and ev_async.status is EvidenceStatus.SUPPORTED
    assert ev_sync.route_distance_m == 1800.0 and ev_sync.walking_distance_m == 1800.0
    assert ev_sync.estimated_duration_sec == 1380.0
    assert ev_sync.direction_key == "geoapify:a->geoapify:b"

    # 2. Invalid provider responses (invalid JSON in async & sync, negative/bool/NaN metrics)
    bad_json = httpx.MockTransport(lambda req: httpx.Response(200, content=b"{bad"))
    rt_bad = GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=bad_json, async_transport=bad_json)
    with pytest.raises(ProviderUnavailableError) as e_sync:
        rt_bad.get_route(origin_place_id="a", destination_place_id="b", origin_lat=1.0, origin_lon=1.0, destination_lat=2.0, destination_lon=2.0, mode=TransportMode.WALK)
    assert e_sync.value.code == "invalid_json"
    with pytest.raises(ProviderUnavailableError) as e_async:
        asyncio.run(rt_bad.aget_route(origin_place_id="a", destination_place_id="b", origin_lat=1.0, origin_lon=1.0, destination_lat=2.0, destination_lon=2.0, mode=TransportMode.WALK))
    assert e_async.value.code == "invalid_json"

    for bad_props in ({"distance": -5.0, "time": 300.0}, {"distance": True, "time": 300.0}, {"distance": 100.0, "time": -1.0}):
        tr_m = httpx.MockTransport(lambda req, p=bad_props: httpx.Response(200, json={"features": [{"properties": p}]}))
        rt_m = GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=tr_m)
        with pytest.raises(ProviderUnavailableError) as exc:
            rt_m.get_route(origin_place_id="a", destination_place_id="b", origin_lat=1.0, origin_lon=1.0, destination_lat=2.0, destination_lon=2.0, mode=TransportMode.WALK)
        assert exc.value.code == "invalid_route_metrics"

    # 3. Partial route availability: 1 leg available, others unavailable -> partial leg RETAINED!
    only_one_route = {
        (48.86, 2.3266, 48.8554, 2.345): (1800.0, 1384.6),
    }
    partial_par = dc_replace(par, route_matrix=only_one_route)
    partial_out = g3.run_single_offline_scenario(partial_par)
    assert partial_out["routes"]["bound_route_legs"] == 1
    assert partial_out["routes"]["verified_route_legs"] == 1
    assert partial_out["routes"]["remaining_missing_route_legs"] == 3
    assert partial_out["validation_tier"] == "provisional_draft"

    # 4. Timeout, 429 rate-limit, invalid JSON degraded controls degrade honestly without crashing
    for mode in ("timeout", "rate_limit", "invalid_json"):
        deg = g3.run_single_offline_scenario(par, fail_routing_mode=mode)
        assert deg["validation_tier"] == "provisional_draft"
        assert deg["outcome_status"] == "incomplete"
        assert deg["routes"]["verified_route_legs"] == 0
        assert deg["routes"]["remaining_missing_route_legs"] == 4

    # 5. Reversed route identity, newly discovered conflict (INSUFFICIENT_TRAVEL_TIME), & changed itinerary
    gate_p = g3.ProviderWireGate(g3.make_geoapify_mock_transport(par))
    ad_p = GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=gate_p)
    disc_p = discover_and_shortlist(brief=par.brief, retriever=ad_p, strategy="R1")
    places = dict(disc_p.eligible_places)
    p1 = "geoapify:51c01par_orsay"
    p2 = "geoapify:51c03par_sainte_chapelle"
    ws = PlanningWorkspace(run_id="r", trip_id=par.brief.trip_id, actor_membership_id="m", brief=par.brief, semantic_planning_enabled=True)
    for pid in (p1, p2):
        ws.evidence_by_place_id[pid] = places[pid]
        ws.evidence_store.register_place_source(places[pid])
        ws.candidate_decisions[pid] = "shortlisted"
    ws.planning_skeleton = PlanningSkeleton(
        objectives=("Route conflict test",),
        days=(
            PlanningDayIntent(
                day_date=date(2027, 7, 10),
                candidate_place_ids=(p1, p2),
                activity_intents=(
                    ActivityIntent(p1, "Visit", 3, preferred_start_hour=10.0, preferred_end_hour=11.5, estimated_duration_min=75, uncertainty="medium"),
                    ActivityIntent(p2, "Visit", 2, preferred_start_hour=11.5, preferred_end_hour=13.0, estimated_duration_min=75, uncertainty="medium"),
                ),
            ),
            PlanningDayIntent(
                day_date=date(2027, 7, 11),
                candidate_place_ids=("geoapify:51c05par_palais_royal",),
                activity_intents=(),
            ),
        ),
    )
    prob0 = OptimizationProblem(par.brief, ws.evidence_by_place_id, {}, ws.planning_skeleton, ws.candidate_decisions, ws.evidence_store)
    d0 = optimize_itinerary(prob0, use_solver=False).draft
    assert d0 is not None
    # Reversed route (p2 -> p1) cannot verify leg (p1 -> p2)
    rev_route = RouteEvidence(
        route_evidence_id="rt:rev", origin_place_id=p2, destination_place_id=p1,
        origin_lat=48.8554, origin_lon=2.3450, destination_lat=48.8600, destination_lon=2.3266,
        direction_key=f"{p2}->{p1}", mode=TransportMode.WALK, route_distance_m=1800.0,
        walking_distance_m=1800.0, estimated_duration_sec=1380.0, provider="geoapify_routing",
        retrieval_timestamp="2027-07-01T00:00:00Z", status=EvidenceStatus.SUPPORTED,
    )
    bad_d = dc_replace(d0, days=(dc_replace(d0.days[0], planned_legs=(PlannedLeg(p1, p2, TransportMode.WALK, "rt:rev"),)), *d0.days[1:]))
    assert g3._route_leg_counts(bad_d, {"rt:rev": rev_route})["verified_route_legs"] == 0

    # Long route (3 hours) reveals real INSUFFICIENT_TRAVEL_TIME conflict on tightly scheduled stops
    long_route = dc_replace(rev_route, route_evidence_id="rt:long", origin_place_id=p1, destination_place_id=p2, direction_key=f"{p1}->{p2}", estimated_duration_sec=10800.0)
    a0, a1 = d0.days[0].activities[0], d0.days[0].activities[1]
    tight_d = dc_replace(
        d0,
        days=(
            dc_replace(
                d0.days[0],
                activities=(a0, dc_replace(a1, start_hour=a0.start_hour + 1.3)),
                planned_legs=(PlannedLeg(p1, p2, TransportMode.WALK, "rt:long"),),
            ),
            *d0.days[1:],
        ),
    )
    prob_long = OptimizationProblem(par.brief, ws.evidence_by_place_id, {"rt:long": long_route}, ws.planning_skeleton, ws.candidate_decisions, ws.evidence_store)
    val_long = validate_draft_itinerary(
        brief=par.brief, draft=dc_replace(tight_d, optimization_source_fingerprint=prob_long.fingerprint),
        verified_places=prob_long.places, evidence_store=prob_long.evidence_store,
        route_evidence_by_id=prob_long.routes, planning_skeleton=prob_long.skeleton,
        candidate_decisions=prob_long.decisions, current_optimization_fingerprint=prob_long.fingerprint,
        current_brief=par.brief, require_current_brief=True,
    )
    assert any(f.code == "INSUFFICIENT_TRAVEL_TIME" for f in val_long.errors)
    ok_c, reason_c = assess(ws, prob_long, d0, tight_d, lambda d: validate_draft_itinerary(
        brief=par.brief, draft=dc_replace(d, optimization_source_fingerprint=prob_long.fingerprint),
        verified_places=prob_long.places, evidence_store=prob_long.evidence_store,
        route_evidence_by_id=prob_long.routes, planning_skeleton=prob_long.skeleton,
        candidate_decisions=prob_long.decisions, current_optimization_fingerprint=prob_long.fingerprint,
        current_brief=par.brief, require_current_brief=True,
    ))
    assert ok_c is False and reason_c == "new_safety_conflict"


def test_p1_intentional_free_interval_vs_free_day_edge_case():
    """A short rest/meal interval must NOT justify leaving an entire day empty; explicit free_day may."""
    case = build_g23_cases()["G23-B"]
    day1 = {
        "day_date": "2027-06-12", "theme": "Alfama",
        "candidate_place_ids": ["lis:alfama_lanes", "lis:mouraria_tasca"],
        "activity_intents": [
            {"place_id": "lis:alfama_lanes", "purpose": "Walk", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
            {"place_id": "lis:mouraria_tasca", "purpose": "Food", "priority": 2, "estimated_duration_min": 75, "uncertainty": "medium"},
        ],
    }
    day2_short_rest_only = {
        "objectives": ["Lisbon"],
        "days": [
            day1,
            {
                "day_date": "2027-06-13", "theme": "", "candidate_place_ids": [], "activity_intents": [],
                "intentional_free_time": [{"kind": "rest", "window_label": "midday", "duration_min": 30, "note": "Short break"}],
            },
        ],
        "candidate_decisions": [{"place_id": "lis:alfama_lanes", "status": "shortlisted"}, {"place_id": "lis:mouraria_tasca", "status": "shortlisted"}],
    }
    day2_lunch_only = {
        "objectives": ["Lisbon"],
        "days": [
            day1,
            {
                "day_date": "2027-06-13", "theme": "", "candidate_place_ids": [], "activity_intents": [],
                "intentional_free_time": [{"kind": "meal_open", "window_label": "midday", "duration_min": 60, "note": "Lunch"}],
            },
        ],
        "candidate_decisions": [{"place_id": "lis:alfama_lanes", "status": "shortlisted"}, {"place_id": "lis:mouraria_tasca", "status": "shortlisted"}],
    }
    day2_explicit_free_day = {
        "objectives": ["Lisbon"],
        "days": [
            day1,
            {
                "day_date": "2027-06-13", "theme": "Free day", "candidate_place_ids": [], "activity_intents": [],
                "intentional_free_time": [{"kind": "free_day", "window_label": "all_day", "note": "Traveler requested open day"}],
            },
        ],
        "candidate_decisions": [{"place_id": "lis:alfama_lanes", "status": "shortlisted"}, {"place_id": "lis:mouraria_tasca", "status": "shortlisted"}],
    }
    both_days = {
        "objectives": ["Lisbon"],
        "days": [
            day1,
            {
                "day_date": "2027-06-13", "theme": "LX",
                "candidate_place_ids": ["lis:lx_factory", "lis:timeout_market"],
                "activity_intents": [
                    {"place_id": "lis:lx_factory", "purpose": "Art", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                    {"place_id": "lis:timeout_market", "purpose": "Lunch", "priority": 2, "estimated_duration_min": 70, "uncertainty": "medium"},
                ],
            },
        ],
        "candidate_decisions": [
            {"place_id": "lis:alfama_lanes", "status": "shortlisted"},
            {"place_id": "lis:mouraria_tasca", "status": "shortlisted"},
            {"place_id": "lis:lx_factory", "status": "shortlisted"},
            {"place_id": "lis:timeout_market", "status": "shortlisted"},
        ],
    }

    def _run_seq(args_list: list[dict]):
        from app.agents.planner_agent.semantic_refs import SemanticPlaceRefs
        refs = SemanticPlaceRefs.create(c.place_id for c in case.discovery.shortlist)
        by_id = {pid: ref for ref, pid in refs.by_ref.items()}
        def compact(a):
            return {
                "days": [{"day": case.brief.planned_dates.index(date.fromisoformat(d["day_date"])) + 1,
                    "theme": d.get("theme", ""),
                    "activities": [{"id": by_id[i["place_id"]], "purpose": i["purpose"],
                        "priority": i["priority"], "duration": i.get("estimated_duration_min"),
                        "uncertainty": i["uncertainty"]} for i in d.get("activity_intents", ())],
                    "free": d.get("intentional_free_time", [])} for d in a["days"]]
            }
        scripted = [
            _mock_chat_completion(tool_calls=[{"id": f"fd{i}", "name": "update_planning_skeleton", "args": compact(a)}])
            for i, a in enumerate(args_list, 1)
        ]
        n = {"calls": 0}
        def handler(req: httpx.Request) -> httpx.Response:
            idx = n["calls"]
            n["calls"] += 1
            return scripted[idx] if idx < len(scripted) else _mock_chat_completion(content="Done.")
        req = PlannerRequest(
            trip_id=case.brief.trip_id, actor_membership_id="m", goal=case.goal,
            requirements=case.requirements, public_requirements=case.requirements,
            public_planning_interests=case.public_planning_interests,
            budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, recursion_limit=120),
        )
        async def _go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
                m = build_deepseek_chat_model(api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_async_client=c)
                return await run_planner_agent_async(
                    req, model=m, trip_reader=FrozenTripReader(case.brief),
                    place_reader=FrozenPlaceReader(case.pool), geo_provider=FrozenGeoDiscoveryProvider(case.pool),
                    routing_provider=FrozenRoutingProvider(case.routes), fixed_shortlist_override=case.discovery,
                    summary_model=None, **RUNTIME_OPTIONS,
                )
        with network_fence():
            return asyncio.run(_go()), n["calls"]

    # 1. 30-min rest on empty Day 2 -> MUST NOT exit early; Turn 2 populates Day 2!
    r_rest, c_rest = _run_seq([day2_short_rest_only, both_days])
    assert c_rest == 2
    assert all(len(d.activities) >= 1 for d in r_rest.draft_itinerary.days)
    assert r_rest.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION

    # 2. 60-min meal_open on empty Day 2 -> MUST NOT exit early; Turn 2 populates Day 2!
    r_meal, c_meal = _run_seq([day2_lunch_only, both_days])
    assert c_meal == 2
    assert all(len(d.activities) >= 1 for d in r_meal.draft_itinerary.days)

    # 3. Explicit kind="free_day" -> bounded early exit at Turn 1, stays incomplete with EMPTY_DAY honest!
    r_free, c_free = _run_seq([day2_explicit_free_day, both_days])
    assert c_free == 1
    assert r_free.status is PlannerOutcomeStatus.INCOMPLETE
    assert any(f.code == "EMPTY_DAY" for f in r_free.validation.errors)
    assert r_free.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION


def test_p0_e2e_offline_preflight_three_scenarios_and_degraded_controls():
    """Verify full end-to-end offline preflight for G31-A, G31-B, G31-C + degraded controls."""
    rep = g3.run_offline_preflight(write_report=False)
    assert rep["real_llm_calls"] == 0
    assert rep["real_provider_calls"] == 0
    assert rep["paid_cost_usd"] == 0.0

    # G31-A Anchored Chicago
    ca = rep["cases"]["G31-A"]
    assert ca["required_anchors_preserved"] is True
    assert len(ca["required_anchors_resolved"]) == 2
    assert ca["http_counts"]["geocoding"] == 3
    assert ca["http_counts"]["places"] == 6
    assert ca["routes"]["verified_route_legs"] == ca["routes"]["adjacent_legs_required"] == 4
    assert ca["semantic_decisions"]["unexposed_ids_selected"] == []
    assert ca["privacy_audit"]["total_violations"] == 0
    assert ca["validation_tier"] == "provisional_draft"

    # G31-B Open-ended Lisbon (relaxed)
    cb = rep["cases"]["G31-B"]
    assert cb["http_counts"]["geocoding"] == 1
    assert cb["http_counts"]["places"] == 4
    assert cb["routes"]["verified_route_legs"] == cb["routes"]["adjacent_legs_required"] == 2
    assert len(cb["user_visible_itinerary"]) == 4  # relaxed 2 stops/day
    assert cb["semantic_decisions"]["unexposed_ids_selected"] == []
    assert cb["privacy_audit"]["total_violations"] == 0
    assert cb["validation_tier"] == "provisional_draft"

    # G31-C Open-ended Paris (unseen city -> reaches legitimate completed tier!)
    cc = rep["cases"]["G31-C"]
    assert cc["http_counts"]["geocoding"] == 1
    assert cc["http_counts"]["places"] == 4
    assert cc["routes"]["verified_route_legs"] == cc["routes"]["adjacent_legs_required"] == 4
    assert cc["validation_is_valid"] is True
    assert cc["validation_error_codes"] == []
    assert cc["outcome_status"] == "completed"
    assert cc["validation_tier"] == "completed"
    assert cc["semantic_decisions"]["unexposed_ids_selected"] == []
    assert cc["privacy_audit"]["total_violations"] == 0

    # Degraded-provider controls degrade honestly to provisional_draft with 0 privacy leaks
    for name, ctrl in rep["degraded_controls"].items():
        assert ctrl["validation_tier"] == "provisional_draft", f"{name} failed degraded tier"
        assert ctrl["outcome_status"] == "incomplete"
        assert ctrl["privacy_violations"] == 0
        assert ctrl["required_anchors_preserved"] is True


def test_privacy_outbound_http_canaries_and_g32_live_runner_gates(tmp_path: Path):
    """Verify multi-turn HTTP privacy boundaries, ProviderWireGate caps, and PA-05G.3.2 live gates."""
    # 1. ProviderWireGate blocks privacy canaries, unauthorized hosts, and enforces endpoint caps
    ok_transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"results": []}))
    gate = g3.ProviderWireGate(
        ok_transport,
        limits={"geocoding": 1, "total": 2},
        privacy_canaries=("SECRET_CANARY_XYZ",),
    )
    with httpx.Client(transport=gate) as client:
        r_leak = client.get("https://api.geoapify.com/v1/geocode/search?text=SECRET_CANARY_XYZ")
        assert r_leak.status_code == 403 and len(gate.privacy_violations) == 1
        r_host = client.get("https://evil.example/v1/geocode/search?text=Paris")
        assert r_host.status_code == 403 and any(b["reason"] == "unauthorized_host" for b in gate.blocked)
        r_ok = client.get("https://api.geoapify.com/v1/geocode/search?text=Paris")
        assert r_ok.status_code == 200 and gate.counts["geocoding"] == 1
        r_cap = client.get("https://api.geoapify.com/v1/geocode/search?text=Lisbon")
        assert r_cap.status_code == 429 and any(b["reason"] == "case_geocoding_budget_exceeded" for b in gate.blocked)

    # 2. Multi-turn get_trip_planning_brief privacy check on real Geoapify adapter path
    chi = g3.build_g31_scenarios()["G31-A"]
    geo_gate = g3.ProviderWireGate(g3.make_geoapify_mock_transport(chi), privacy_canaries=chi.privacy_canaries)
    geo_ad = GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=geo_gate, async_transport=geo_gate)
    rt_ad = GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=geo_gate, async_transport=geo_gate)
    llm_bodies: list[str] = []

    def multi_turn_handler(req: httpx.Request) -> httpx.Response:
        text = (req.content or b"").decode("utf-8", errors="ignore")
        llm_bodies.append(text)
        if len(llm_bodies) == 1:
            return _mock_chat_completion(tool_calls=[{"id": "mt1", "name": "get_trip_planning_brief", "args": {}}])
        return _mock_chat_completion(tool_calls=[{"id": "mt2", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "Checked brief."}}])

    req_mt = PlannerRequest(
        trip_id=chi.brief.trip_id, actor_membership_id="eval-member", goal=chi.goal,
        requirements=chi.requirements, public_requirements=chi.requirements,
        public_planning_interests=chi.public_planning_interests,
        budget=PlannerBudget(max_model_calls=3, max_tool_calls=12, recursion_limit=120),
    )
    async def _run_mt():
        async with httpx.AsyncClient(transport=httpx.MockTransport(multi_turn_handler)) as c:
            m = build_deepseek_chat_model(api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_async_client=c)
            return await run_planner_agent_async(
                req_mt, model=m, trip_reader=FrozenTripReader(chi.brief),
                place_reader=FrozenPlaceReader(()), geo_provider=geo_ad, routing_provider=rt_ad,
                summary_model=None, **RUNTIME_OPTIONS,
            )
    with network_fence():
        asyncio.run(_run_mt())

    assert len(llm_bodies) >= 2
    assert len(geo_gate.privacy_violations) == 0
    for canary in chi.privacy_canaries:
        assert all(canary.casefold() not in b.casefold() for b in llm_bodies)

    # 3. PA-05G.3.2 live runner strictly refuses unauthorized / existing-dir / mismatched-manifest runs
    with pytest.raises(PermissionError):
        g3.execute_live_g32(owner_authorized=False, output_dir=tmp_path / "live_new")
    assert not (tmp_path / "live_new").exists()
    existing = tmp_path / "already_exists"
    existing.mkdir()
    with pytest.raises(FileExistsError, match="already exists"):
        g3.execute_live_g32(owner_authorized=True, output_dir=existing)
    bad_manifest = tmp_path / "bad_manifest.json"
    bad_manifest.write_text(json.dumps({"runtime_source_sha256": "0" * 64}), encoding="utf8")
    with pytest.raises(RuntimeError, match="Frozen manifest verification failed"):
        g3.execute_live_g32(owner_authorized=True, output_dir=tmp_path / "fresh_dir", manifest_path=bad_manifest)
    assert not (tmp_path / "fresh_dir").exists()


def test_p0a_execute_live_g32_full_success_path_and_partial_evidence_offline(tmp_path: Path, monkeypatch):
    """Mandatory offline regression: execute ACTUAL execute_live_g32() end-to-end under network_fence()."""
    dummy_ds = "sk-dummy-g32-offline-secret-111"
    dummy_geo_p = "geo-dummy-g32-places-secret-222"
    dummy_geo_r = "geo-dummy-g32-routing-secret-333"
    monkeypatch.setenv("DEEPSEEK_API_KEY", dummy_ds)
    monkeypatch.setenv("GEOAPIFY_API_KEY0", dummy_geo_p)
    monkeypatch.setenv("GEOAPIFY_API_KEY1", dummy_geo_r)

    manifest_path = tmp_path / "frozen_manifest.json"
    manifest_path.write_text(json.dumps(g3.build_frozen_manifest(), indent=2), encoding="utf8")

    # 1. Initialization failure (missing credentials) must NOT consume one-shot live_started.json!
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    init_fail_dir = tmp_path / "live_init_fail"
    with pytest.raises(RuntimeError, match="Missing live credentials"):
        g3.execute_live_g32(owner_authorized=True, output_dir=init_fail_dir, manifest_path=manifest_path)
    assert not init_fail_dir.exists()
    monkeypatch.setenv("DEEPSEEK_API_KEY", dummy_ds)

    # 2. Full 3-case success path through ACTUAL execute_live_g32(), real adapters, real gates & observer!
    live_out_dir = tmp_path / "live_success"
    with network_fence() as blocked_net:
        summary = g3.execute_live_g32(
            owner_authorized=True,
            output_dir=live_out_dir,
            manifest_path=manifest_path,
            provider_transport_factory=lambda sc: g3.make_geoapify_mock_transport(sc, expected_api_key=""),
            model_transport_factory=lambda sc: g3.make_dynamic_deepseek_mock_transport(sc),
        )
    assert not blocked_net
    assert summary["stop_reason"] is None
    assert list(summary["cases"].keys()) == ["G31-A", "G31-B", "G31-C"]
    assert summary["cases"]["G31-A"]["validation_tier"] == "provisional_draft"
    assert summary["cases"]["G31-B"]["validation_tier"] == "provisional_draft"
    assert summary["cases"]["G31-C"]["validation_tier"] == "completed"
    assert summary["aggregate_privacy_violations"] == 0
    assert summary["committed_model_spend_usd"] > 0.0

    # All 4 required artifacts exist and contain rich sanitized product evidence + ZERO secrets/canaries!
    for fname in ("frozen_manifest.json", "live_started.json", "summary.json", "itineraries.md"):
        fpath = live_out_dir / fname
        assert fpath.exists(), f"Missing live artifact: {fname}"
        raw_text = fpath.read_text(encoding="utf8")
        for secret in (dummy_ds, dummy_geo_p, dummy_geo_r):
            assert secret not in raw_text
        for sc in g3.build_g31_scenarios().values():
            for canary in sc.privacy_canaries:
                assert canary.casefold() not in raw_text.casefold()

    # Verify rich per-case product evidence fields captured from actual workspace (not synthetic routes)
    ca = summary["cases"]["G31-A"]
    assert ca["required_anchors_preserved"] is True
    assert ca["discovery_funnel"]["shortlist"] == 5
    assert len(ca["eligible_public_places"]) == 6
    assert len(ca["semantic_activity_intents"]) == 6
    assert ca["routes"]["bound_route_legs"] == 4
    assert ca["routes"]["verified_route_legs"] == 4
    assert ca["routes"]["scheduled_travel_min"] > 0
    assert ca["latency"]["end_to_end_ms"] >= 0
    assert ca["model_usage"]["actual_wire_attempts"] == 1
    assert ca["model_usage"]["conservative_cost_usd"] > 0

    # 3. One-shot protection refuses re-running against the completed output_dir
    with pytest.raises(FileExistsError):
        g3.execute_live_g32(owner_authorized=True, output_dir=live_out_dir, manifest_path=manifest_path)

    # 4. Partial evidence survives an exception on Case 2 (Case 1 saved, stop_reason recorded, Case 3 skipped!)
    partial_dir = tmp_path / "live_partial"

    def crashing_provider_factory(sc):
        if sc.case_id == "G31-B":
            raise RuntimeError("Simulated mid-run transport factory crash")
        return g3.make_geoapify_mock_transport(sc, expected_api_key="")

    with network_fence() as blocked_net2:
        partial_summary = g3.execute_live_g32(
            owner_authorized=True,
            output_dir=partial_dir,
            manifest_path=manifest_path,
            provider_transport_factory=crashing_provider_factory,
            model_transport_factory=lambda sc: g3.make_dynamic_deepseek_mock_transport(sc),
        )
    assert not blocked_net2
    assert partial_summary["stop_reason"] == "case_exception:G31-B:RuntimeError"
    assert "G31-A" in partial_summary["cases"]
    assert partial_summary["cases"]["G31-A"]["validation_tier"] == "provisional_draft"
    assert "G31-C" not in partial_summary["cases"]
    saved_partial = json.loads((partial_dir / "summary.json").read_text(encoding="utf8"))
    assert saved_partial["stop_reason"] == "case_exception:G31-B:RuntimeError"
    assert "G31-A" in saved_partial["cases"]


def test_p0b_shared_execution_budget_all_nine_boundary_scenarios(tmp_path: Path):
    """Verify all 9 required shared budget, spend, telemetry, failure, privacy & deadline boundaries."""
    from app.agents.planner_agent.security import ProtectedDataRegistry

    # 1. Mixed sync + async provider attempts share one SharedExecutionLedger
    inner_calls = {"n": 0}

    def counting_handler(req: httpx.Request) -> httpx.Response:
        inner_calls["n"] += 1
        return httpx.Response(200, json={"results": []})

    ledger1 = g3.SharedExecutionLedger(g3.LIVE_BUDGET)
    ledger1.begin_case("C1")
    sync_gate = g3.ProviderWireGate(httpx.MockTransport(counting_handler), ledger=ledger1)
    async_gate = g3.ProviderWireGate(httpx.MockTransport(counting_handler), ledger=ledger1)

    with httpx.Client(transport=sync_gate) as sc:
        assert sc.get("https://api.geoapify.com/v1/geocode/search?text=Paris").status_code == 200
        assert sc.get("https://api.geoapify.com/v1/geocode/search?text=Lisbon").status_code == 200

    async def _two_async():
        async with httpx.AsyncClient(transport=async_gate) as ac:
            r3 = await ac.get("https://api.geoapify.com/v1/geocode/search?text=Chicago")
            r4 = await ac.get("https://api.geoapify.com/v1/geocode/search?text=Rome")
            r5 = await ac.get("https://api.geoapify.com/v1/geocode/search?text=Madrid")
            return r3.status_code, r4.status_code, r5.status_code

    s3, s4, s5 = asyncio.run(_two_async())
    assert (s3, s4, s5) == (200, 200, 429)  # 3. Per-endpoint exhaustion (4 geocoding max -> 5th blocked!)
    assert inner_calls["n"] == 4  # Blocked 5th NEVER reached underlying transport!
    assert ledger1.case_counts["geocoding"] == 4
    assert len(ledger1.case_blocked) == 1

    # 2. Combined provider + model attempt limit (21/case) takes precedence over sum (3+4+7+2+8 = 24)!
    inner_comb = {"n": 0}
    ledger2 = g3.SharedExecutionLedger(g3.LIVE_BUDGET)
    ledger2.begin_case("C2")
    gate2 = g3.ProviderWireGate(
        httpx.MockTransport(lambda req: (inner_comb.__setitem__("n", inner_comb["n"] + 1) or httpx.Response(200, json={}))),
        ledger=ledger2,
    )
    with httpx.Client(transport=gate2) as c2:
        for _ in range(4):
            assert c2.get("https://api.geoapify.com/v1/geocode/search?text=A").status_code == 200
        for _ in range(7):
            assert c2.get("https://api.geoapify.com/v2/places?categories=heritage").status_code == 200
        for _ in range(2):
            assert c2.get("https://api.geoapify.com/v2/place-details?id=1").status_code == 200
        for _ in range(7):
            assert c2.get("https://api.geoapify.com/v1/routing?waypoints=1,1|2,2").status_code == 200
    assert sum(ledger2.case_counts.values()) == 20
    # 21st attempt via model succeeds in ledger; 22nd combined attempt (routing has 1 left, model has 2 left) MUST be blocked!
    assert ledger2.check_and_reserve(
        endpoint="model", method="POST", url_str=ENDPOINT + "/chat/completions",
        body_text="{}", allowed_hosts=frozenset({"api.deepseek.com"}),
    ) is None
    assert sum(ledger2.case_counts.values()) == 21
    with httpx.Client(transport=gate2) as c2:
        r22 = c2.get("https://api.geoapify.com/v1/routing?waypoints=1,1|2,2")
        assert r22.status_code == 429 and r22.json()["error"] == "case_combined_budget_exceeded"
    assert inner_comb["n"] == 20  # 22nd NEVER reached transport!

    # 4. Aggregate experiment exhaustion across multiple cases
    tight_agg_budget = {**g3.LIVE_BUDGET, "max_total_geocoding_http": 5, "max_geocoding_http_per_case": 4}
    ledger4 = g3.SharedExecutionLedger(tight_agg_budget)
    inner4 = {"n": 0}
    gate4 = g3.ProviderWireGate(
        httpx.MockTransport(lambda req: (inner4.__setitem__("n", inner4["n"] + 1) or httpx.Response(200, json={}))),
        ledger=ledger4,
    )
    with httpx.Client(transport=gate4) as c4:
        ledger4.begin_case("Case1")
        for _ in range(4):
            assert c4.get("https://api.geoapify.com/v1/geocode/search?text=A").status_code == 200
        ledger4.begin_case("Case2")
        assert c4.get("https://api.geoapify.com/v1/geocode/search?text=B").status_code == 200  # 5th total ok
        r6 = c4.get("https://api.geoapify.com/v1/geocode/search?text=C")  # 6th total blocked!
        assert r6.status_code == 429 and r6.json()["error"] == "total_geocoding_budget_exceeded"
    assert inner4["n"] == 5

    # 5. Pre-dispatch monetary budget rejection -> NEVER reaches underlying DeepSeek mock transport!
    money_calls = {"n": 0}
    tight_money_budget = {**g3.LIVE_BUDGET, "max_aggregate_model_spend_usd": 0.0001}
    ledger5 = g3.SharedExecutionLedger(tight_money_budget)
    mg5 = g3.G3CostAndWireGate(ledger=ledger5, max_total_calls=9, max_case_calls=3, max_spend_usd=0.0001)
    ledger5.begin_case("M1")
    mg5.begin_case("M1", ProtectedDataRegistry())
    sample_body = json.dumps({
        "model": g3.LIVE_MODEL_CONFIG["model"],
        "temperature": g3.LIVE_MODEL_CONFIG["temperature"],
        "max_tokens": g3.LIVE_MODEL_CONFIG["max_output_tokens"],
        "thinking": {"type": g3.LIVE_MODEL_CONFIG["thinking"]},
        "tools": [
            {"type": "function", "function": {"name": n}}
            for n in ("get_trip_planning_brief", "update_planning_skeleton", "submit_planner_outcome")
        ],
        "messages": [{"role": "user", "content": "Plan trip"}],
    }).encode("utf8")

    async def _send_money_blocked():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: (money_calls.__setitem__("n", money_calls["n"] + 1) or _mock_chat_completion(content="ok"))),
            event_hooks={"request": [mg5.aon_request], "response": [mg5.aon_response]},
        ) as ac:
            await ac.post(ENDPOINT + "/chat/completions", content=sample_body)

    with pytest.raises(RuntimeError, match="monetary_budget_exceeded"):
        asyncio.run(_send_money_blocked())
    assert money_calls["n"] == 0
    assert ledger5.case_counts["model"] == 0
    assert any(b["reason"] == "monetary_budget_exceeded" for b in ledger5.case_blocked)

    # 6. Missing model usage telemetry -> retains conservative reserved spend (NEVER $0.00!)
    ledger6 = g3.SharedExecutionLedger(g3.LIVE_BUDGET)
    mg6 = g3.G3CostAndWireGate(ledger=ledger6)
    sc_b = g3.build_g31_scenarios()["G31-B"]
    with network_fence():
        ev_no_usage, _ = g3._execute_one_case(
            scenario=sc_b,
            ledger=ledger6,
            model_gate=mg6,
            deepseek_key="offline-ds",
            places_key="offline-geoapify-key",
            routing_key="offline-geoapify-key",
            provider_sync_transport=g3.make_geoapify_mock_transport(sc_b),
            provider_async_transport=g3.make_geoapify_mock_transport(sc_b),
            model_async_transport=g3.make_dynamic_deepseek_mock_transport(sc_b, omit_usage=True),
        )
    assert ev_no_usage["model_usage"]["input_tokens_reported"] is None
    assert ev_no_usage["model_usage"]["conservative_cost_usd"] > 0.0
    assert mg6.committed_spend_usd > 0.0
    assert ev_no_usage["model_usage"]["cost_basis"] == ["reserved_worst_case_pending_or_failed"]

    # 7. Failed network requests STILL consume attempt allowance (and model spend reservation!)
    ledger7 = g3.SharedExecutionLedger(g3.LIVE_BUDGET)
    ledger7.begin_case("F1")
    fail_geo = g3.ProviderWireGate(
        httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("boom"))),
        ledger=ledger7,
    )
    with httpx.Client(transport=fail_geo) as cf:
        with pytest.raises(httpx.ReadTimeout):
            cf.get("https://api.geoapify.com/v1/routing?waypoints=1,1|2,2")
    assert ledger7.case_counts["routing"] == 1

    # 8. Privacy rejection BEFORE external dispatch (including percent-encoded URL query params!)
    priv_calls = {"n": 0}
    ledger8 = g3.SharedExecutionLedger(g3.LIVE_BUDGET)
    ledger8.begin_case("P1", privacy_canaries=("CANARY PRIVATE 99",))
    priv_gate = g3.ProviderWireGate(
        httpx.MockTransport(lambda req: (priv_calls.__setitem__("n", priv_calls["n"] + 1) or httpx.Response(200, json={}))),
        ledger=ledger8,
    )
    with httpx.Client(transport=priv_gate) as cp:
        r_enc = cp.get("https://api.geoapify.com/v1/geocode/search?text=CANARY%20PRIVATE%2099")
        assert r_enc.status_code == 403 and r_enc.json()["error"] == "privacy_canary_blocked"
    assert priv_calls["n"] == 0
    assert len(ledger8.case_privacy_violations) == 1

    # 9. Deadline exhaustion stops cleanly with deadline_exceeded
    tight_deadline_budget = {**g3.LIVE_BUDGET, "per_case_wall_clock_s": 0.001}
    ev_dl = g3.run_single_offline_scenario(sc_b, budget=tight_deadline_budget)
    assert ev_dl["termination_reason"] == "deadline_exceeded"


def test_p1a_frozen_manifest_integrity_rejects_mutated_budget_or_scenario(tmp_path: Path, monkeypatch):
    """Mutating LIVE_BUDGET or a scenario after freezing must reject execution before live_started.json."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-dummy-manifest")
    monkeypatch.setenv("GEOAPIFY_API_KEY", "geo-dummy-manifest")
    monkeypatch.setenv("GEOAPIFY_API_KEY0", "")
    monkeypatch.setenv("GEOAPIFY_API_KEY1", "")

    manifest_path = tmp_path / "frozen_manifest.json"
    manifest_path.write_text(json.dumps(g3.build_frozen_manifest(), indent=2), encoding="utf8")

    # 1. Mutated budget rejected BEFORE live_started.json
    mutated_budget = {**g3.LIVE_BUDGET, "max_routing_http_per_case": 99}
    out1 = tmp_path / "mutated_budget_run"
    with pytest.raises(RuntimeError, match="live_budget"):
        g3.execute_live_g32(
            owner_authorized=True, output_dir=out1, manifest_path=manifest_path, budget=mutated_budget,
        )
    assert not out1.exists()

    # 2. Mutated scenario rejected BEFORE live_started.json
    scenarios = g3.build_g31_scenarios()
    scenarios["G31-C"] = dc_replace(scenarios["G31-C"], goal="Modified post-freeze Paris goal")
    out2 = tmp_path / "mutated_scenario_run"
    with pytest.raises(RuntimeError, match="case_fingerprints_sha256"):
        g3.execute_live_g32(
            owner_authorized=True, output_dir=out2, manifest_path=manifest_path, scenarios_override=scenarios,
        )
    assert not out2.exists()


def test_p2_unrelated_provider_adapters_have_no_destination_cache():
    """Verify destination boundary cache exists ONLY on GeoapifyPlacesAdapter (never on Web Search/Fetch)."""
    from app.agents.planner_agent.providers import (
        DeepSeekFetchAdapter,
        DeepSeekSearchAdapter,
        TavilyExtractAdapter,
        TavilySearchAdapter,
    )

    for cls in (DeepSeekSearchAdapter, DeepSeekFetchAdapter, TavilySearchAdapter, TavilyExtractAdapter):
        inst = cls(api_key="dummy")
        assert not hasattr(inst, "_destination_place_ids")
        assert not hasattr(inst, "_cached_destination_place_id")
        assert not hasattr(inst, "_store_destination_place_id")

    geo = GeoapifyPlacesAdapter(api_key="dummy")
    assert hasattr(geo, "_destination_place_ids")
    assert callable(getattr(geo, "_cached_destination_place_id"))

