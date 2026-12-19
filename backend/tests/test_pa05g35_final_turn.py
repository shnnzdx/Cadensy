"""Offline regression coverage for final-turn processing and provider duration evidence."""
import asyncio
from dataclasses import replace
import json

import httpx
import pytest

from app.agents.planner_agent.contracts import FactSourceKind
from app.agents.planner_agent.duration_resolution import (
    category_duration, duration_guidance, editable_visit, resolve_duration, safe_duration_subtypes,
)
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from evals.planner import pa05g3_eval as shared
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g35_final_turn import run_final_turn


@pytest.mark.parametrize("research", [0, 2])
def test_final_turn_repairs_and_research_respects_budget(research):
    r = run_final_turn(provider=True, research=research)
    assert r["calls"] == 3 and r["installed"]
    assert r["feedback"][0]["affected_refs"] == ["P01", "P02"]
    assert r["feedback"][0]["next_action"] == "provide_duration_estimates"
    assert "geoapify:" not in json.dumps(r["feedback"])
    events = r["trace"]
    assert any(e["kind"] == "readiness" and e["attempts"] == 2 and e["missing_duration"] == 2 for e in events)
    assert any(e["kind"] == "draft_attempt" and e["attempts"] == 3 and e["active"] for e in events)
    assert any(e["kind"] == "draft_installed" and e["revision"] == 2 for e in events)
    assert any(e["kind"] == "validation_executed" for e in events)
    assert any(e["kind"] == "necessary_gap" and e["gap_kind"] == "route" for e in events)
    assert any(e["kind"] == "research_result" and e["status"] ==
               ("resolved" if research else "budget_exceeded") for e in events)
    assert all(a[-1] == "model_estimate" for a in r["schedule"])
    assert r["observer_duration"]["model_duration_count"] == 2
    assert any(e["kind"] == "readiness_repair_response" for e in r["observer_duration"]["events"])
    assert all(p["duration_subtypes"] == ["tourism.sights.castle"] for p in r["observer_places"])
    assert r["termination"].endswith("BUDGET_EXHAUSTED")


def test_first_valid_skeleton_on_final_turn():
    r = run_final_turn(provider=True, first_valid=True)
    assert r["calls"] == 3 and r["installed"]
    assert any(e["kind"] == "draft_installed" and e["attempts"] == 3 for e in r["trace"])


@pytest.mark.parametrize(("negative", "reason"), [("fixed", "missing_fixed_duration"),
                                                   ("unknown", "external_evidence_gap")])
def test_unresolved_controls(negative, reason):
    r = run_final_turn(negative=negative, repeat=True)
    assert r["calls"] == 3 and not r["installed"]
    assert all(f["reason"] == reason and f["next_action"] == "report_unresolved" for f in r["feedback"])


def test_repeated_unproductive_repair_is_bounded():
    r = run_final_turn(repeat=True)
    assert r["calls"] == 3 and not r["installed"]
    assert sum(e["kind"] == "readiness_repair_requested" for e in r["trace"]) == 1


@pytest.mark.parametrize("fault", ["cancel", "stale", "deadline", "authorization"])
def test_final_response_cannot_install_after_guard_failure(fault):
    r = run_final_turn(provider=True, fault=fault)
    assert not r["installed"]
    assert not any(e["kind"] == "draft_installed" for e in r["trace"])
    if fault == "authorization":
        assert any(e.get("reason") == "authorization_unavailable" for e in r["trace"])


def test_sync_async_final_turn_parity():
    a = run_final_turn(provider=True)
    s = run_final_turn(provider=True, sync=True)
    assert a["calls"] == s["calls"] == 3
    assert a["schedule"] == s["schedule"] and a["installed"] and s["installed"]
    assert any(e["kind"] == "research_result" and e["status"] == "resolved" for e in s["trace"])


def test_serialized_duration_guidance():
    r = run_final_turn(provider=True)
    wire = r["wire_guidance"]
    assert wire["initial_self_paced"]
    assert wire["duration_schema"]
    text = " ".join([wire["tool"], *wire["duration_schema"], *wire["system"]]).lower()
    assert "self-paced" in text and "uncertainty" in text and "trusted" in text
    assert "optional priority, duration, uncertainty" not in text
    assert "published" in text and "fixed" in text


@pytest.mark.parametrize(("categories", "guidance", "minutes", "editable"), [
    (("entertainment", "entertainment.museum"), "recommend_editable_duration", 90, True),
    (("entertainment", "entertainment.culture.gallery"), "recommend_editable_duration", 60, True),
    (("tourism.attraction", "tourism.attraction.viewpoint"), "recommend_editable_duration", 30, True),
    (("leisure", "leisure.park"), "recommend_editable_duration", 45, True),
    (("catering", "catering.restaurant"), "recommend_editable_duration", 75, True),
    (("catering", "catering.cafe"), "recommend_editable_duration", 40, True),
    (("entertainment.museum", "entertainment.culture.gallery"), "unknown", None, False),
    (("entertainment.museum", "catering.restaurant"), "unknown", None, False),
    (("entertainment",), "unknown", None, False),
    (("building.historic",), "unknown", None, False),
    (("tourism.sights.castle", "building.historic"), "recommend_editable_duration", None, True),
    (("tourism.sights.castle", "catering.restaurant"), "unknown", None, False),
    (("tourism.tour",), "fixed_duration_unknown", None, False),
    (("entertainment.culture.theatre",), "fixed_duration_unknown", None, False),
    (("entertainment.event",), "fixed_duration_unknown", None, False),
    ((), "unknown", None, False),
])
def test_geoapify_conversion_duration_matrix(categories, guidance, minutes, editable):
    feature = shared._geo_feature("fixture", "Neutral venue", city="Lisbon", country="Portugal",
        country_code="pt", lat=38.71, lon=-9.13, categories=categories, address_line1="", address_line2="")
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"type": "FeatureCollection", "features": [feature]}))
    adapter = GeoapifyPlacesAdapter(api_key="offline", transport=transport, async_transport=transport)
    with network_fence() as blocked:
        p, = adapter.search_places(destination="Lisbon", latitude=38.71, longitude=-9.13)
        q, = asyncio.run(adapter.asearch_places(destination="Lisbon", latitude=38.71, longitude=-9.13))
    assert not blocked and p == replace(q, provenance=p.provenance) and p.duration_type == "unknown"
    assert all(c in p.tags for c in categories)
    assert duration_guidance(p) == guidance
    assert category_duration(p) == minutes and editable_visit(p) is editable
    resolution = resolve_duration(p)
    assert (resolution.source if resolution else None) == ("category_estimate" if minutes else None)
    known = replace(p, duration_min=95)
    assert duration_guidance(known) == "use_known_duration"
    assert resolve_duration(known).minutes == 95


def test_shared_observer_projects_only_codes_and_counts():
    raw = [{"kind": "readiness", "duration_sources": {"model_estimate": 2, "place_fact": 1,
             "category_estimate": 3}, "missing_duration": 1, "private": "secret"},
           {"kind": "readiness_repair_requested", "reason": "secret private text"},
           {"kind": "draft_installed", "valid": False, "origin": "program"},
           {"kind": "research_result", "gap_kind": "route", "status": "resolved"}]
    projected = shared._duration_progression_evidence(raw, [{"estimated_duration_min": 60}])
    assert projected["model_duration_count"] == 2 and projected["trusted_duration_count"] == 1
    assert projected["category_duration_count"] == 3 and projected["unresolved_duration_count"] == 1
    assert "secret" not in json.dumps(projected)
    assert safe_duration_subtypes(type("Place", (), {"category": "private text", "tags": ()})()) == []
