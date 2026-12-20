"""Focused executable tests for PA-05G.2.1 candidate discovery & shortlisting.

Covers retrieval/radius semantics, deduplication, preference matching, explicit
exclusions, required-vs-optional separation, privacy boundaries, stable R0/R1
ranking, unknown facts, fixed-duration protection, draft preservation,
open-ended planning, and counterfactual preference isolation (zero live calls).
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    EntityResolutionStatus,
    FactProvenance,
    FactSourceKind,
    HardConstraintSpec,
    PlaceEntityMatch,
    PlaceEvidence,
    SoftPreferenceSummary,
    TripPlanningBrief,
)
from app.agents.planner_agent.candidate_discovery import (
    discover_and_shortlist,
    schedule_discovered_selection,
    validate_selected_candidate_ids,
)
from app.agents.planner_agent.contracts import ActivityIntent, GoalRequirement, PlanningDayIntent, PlanningSkeleton
from app.agents.planner_agent.draft_progression import DraftProgression
from app.agents.planner_agent.optimization import OptimizationProblem
from app.agents.planner_agent.security import ProtectedDataRegistry
from app.agents.planner_agent.tools import PlanningWorkspace
from evals.planner import pa05g2_eval as g2_eval
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g2_fixtures import (
    FrozenDiscoveryRetriever,
    build_chicago_pool,
    build_lisbon_pool,
)


def test_retrieval_exercises_query_category_radius_and_never_exports_private_text():
    anchors, pool, _ = build_chicago_pool()
    retriever = FrozenDiscoveryRetriever(pool)
    secret_interest = "PRIVATE_CUSTOM_SECRET_HOBBY_991"
    brief = TripPlanningBrief(
        trip_id="t-priv",
        trip_name="Chicago Private Test",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("architecture", secret_interest), notes=("Secret note for Alice",)),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="slot-0",
                interests=("architecture", secret_interest),
                interest_selections=({"kind": "custom", "label": secret_interest},),
            ),
        ),
    )
    reg = ProtectedDataRegistry()
    reg.register(["t-priv", "Alice", secret_interest])
    reg.register_group(brief)

    disc = discover_and_shortlist(
        brief=brief,
        retriever=retriever,
        required_anchors=anchors,
        protected_registry=reg,
        strategy="R1",
    )
    # Outbound retrieval calls never contain private interests, notes, or member slots
    outbound = json.dumps(retriever.calls).casefold()
    assert secret_interest.casefold() not in outbound
    assert "alice" not in outbound
    assert "slot-0" not in outbound
    # Radius filtering exercised: distant outlier excluded
    rejected = {t.place_id: t.rejection_reason for t in disc.traces if t.stage == "rejected"}
    assert (rejected.get("chi:distant_botanic_outlet") or "").startswith("outside_radius_km:")
    # Compact shortlist excludes raw private text and member attribution
    shortlist_json = json.dumps([c.__dict__ for c in disc.shortlist]).casefold()
    assert "alice" not in shortlist_json
    assert "slot-0" not in shortlist_json
    # Query & radius semantics directly exercised on retriever
    near_loop = retriever.search_places(
        destination="Chicago, IL", latitude=41.8796, longitude=-87.6237, radius_m=1500
    )
    assert any(p.place_id == "chi:millennium_park" for p in near_loop)
    assert all(p.place_id != "chi:distant_botanic_outlet" for p in near_loop)
    by_query = retriever.search_places(destination="Chicago, IL", query="Riverwalk")
    assert [p.place_id for p in by_query] == ["chi:chicago_riverwalk"]


def test_deduplication_exclusions_and_unapproved_id_allowlist():
    anchors, pool, _ = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="t-dedup",
        trip_name="Chicago",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec("c-avoid", "avoid_tag", {"tags": ["museum"]}, "Exclude museums."),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "photography", "local food")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture", "photography", "local food")),),
    )
    disc = discover_and_shortlist(
        brief=brief,
        retriever=FrozenDiscoveryRetriever(pool),
        required_anchors=anchors,
        strategy="R0",
    )
    rejected = {t.place_id: (t.rejection_reason, t.merged_into) for t in disc.traces if t.stage == "rejected"}
    assert rejected["chi:art_institute_alias"] == ("duplicate_of_required_anchor", "chi:art_institute")
    assert rejected["chi:millennium_park_dup"] == ("duplicate_alias", "chi:millennium_park")
    assert rejected["chi:mca_museum"][0] == "explicit_exclusion:museum"
    assert all(c.place_id != "chi:mca_museum" for c in disc.shortlist)

    # Allowlist rejects unapproved / excluded / fabricated IDs
    accepted, denied = validate_selected_candidate_ids(
        ["chi:chicago_riverwalk", "chi:mca_museum", "fake:invented_place"],
        disc.shortlist,
    )
    assert accepted == ("chi:chicago_riverwalk",)
    assert denied == ("chi:mca_museum", "fake:invented_place")


def test_required_vs_optional_separation_in_draft_progression():
    anchors, pool, _ = build_chicago_pool()
    opt_place = next(p for p in pool if p.place_id == "chi:millennium_park")
    brief = TripPlanningBrief(
        trip_id="t-req-opt",
        trip_name="Chicago",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 15),
        currency="USD",
        participant_count=2,
    )
    ws = PlanningWorkspace(
        run_id="r-req", trip_id=brief.trip_id, actor_membership_id="m-1",
        brief=brief, semantic_planning_enabled=True,
    )
    # Only Art Institute is user-required; Millennium Park is optional ('shortlisted')
    ws.completion_requirements = (GoalRequirement("activity", "Art Institute of Chicago"),)
    ws.evidence_by_place_id[anchors[0].place_id] = anchors[0]
    ws.evidence_by_place_id[opt_place.place_id] = opt_place
    ws.evidence_store.register_place_source(anchors[0])
    ws.evidence_store.register_place_source(opt_place)
    ws.candidate_decisions[anchors[0].place_id] = "selected"
    ws.candidate_decisions[opt_place.place_id] = "shortlisted"
    # Even if optional place somehow appeared in entity_matches, it MUST NOT become required
    ws.entity_matches["art institute of chicago"] = PlaceEntityMatch(
        candidate_name="Art Institute of Chicago",
        status=EntityResolutionStatus.RESOLVED,
        matched_place_id=anchors[0].place_id,
        navigable=True,
        coordinates_verified=True,
    )
    ws.entity_matches["millennium park"] = PlaceEntityMatch(
        candidate_name="Millennium Park",
        status=EntityResolutionStatus.RESOLVED,
        matched_place_id=opt_place.place_id,
        navigable=True,
        coordinates_verified=True,
    )
    skeleton = PlanningSkeleton(
        objectives=("Test",),
        days=(PlanningDayIntent(
            day_date=date(2027, 5, 15),
            candidate_place_ids=(anchors[0].place_id, opt_place.place_id),
            activity_intents=(
                ActivityIntent(anchors[0].place_id, "Required", 3, estimated_duration_min=120, uncertainty="medium"),
                ActivityIntent(opt_place.place_id, "Optional", 1, estimated_duration_min=60, uncertainty="medium"),
            ),
        ),),
    )
    problem = OptimizationProblem(
        brief=brief, places=ws.evidence_by_place_id, routes={},
        skeleton=skeleton, decisions=ws.candidate_decisions, evidence_store=ws.evidence_store,
    )
    prog = DraftProgression(ws, SimpleNamespace(model_usage=SimpleNamespace(main_model_attempts=1), clock=SimpleNamespace(elapsed_ms=lambda: 0)), None, None)
    required, placed, supported = prog.scheduling_inputs(problem)
    assert required == {anchors[0].place_id}
    assert opt_place.place_id not in required
    assert opt_place.place_id in supported

    # P1 precedence: an explicit user activity requirement MUST stay required
    # even if its candidate_decision was marked "shortlisted".
    ws.candidate_decisions[anchors[0].place_id] = "shortlisted"
    problem_shortlisted_req = OptimizationProblem(
        brief=brief, places=ws.evidence_by_place_id, routes={},
        skeleton=skeleton, decisions=ws.candidate_decisions, evidence_store=ws.evidence_store,
    )
    req_after, _, _ = prog.scheduling_inputs(problem_shortlisted_req)
    assert req_after == {anchors[0].place_id}
    assert opt_place.place_id not in req_after


def test_stable_ranking_r0_vs_r1_and_broad_recall_never_certifies():
    lis_pool, _ = build_lisbon_pool()
    brief = TripPlanningBrief(
        trip_id="t-rank",
        trip_name="Lisbon",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 13),
        currency="EUR",
        participant_count=2,
        member_preferences=(
            AnonymousMemberPreference(
                "slot-0",
                interests=("historical neighborhoods", "local food", "photography"),
                travel_style="relaxed",
            ),
        ),
    )
    r0_first = discover_and_shortlist(brief=brief, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R0")
    r0_second = discover_and_shortlist(brief=brief, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R0")
    r1 = discover_and_shortlist(brief=brief, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R1")
    # Deterministic ordering
    assert r0_first.ranked_ids == r0_second.ranked_ids
    # R1 MMR improves top-5 diversity by demoting near-duplicate second viewpoint
    assert r1.visible_ids[:5] != r0_first.visible_ids[:5]
    assert g2_eval._shortlist_diversity(r1, 5) > g2_eval._shortlist_diversity(r0_first, 5)
    # Distance is disclosed as straight-line screening only; unknown price never becomes 0
    for c in r1.shortlist:
        assert "straight_line_distance_only" in c.uncertainties or c.anchor_distance_km is None
        place = r1.eligible_places[c.place_id]
        if place.price_per_person is None:
            assert "price_per_person" in c.uncertainties


def test_optional_scheduling_failure_preserves_existing_valid_draft():
    anchors, pool, routes = build_chicago_pool()
    # Create an impossible optional candidate (opens 22:00-23:00, outside 09:00-20:00 hard window)
    impossible_opt = PlaceEvidence(
        place_id="chi:late_night_only",
        name="Late Night Skydeck",
        destination="Chicago, IL",
        category="viewpoint",
        address="100 N State St, Chicago, IL",
        latitude=41.8830,
        longitude=-87.6278,
        price_per_person=None,
        duration_min=90,
        opens_hour=22.0,
        closes_hour=23.5,
        opening_hours_text="22:00-23:30",
        is_meal_venue=False,
        tags=("photography", "architecture"),
        city="Chicago",
        country="United States",
        country_code="US",
        duration_type="self_paced",
        provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE, "synthetic:late", verified=True),
    )
    brief = TripPlanningBrief(
        trip_id="t-preserve", trip_name="Chicago", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("photography", "architecture")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("photography", "architecture")),),
    )
    disc = discover_and_shortlist(
        brief=brief,
        retriever=FrozenDiscoveryRetriever((*anchors, impossible_opt)),
        required_anchors=anchors,
        strategy="R0",
    )
    ws = g2_eval._make_workspace(brief, routes, (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    ))
    base_intents = {
        date(2027, 5, 15): [(anchors[0].place_id, ActivityIntent(anchors[0].place_id, "Req", 3, estimated_duration_min=120, uncertainty="medium"))],
        date(2027, 5, 16): [(anchors[1].place_id, ActivityIntent(anchors[1].place_id, "Req", 3, estimated_duration_min=120, uncertainty="medium"))],
    }
    base = schedule_discovered_selection(
        workspace=ws, brief=brief, discovery=disc,
        required_anchors=anchors, day_intents=base_intents, selected_optional_ids=(),
    )
    assert base.draft is not None
    # Now attempt to add the unschedulable optional stop
    with_bad_opt = {
        date(2027, 5, 15): [
            *base_intents[date(2027, 5, 15)],
            ("chi:late_night_only", ActivityIntent("chi:late_night_only", "Opt", 1, estimated_duration_min=90, uncertainty="medium")),
        ],
        date(2027, 5, 16): list(base_intents[date(2027, 5, 16)]),
    }
    after = schedule_discovered_selection(
        workspace=ws, brief=brief, discovery=disc,
        required_anchors=anchors, day_intents=with_bad_opt,
        selected_optional_ids=("chi:late_night_only",),
        existing_draft=base.draft,
    )
    assert after.draft is not None
    final_ids = {a.place_id for d in after.draft.days for a in d.activities}
    assert {anchors[0].place_id, anchors[1].place_id} <= final_ids
    assert "chi:late_night_only" not in final_ids
    assert "chi:late_night_only" in after.dropped_optional_reasons


def test_p0_initial_unsafe_candidate_never_installed_when_no_prior_draft():
    anchors, pool, routes = build_chicago_pool()
    # Brief with an unsupported required constraint kind -> validator always emits
    # UNSUPPORTED_REQUIRED_CONSTRAINT (a severe safety error not in _MISSING).
    brief = TripPlanningBrief(
        trip_id="t-unsafe",
        trip_name="Unsafe Initial Candidate",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 15),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec("c-bad", "unsupported_custom_rule", {}, "Unsupported required rule."),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("photography", "architecture")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("photography", "architecture")),),
    )
    disc = discover_and_shortlist(
        brief=brief,
        retriever=FrozenDiscoveryRetriever(pool),
        required_anchors=(anchors[0],),
        strategy="R0",
    )
    ws = g2_eval._make_workspace(brief, routes, (GoalRequirement("activity", "Art Institute of Chicago"),))
    intents = {
        date(2027, 5, 15): [
            (anchors[0].place_id, ActivityIntent(anchors[0].place_id, "Req", 3, estimated_duration_min=120, uncertainty="medium")),
            ("chi:millennium_park", ActivityIntent("chi:millennium_park", "Opt", 1, estimated_duration_min=60, uncertainty="medium")),
        ],
    }
    res = schedule_discovered_selection(
        workspace=ws,
        brief=brief,
        discovery=disc,
        required_anchors=(anchors[0],),
        day_intents=intents,
        selected_optional_ids=("chi:millennium_park",),
        existing_draft=None,
    )
    assert res.candidate_quality_decision == (False, "unsafe_candidate")
    assert res.draft is None
    assert ws.draft_itinerary is None
    assert not res.validation.is_valid
    assert any(f.code == "UNSUPPORTED_REQUIRED_CONSTRAINT" for f in res.validation.errors)


def test_p1_scheduling_allowlist_excludes_unrelated_workspace_place():
    anchors, pool, routes = build_chicago_pool()
    unrelated = PlaceEvidence(
        place_id="chi:unrelated_preexisting",
        name="Preexisting Unrelated Venue",
        destination="Chicago, IL",
        category="museum",
        address="500 N Michigan Ave, Chicago, IL",
        latitude=41.8905,
        longitude=-87.6242,
        price_per_person=0.0,
        duration_min=60,
        opens_hour=9.0,
        closes_hour=20.0,
        opening_hours_text="09:00-20:00",
        is_meal_venue=False,
        tags=("architecture", "photography", "local food"),
        city="Chicago",
        country="United States",
        country_code="US",
        duration_type="self_paced",
        provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE, "synthetic:unrelated", verified=True),
    )
    brief = TripPlanningBrief(
        trip_id="t-allowlist",
        trip_name="Allowlist Test",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 15),
        currency="USD",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("photography", "architecture")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("photography", "architecture")),),
    )
    disc = discover_and_shortlist(
        brief=brief,
        retriever=FrozenDiscoveryRetriever((anchors[0], pool[3])),
        required_anchors=(anchors[0],),
        strategy="R0",
    )
    ws = g2_eval._make_workspace(brief, routes, (GoalRequirement("activity", "Art Institute of Chicago"),))
    # Pre-populate workspace with an unrelated, valid, known-duration venue
    ws.evidence_by_place_id[unrelated.place_id] = unrelated
    ws.evidence_store.register_place_source(unrelated)
    ws.candidate_decisions[unrelated.place_id] = "shortlisted"

    intents = {
        date(2027, 5, 15): [
            (anchors[0].place_id, ActivityIntent(anchors[0].place_id, "Req", 3, estimated_duration_min=120, uncertainty="medium")),
            ("chi:millennium_park", ActivityIntent("chi:millennium_park", "Opt", 1, estimated_duration_min=60, uncertainty="medium")),
        ],
    }
    res = schedule_discovered_selection(
        workspace=ws,
        brief=brief,
        discovery=disc,
        required_anchors=(anchors[0],),
        day_intents=intents,
        selected_optional_ids=("chi:millennium_park",),
    )
    assert res.draft is not None
    scheduled_ids = {a.place_id for d in res.draft.days for a in d.activities}
    assert anchors[0].place_id in scheduled_ids
    assert "chi:millennium_park" in scheduled_ids
    assert unrelated.place_id not in scheduled_ids


def test_discarded_optional_candidate_is_not_reactivated():
    anchors, pool, routes = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="t-discarded",
        trip_name="Discarded Test",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 15),
        currency="USD",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("photography", "architecture")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("photography", "architecture")),),
    )
    disc = discover_and_shortlist(
        brief=brief,
        retriever=FrozenDiscoveryRetriever((anchors[0], pool[3])),
        required_anchors=(anchors[0],),
        strategy="R0",
    )
    ws = g2_eval._make_workspace(brief, routes, (GoalRequirement("activity", "Art Institute of Chicago"),))
    ws.candidate_decisions["chi:millennium_park"] = "discarded"

    intents = {
        date(2027, 5, 15): [
            (anchors[0].place_id, ActivityIntent(anchors[0].place_id, "Req", 3, estimated_duration_min=120, uncertainty="medium")),
            ("chi:millennium_park", ActivityIntent("chi:millennium_park", "Opt", 1, estimated_duration_min=60, uncertainty="medium")),
        ],
    }
    res = schedule_discovered_selection(
        workspace=ws,
        brief=brief,
        discovery=disc,
        required_anchors=(anchors[0],),
        day_intents=intents,
        selected_optional_ids=("chi:millennium_park",),
    )
    assert ws.candidate_decisions["chi:millennium_park"] == "discarded"
    assert "chi:millennium_park" not in ws.evidence_by_place_id
    assert "chi:millennium_park" in res.rejected_unapproved_ids
    assert res.selected_optional_ids == ()
    assert res.draft is not None
    assert all(a.place_id != "chi:millennium_park" for d in res.draft.days for a in d.activities)


def test_existing_draft_preservation_distinguishes_unchanged_vs_stale_fingerprint():
    from dataclasses import replace as dc_replace

    anchors, pool, routes = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="t-stale",
        trip_name="Stale Check",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("surfing",)),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("surfing",)),),
    )
    disc = discover_and_shortlist(
        brief=brief, retriever=FrozenDiscoveryRetriever(pool), required_anchors=anchors, strategy="R0"
    )
    ws = g2_eval._make_workspace(brief, routes, (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    ))
    anchor_intents = {
        date(2027, 5, 15): [(anchors[0].place_id, ActivityIntent(anchors[0].place_id, "Req", 3, estimated_duration_min=150, uncertainty="medium"))],
        date(2027, 5, 16): [(anchors[1].place_id, ActivityIntent(anchors[1].place_id, "Req", 3, estimated_duration_min=120, uncertainty="medium"))],
    }
    base = schedule_discovered_selection(
        workspace=ws, brief=brief, discovery=disc,
        required_anchors=anchors, day_intents=anchor_intents, selected_optional_ids=(),
    )
    assert base.draft is not None

    # 1. Unchanged valid existing draft -> preserved cleanly on fast path without rebuild
    kept = schedule_discovered_selection(
        workspace=ws, brief=brief, discovery=disc,
        required_anchors=anchors, day_intents=anchor_intents,
        selected_optional_ids=(), existing_draft=base.draft,
    )
    assert kept.optimization_status == "preserved_existing_no_optional_selection"
    assert kept.draft is base.draft
    assert not any(f.code == "STALE_OPTIMIZATION_RESULT" for f in kept.validation.errors)

    # 2. Genuinely stale existing draft (mismatched optimization_source_fingerprint) -> NOT blindly preserved
    stale_draft = dc_replace(base.draft, optimization_source_fingerprint="stale-old-fingerprint")
    rebuilt = schedule_discovered_selection(
        workspace=ws, brief=brief, discovery=disc,
        required_anchors=anchors, day_intents=anchor_intents,
        selected_optional_ids=(), existing_draft=stale_draft,
    )
    assert rebuilt.optimization_status != "preserved_existing_no_optional_selection"
    assert rebuilt.draft is not stale_draft
    assert rebuilt.draft is not None
    assert not any(f.code == "STALE_OPTIMIZATION_RESULT" for f in rebuilt.validation.errors)


def test_g21_a_through_f_end_to_end_under_network_fence():
    with network_fence() as blocked:
        out = g2_eval.run_all_cases(write_report=False)
    assert blocked == []
    summary = out["summary"]
    assert summary["real_llm_calls"] == 0
    assert summary["real_provider_calls"] == 0
    assert summary["paid_cost"] == 0
    cases = summary["cases"]

    # G21-A: Anchored Chicago preserves anchors, accepts routed optional additions via better_experience,
    # and probes unrouted expansion (worse_task_coverage + fixed_duration_unknown)
    assert cases["G21-A"]["required_anchors_preserved"] is True
    assert cases["G21-A"]["candidate_quality_decision"] == [True, "better_experience"]
    assert cases["G21-A"]["before_validation_errors"] == ["HARD_CONSTRAINT_UNVERIFIED_BUDGET"]
    assert cases["G21-A"]["after_validation_errors"] == ["HARD_CONSTRAINT_UNVERIFIED_BUDGET"]
    assert cases["G21-A"]["funnel"]["retained"] >= 1
    probe = cases["G21-A"]["unrouted_expansion_probe"]
    assert probe["candidate_quality_decision"] == [False, "worse_task_coverage"]
    assert probe["dropped_in_scheduling"].get("chi:river_cruise_fixed") == "fixed_duration_unknown"

    # G21-B: Open-ended Lisbon builds draft without anchors
    assert cases["G21-B"]["draft_produced_without_anchors"] is True
    assert cases["G21-B"]["max_activities_per_day"] <= 2

    # G21-C: Explicit museum exclusion respected across discovery & scheduling
    assert cases["G21-C"]["zero_museums_in_shortlist"] is True
    assert cases["G21-C"]["zero_museums_in_draft"] is True
    assert "chi:mca_museum" in cases["G21-C"]["excluded_museum_ids"]

    # G21-D: Relaxed pacing inferred from travel_style="relaxed" (no explicit override)
    assert cases["G21-D"]["explicit_cap_override"] is None
    assert cases["G21-D"]["inferred_relaxed_pace_cap"] == 2
    assert cases["G21-D"]["within_max_3_per_day"] is True
    assert cases["G21-D"]["unscheduled_window_minutes_per_day"] == [480, 480]

    # G21-E: Counterfactual preferences & pace produce explainable differences
    assert cases["G21-E"]["optional_jaccard_overlap"] < 0.5
    assert cases["G21-E"]["fixed_eligible_pool_top4_user_a"] != cases["G21-E"]["fixed_eligible_pool_top4_user_b"]
    assert cases["G21-E"]["pace_counterfactual_relaxed_count"] < cases["G21-E"]["pace_counterfactual_balanced_count"]

    # G21-F: Negative control returns empty optional selection & preserves exact original draft fields
    assert cases["G21-F"]["shortlist_empty"] is True
    assert cases["G21-F"]["selected_optional_empty"] is True
    assert cases["G21-F"]["optimization_status"] == "preserved_existing_no_optional_selection"
    assert cases["G21-F"]["existing_draft_preserved"] is True
    assert cases["G21-F"]["preserved_signature_before"] == cases["G21-F"]["preserved_signature_after"]
    assert [a["duration_min"] for a in cases["G21-F"]["preserved_signature_after"]["activities"]] == [150, 120]


def test_soft_compound_fallback_keeps_potential_and_neutral_coverage_separate():
    from app.agents.planner_agent.candidate_discovery import format_compact_discovery_context
    pool, _ = build_lisbon_pool()
    compound = ("Local culture", "Food and cafes", "Scenic viewpoints and neighborhoods")
    brief = TripPlanningBrief(
        trip_id="h32-fallback", trip_name="Lisbon synthetic", destination="Lisbon, Portugal",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="EUR", participant_count=1,
        member_preferences=(
            AnonymousMemberPreference("slot-0", interests=compound,
                interest_selections=tuple({"kind": "custom", "label": x} for x in compound)),
        ),
        hard_constraints=(
            HardConstraintSpec("avoid", "avoid_tag", {"tags": ["museums"]}, "Avoid museums."),
            HardConstraintSpec("budget", "budget_ceiling", {"max_total_per_person": 8}, "Budget ceiling."),
        ),
    )
    result = discover_and_shortlist(
        brief=brief, retriever=FrozenDiscoveryRetriever(pool), strategy="R1",
        discarded_ids=("lis:miradouro_santa_luzia",),
    )
    assert result.strict_shortlist_count == 0 and len(result.shortlist) == 4
    assert any(c.interest_match == "potential_match" for c in result.shortlist)
    assert all(c.matched_interest_count == 0 and not c.adds_unmet_interest
               for c in result.shortlist)
    assert not set(result.visible_ids) & {"lis:tile_museum", "lis:gulbenkian_museum",
        "lis:distant_beach_club", "lis:principe_real_food", "lis:mouraria_tasca",
        "lis:guided_tile_workshop", "lis:miradouro_santa_luzia"}
    assert not result.required_anchor_ids
    context = format_compact_discovery_context(brief=brief, discovery=result)
    assert all(c["matched_interest_count"] == 0 for c in context["optional_shortlist"])

    # Irrelevant free text cannot make the same local candidates vanish; it
    # also cannot turn a fallback into a verified preference match.
    from dataclasses import replace
    private = replace(brief.member_preferences[0], interests=("PRIVATE_CANARY_ZZZ",),
                      interest_selections=({"kind": "custom", "label": "PRIVATE_CANARY_ZZZ"},))
    neutral = discover_and_shortlist(
        brief=replace(brief, member_preferences=(private,)),
        retriever=FrozenDiscoveryRetriever(pool), strategy="R1")
    assert neutral.strict_shortlist_count == 0 and len(neutral.shortlist) == 4
    assert all(c.interest_match == "neutral_fallback" and not c.matched_interest_count
               for c in neutral.shortlist)
    safe = format_compact_discovery_context(brief=brief, discovery=neutral)
    assert "PRIVATE_CANARY_ZZZ" not in json.dumps(safe)
    assert all(c["interest_match"] == "neutral_fallback" for c in safe["optional_shortlist"])


def test_preferred_candidate_is_optional_and_still_subject_to_hard_filters():
    pool, _ = build_lisbon_pool()
    chosen = next(p for p in pool if p.place_id == "lis:miradouro_graca")
    excluded = next(p for p in pool if p.place_id == "lis:tile_museum")
    brief = TripPlanningBrief(
        trip_id="h32-preferred", trip_name="Lisbon synthetic", destination="Lisbon, Portugal",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 15),
        currency="EUR", participant_count=1,
        hard_constraints=(HardConstraintSpec("avoid", "avoid_tag", {"tags": ["museum"]}, "Avoid museum."),),
    )
    # Exact preferred entity supplied independently of general provider retrieval.
    result = discover_and_shortlist(
        brief=brief, retriever=FrozenDiscoveryRetriever(tuple()), preferred_places=(chosen, excluded),
    )
    assert result.required_anchor_ids == ()
    assert result.visible_ids == (chosen.place_id,)
    assert result.shortlist[0].explicit_preferred is True
    assert result.shortlist[0].matched_interest_count == 0


def test_private_and_public_avoid_constraints_never_change_provider_wire_queries():
    import httpx
    from dataclasses import replace
    from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
    from evals.planner.pa05g3_eval import build_g31_scenarios, make_geoapify_mock_transport
    scenario = build_g31_scenarios()["G31-B"]
    queries = []
    results = []
    for constraints in (
        (),
        (HardConstraintSpec("private", "avoid_tag", {"tags": ["museum", "PRIVATE_CANARY"]}, "Private exclusion."),),
        (HardConstraintSpec("public", "avoid_tag", {"tags": ["museum"]}, "Public exclusion.", visibility="everyone"),),
    ):
        mock = make_geoapify_mock_transport(scenario)
        calls = []
        def handler(request):
            calls.append((request.method, request.url.path, request.url.query, request.content))
            return mock.handle_request(request)
        transport = httpx.MockTransport(handler)
        with network_fence() as blocked:
            result = discover_and_shortlist(
                brief=replace(scenario.brief, hard_constraints=constraints),
                retriever=GeoapifyPlacesAdapter(api_key="offline-geoapify-key",
                    transport=transport, async_transport=transport),
            )
        assert not blocked
        queries.append(calls)
        results.append(result)
    assert len(queries[0]) == 5  # one geocode plus four allowlisted category batches
    assert queries[0] == queries[1] == queries[2]
    assert b"PRIVATE_CANARY" not in b"".join(q[2] + q[3] for q in queries[1])
    assert results[0].eligible_places.keys() != results[1].eligible_places.keys()
    assert results[1].eligible_places.keys() == results[2].eligible_places.keys()
    assert all("museum" not in (p.category or "") and "museum" not in p.tags
               for p in results[1].eligible_places.values())


def test_negative_custom_interest_is_not_positive_coverage_and_ranks_last():
    pool, _ = build_lisbon_pool()
    brief = TripPlanningBrief(
        trip_id="h32-negative-custom", trip_name="Lisbon synthetic", destination="Lisbon, Portugal",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="EUR", participant_count=1,
        member_preferences=(AnonymousMemberPreference("slot-0",
            interest_selections=({"kind": "custom", "label": "No museums"},
                                 {"kind": "custom", "label": "Historic streets and architecture"})),),
    )
    result = discover_and_shortlist(brief=brief, retriever=FrozenDiscoveryRetriever(pool), strategy="R1")
    assert result.shortlist and all("museum" not in result.eligible_places[c.place_id].tags for c in result.shortlist)
    # With alternatives available, a soft negative ranks behind them.
    assert "lis:tile_museum" in result.eligible_places
    assert result.scores["lis:tile_museum"].soft_negative_conflict
    assert result.scores["lis:tile_museum"].matched_interest_count == 0
    assert not result.required_anchor_ids and not brief.hard_constraints


def test_soft_negative_does_not_exclude_the_only_eligible_place():
    pool, _ = build_lisbon_pool()
    museum = next(p for p in pool if p.place_id == "lis:tile_museum")
    brief = TripPlanningBrief(
        trip_id="h32-soft-only", trip_name="Lisbon synthetic", destination="Lisbon, Portugal",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 15),
        currency="EUR", participant_count=1,
        member_preferences=(AnonymousMemberPreference("slot-0",
            interest_selections=({"kind": "custom", "label": "No museums"},)),),
    )
    result = discover_and_shortlist(brief=brief, retriever=FrozenDiscoveryRetriever((museum,)))
    assert result.visible_ids == (museum.place_id,)
    assert result.shortlist[0].interest_match == "neutral_fallback"
    assert result.shortlist[0].matched_interest_count == 0
    assert not result.required_anchor_ids


def test_installed_partial_draft_requests_missing_required_place_once():
    from app.agents.planner_agent.contracts import DraftActivity, DraftDay, DraftItinerary, ValidationReport
    from app.agents.planner_agent.semantic_refs import SemanticPlaceRefs
    pool, _ = build_lisbon_pool()
    required = next(p for p in pool if p.place_id == "lis:miradouro_graca")
    optional = next(p for p in pool if p.place_id == "lis:miradouro_santa_luzia")
    brief = TripPlanningBrief(
        trip_id="h32-partial", trip_name="Lisbon synthetic", destination="Lisbon, Portugal",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 15),
        currency="EUR", participant_count=1,
    )
    ws = PlanningWorkspace(run_id="h32-partial-run", trip_id="h32-partial", actor_membership_id="member", brief=brief,
                           completion_requirements=(GoalRequirement("activity", required.name,
                                                                    verified_identity_required=True),))
    for place in (required, optional):
        ws.evidence_by_place_id[place.place_id] = place
        ws.evidence_store.register_place_source(place)
    ws.entity_matches[required.name.casefold()] = PlaceEntityMatch(
        candidate_name=required.name, status=EntityResolutionStatus.RESOLVED,
        matched_place_id=required.place_id, candidate_place_ids=(required.place_id,),
        navigable=True, coordinates_verified=True,
    )
    ws.discovery_shortlist_ids = frozenset({optional.place_id})
    ws.semantic_place_refs = SemanticPlaceRefs.create([required.place_id, optional.place_id])
    ws.draft_itinerary = DraftItinerary(destination=brief.destination, currency=brief.currency,
        estimated_known_cost_per_person=0.0, has_unknown_prices=True,
        days=(DraftDay(0, brief.start_date, "", (DraftActivity(optional.place_id, optional.name, 10, 60),)),))
    ws.last_validation = ValidationReport(is_valid=False)
    from app.agents.planner_agent.completion import evaluate_requirements
    from app.domain.plans.planner_integration import product_diagnostics
    checks = evaluate_requirements(ws.completion_requirements, ws)
    assert checks[0].code == "REQUIRED_PLACE_NOT_SCHEDULED"
    assert "REQUIRED_PLACE_NOT_SCHEDULED" in product_diagnostics(
        SimpleNamespace(constraint_evaluations=()), checks, brief)
    life = SimpleNamespace(model_usage=SimpleNamespace(main_model_attempts=1),
                           clock=SimpleNamespace(elapsed_ms=lambda: 0))
    progression = DraftProgression(ws, life, None, SimpleNamespace())
    progression.open = lambda: True
    progression.authorized = lambda: True
    first = progression.premature_outcome_status()
    assert first["reason"] == "missing_mandatory_anchor" and first["next_action"] == "place_activities"
    assert first["affected_refs"] == ["P01"]
    assert progression.premature_outcome_status()["next_action"] == "report_unresolved"
    assert sum(e["kind"] == "readiness_repair_requested" for e in progression.events) == 1
    ws.entity_matches.clear()
    assert progression.premature_outcome_status() == {
        "installed": True, "reason": "required_place_unresolved", "next_action": "report_unresolved"}
