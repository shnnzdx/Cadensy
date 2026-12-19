"""PA-05G.2.1 focused offline evaluation (G21-A through G21-F, R0 vs R1, counterfactuals).

Zero real LLM calls, zero real travel provider calls, zero paid calls.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    HardConstraintSpec,
    PlaceEvidence,
    SoftPreferenceSummary,
    TripPlanningBrief,
)
from app.agents.planner_agent.candidate_discovery import (
    DiscoveryResult,
    ScheduledDiscoveryResult,
    deterministic_select_optional_candidates,
    discover_and_shortlist,
    jaccard_similarity,
    max_primary_activities_per_day,
    schedule_discovered_selection,
)
from app.agents.planner_agent.contracts import ActivityIntent, GoalRequirement
from app.agents.planner_agent.tools import PlanningWorkspace
from .pa05g2_fixtures import (
    EXPECTED_RELEVANT_IDS,
    FrozenDiscoveryRetriever,
    build_chicago_pool,
    build_lisbon_pool,
)

REPORT_DIR = Path(__file__).resolve().parents[1] / "reports" / "pa05g2_1_discovery_offline_v1"


def _make_workspace(
    brief: TripPlanningBrief,
    routes: dict[tuple[str, str], Any],
    requirements: tuple[GoalRequirement, ...] = (),
) -> PlanningWorkspace:
    ws = PlanningWorkspace(
        run_id=f"pa05g2-{brief.trip_id}",
        trip_id=brief.trip_id,
        actor_membership_id="eval-member",
        brief=brief,
        semantic_planning_enabled=True,
    )
    ws.completion_requirements = requirements
    ws.protected_registry.register([brief.trip_id, "eval-member"])
    ws.protected_registry.register_group(brief)
    for r in routes.values():
        ws.route_evidence_by_id[r.route_evidence_id] = r
    return ws


def _shortlist_diversity(disc: DiscoveryResult, top_k: int = 5) -> float:
    """Mean pairwise (1 - Jaccard similarity) across the top-k shortlist."""
    ids = disc.visible_ids[:top_k]
    if len(ids) < 2:
        return 1.0
    pairs = []
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            pairs.append(1.0 - jaccard_similarity(disc.eligible_places[a], disc.eligible_places[b]))
    return round(sum(pairs) / len(pairs), 4)


def _format_itinerary(title: str, scheduled: ScheduledDiscoveryResult, required_ids: set[str]) -> str:
    lines = [f"### {title}", ""]
    if scheduled.draft is None:
        lines.append("_No draft produced._\n")
        return "\n".join(lines)
    lines.append("| Day | Time | Activity | Role | Duration | Source | Unknowns |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for day in scheduled.draft.days:
        for act in day.activities:
            h = int(act.start_hour)
            m = round((act.start_hour - h) * 60)
            role = "required" if act.place_id in required_ids else "optional"
            dur = f"{act.duration_min} min" if act.duration_min is not None else "unknown"
            src = act.duration_source or "unknown"
            unk = ", ".join(act.unknown_fields) if act.unknown_fields else "none"
            lines.append(f"| {day.day_date.isoformat()} | {h:02d}:{m:02d} | {act.place_name} | {role} | {dur} | {src} | {unk} |")
    lines.append("")
    return "\n".join(lines)


def _draft_user_visible_signature(draft: Any, brief: TripPlanningBrief) -> dict[str, Any]:
    """Extract user-visible itinerary fields to verify exact draft preservation."""
    activities = [
        {
            "day_date": d.day_date.isoformat(),
            "place_id": a.place_id,
            "start_hour": a.start_hour,
            "duration_min": a.duration_min,
        }
        for d in (draft.days if draft is not None else ())
        for a in d.activities
    ]
    commitments = [
        {
            "item_id": c.item_id,
            "day_date": c.day_date.isoformat(),
            "start_hour": c.start_hour,
            "duration_min": c.duration_min,
        }
        for c in brief.protected_commitments
    ]
    return {"activities": activities, "protected_commitments": commitments}


def _funnel_summary(disc: DiscoveryResult, sched: ScheduledDiscoveryResult) -> dict[str, Any]:
    rejected = [
        {"place_id": t.place_id, "name": t.name, "reason": t.rejection_reason, "merged_into": t.merged_into}
        for t in disc.traces if t.stage == "rejected"
    ]
    return {
        "retrieved": len(disc.retrieved_ids),
        "eligible": len(disc.eligible_places),
        "visible": len(disc.shortlist),
        "selected": len(sched.selected_optional_ids),
        "scheduled": len(sched.scheduled_optional_ids),
        "retained": len(sched.retained_optional_ids),
        "selected_optional_ids": list(sched.selected_optional_ids),
        "retained_optional_ids": list(sched.retained_optional_ids),
        "dropped_in_scheduling": dict(sched.dropped_optional_reasons),
        "rejected_before_shortlist": rejected,
    }


def run_all_cases(*, write_report: bool = False, output_dir: Path | None = None) -> dict[str, Any]:
    """Run G21-A through G21-F offline and return structured results + Markdown itineraries."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    lis_pool, lis_routes = build_lisbon_pool()
    results: dict[str, Any] = {}
    itinerary_sections: list[str] = ["# PA-05G.2.1 Offline Discovery Itineraries\n"]

    # ------------------------------------------------------------------
    # G21-A — Anchored Chicago (compare R0 vs R1)
    # ------------------------------------------------------------------
    brief_a = TripPlanningBrief(
        trip_id="g21-a", trip_name="Anchored Chicago", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        hard_constraints=(HardConstraintSpec("g21a-budget", "budget_ceiling", {"max_total_per_person": 180.0, "currency": "USD"}, "Within USD 180."),),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "photography", "local food")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture", "photography", "local food"), travel_style="balanced"),),
    )
    reqs_a = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )
    r0_a = discover_and_shortlist(
        brief=brief_a, retriever=FrozenDiscoveryRetriever(chi_pool),
        required_anchors=chi_anchors, strategy="R0",
    )
    r1_a = discover_and_shortlist(
        brief=brief_a, retriever=FrozenDiscoveryRetriever(chi_pool),
        required_anchors=chi_anchors, strategy="R1",
    )
    ws_a = _make_workspace(brief_a, chi_routes, reqs_a)
    # First build anchor-only baseline draft to test candidate_quality.assess retention
    anchor_intents = {
        date(2027, 5, 15): [(chi_anchors[0].place_id, ActivityIntent(chi_anchors[0].place_id, "Required", 3, estimated_duration_min=150, uncertainty="medium"))],
        date(2027, 5, 16): [(chi_anchors[1].place_id, ActivityIntent(chi_anchors[1].place_id, "Required", 3, estimated_duration_min=120, uncertainty="medium"))],
    }
    base_sched_a = schedule_discovered_selection(
        workspace=ws_a, brief=brief_a, discovery=r1_a,
        required_anchors=chi_anchors, day_intents=anchor_intents, selected_optional_ids=(),
    )
    # 1. Controlled routed optional expansion (2/day cap -> adds Millennium Park & Riverwalk with verified routes)
    day_intents_a, sel_opt_a = deterministic_select_optional_candidates(
        brief=brief_a, discovery=r1_a, required_anchors=chi_anchors,
        existing_draft=base_sched_a.draft, max_per_day_override=2,
    )
    sched_a = schedule_discovered_selection(
        workspace=ws_a, brief=brief_a, discovery=r1_a,
        required_anchors=chi_anchors, day_intents=day_intents_a,
        selected_optional_ids=sel_opt_a, existing_draft=base_sched_a.draft,
    )
    # 2. Unrouted expansion probe (3/day cap -> also adds unrouted MCA + unknown fixed river cruise)
    ws_a_probe = _make_workspace(brief_a, chi_routes, reqs_a)
    base_probe = schedule_discovered_selection(
        workspace=ws_a_probe, brief=brief_a, discovery=r1_a,
        required_anchors=chi_anchors, day_intents=anchor_intents, selected_optional_ids=(),
    )
    di_probe, sel_probe = deterministic_select_optional_candidates(
        brief=brief_a, discovery=r1_a, required_anchors=chi_anchors,
        existing_draft=base_probe.draft, max_per_day_override=3,
    )
    sched_a_probe = schedule_discovered_selection(
        workspace=ws_a_probe, brief=brief_a, discovery=r1_a,
        required_anchors=chi_anchors, day_intents=di_probe,
        selected_optional_ids=sel_probe, existing_draft=base_probe.draft,
    )
    rel_a = EXPECTED_RELEVANT_IDS["G21-A"]
    results["G21-A"] = {
        "required_anchors_preserved": {a.place_id for a in chi_anchors} <= {a.place_id for d in sched_a.draft.days for a in d.activities},
        "relevant_recall": round(len(set(r1_a.eligible_places) & rel_a) / len(rel_a), 4),
        "r0_top5": list(r0_a.visible_ids[:5]),
        "r1_top5": list(r1_a.visible_ids[:5]),
        "r0_diversity_top5": _shortlist_diversity(r0_a, 5),
        "r1_diversity_top5": _shortlist_diversity(r1_a, 5),
        "candidate_quality_decision": list(sched_a.candidate_quality_decision) if sched_a.candidate_quality_decision else None,
        "before_validation_errors": list(sched_a.before_validation_errors),
        "after_validation_errors": list(sched_a.after_validation_errors),
        "unrouted_expansion_probe": {
            "candidate_quality_decision": list(sched_a_probe.candidate_quality_decision) if sched_a_probe.candidate_quality_decision else None,
            "before_validation_errors": list(sched_a_probe.before_validation_errors),
            "after_validation_errors": list(sched_a_probe.after_validation_errors),
            "dropped_in_scheduling": dict(sched_a_probe.dropped_optional_reasons),
        },
        "funnel": _funnel_summary(r1_a, sched_a),
    }
    itinerary_sections.append(_format_itinerary("G21-A — Anchored Chicago (R1 MMR)", sched_a, {a.place_id for a in chi_anchors}))

    # ------------------------------------------------------------------
    # G21-B — Open-ended Lisbon (no required anchors, relaxed pace)
    # ------------------------------------------------------------------
    brief_b = TripPlanningBrief(
        trip_id="g21-b", trip_name="Open-ended Lisbon", destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12), end_date=date(2027, 6, 13),
        currency="EUR", participant_count=2,
        hard_constraints=(HardConstraintSpec("g21b-budget", "budget_ceiling", {"max_total_per_person": 140.0, "currency": "EUR"}, "Within EUR 140."),),
        soft_preferences=SoftPreferenceSummary(interests=("historical neighborhoods", "local food", "photography"), travel_styles=("relaxed",)),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("historical neighborhoods", "local food", "photography"), travel_style="relaxed"),),
    )
    r0_b = discover_and_shortlist(brief=brief_b, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R0")
    r1_b = discover_and_shortlist(brief=brief_b, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R1")
    ws_b = _make_workspace(brief_b, lis_routes, ())
    day_intents_b, sel_opt_b = deterministic_select_optional_candidates(brief=brief_b, discovery=r1_b)
    sched_b = schedule_discovered_selection(
        workspace=ws_b, brief=brief_b, discovery=r1_b,
        required_anchors=(), day_intents=day_intents_b, selected_optional_ids=sel_opt_b,
    )
    rel_b = EXPECTED_RELEVANT_IDS["G21-B"]
    results["G21-B"] = {
        "draft_produced_without_anchors": sched_b.draft is not None and sum(len(d.activities) for d in sched_b.draft.days) > 0,
        "relevant_recall": round(len(set(r1_b.eligible_places) & rel_b) / len(rel_b), 4),
        "max_activities_per_day": max((len(d.activities) for d in sched_b.draft.days), default=0) if sched_b.draft else 0,
        "r0_top5": list(r0_b.visible_ids[:5]),
        "r1_top5": list(r1_b.visible_ids[:5]),
        "r0_diversity_top5": _shortlist_diversity(r0_b, 5),
        "r1_diversity_top5": _shortlist_diversity(r1_b, 5),
        "funnel": _funnel_summary(r1_b, sched_b),
    }
    itinerary_sections.append(_format_itinerary("G21-B — Open-ended Lisbon (Relaxed, R1 MMR)", sched_b, set()))

    # ------------------------------------------------------------------
    # G21-C — Negative preferences (exclude museums)
    # ------------------------------------------------------------------
    brief_c = TripPlanningBrief(
        trip_id="g21-c", trip_name="Chicago No Museums", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        hard_constraints=(
            HardConstraintSpec("g21c-avoid", "avoid_tag", {"tags": ["museum"]}, "Exclude museums."),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "local food")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture", "local food"), travel_style="balanced"),),
    )
    disc_c = discover_and_shortlist(brief=brief_c, retriever=FrozenDiscoveryRetriever(chi_pool), strategy="R1")
    ws_c = _make_workspace(brief_c, chi_routes, ())
    day_intents_c, sel_opt_c = deterministic_select_optional_candidates(brief=brief_c, discovery=disc_c)
    sched_c = schedule_discovered_selection(
        workspace=ws_c, brief=brief_c, discovery=disc_c,
        required_anchors=(), day_intents=day_intents_c, selected_optional_ids=sel_opt_c,
    )
    scheduled_cats_c = [
        ws_c.evidence_by_place_id[a.place_id].category
        for d in (sched_c.draft.days if sched_c.draft else ())
        for a in d.activities
    ]
    results["G21-C"] = {
        "zero_museums_in_shortlist": all(c.category != "museum" for c in disc_c.shortlist),
        "zero_museums_in_draft": all(cat != "museum" for cat in scheduled_cats_c),
        "excluded_museum_ids": [
            t.place_id for t in disc_c.traces if (t.rejection_reason or "").startswith("explicit_exclusion:")
        ],
        "funnel": _funnel_summary(disc_c, sched_c),
    }

    # ------------------------------------------------------------------
    # G21-D — Relaxed pacing (inferred from travel_style="relaxed", no manual override)
    # ------------------------------------------------------------------
    brief_d = TripPlanningBrief(
        trip_id="g21-d", trip_name="Lisbon Relaxed Pace", destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12), end_date=date(2027, 6, 13),
        currency="EUR", participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("historical neighborhoods", "local food", "photography"), travel_styles=("relaxed",)),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("historical neighborhoods", "local food", "photography"), travel_style="relaxed"),),
    )
    disc_d = discover_and_shortlist(brief=brief_d, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R1")
    ws_d = _make_workspace(brief_d, lis_routes, ())
    inferred_cap_d = max_primary_activities_per_day(brief_d)
    day_intents_d, sel_opt_d = deterministic_select_optional_candidates(
        brief=brief_d, discovery=disc_d, max_per_day_override=None,
    )
    sched_d = schedule_discovered_selection(
        workspace=ws_d, brief=brief_d, discovery=disc_d,
        required_anchors=(), day_intents=day_intents_d, selected_optional_ids=sel_opt_d,
    )
    per_day_counts_d = [len(d.activities) for d in (sched_d.draft.days if sched_d.draft else ())]
    per_day_busy_min_d = [sum((a.duration_min or 0) for a in d.activities) for d in (sched_d.draft.days if sched_d.draft else ())]
    # Default planning window is 09:00-20:00 (660 min/day); report raw unscheduled minutes honestly.
    per_day_unscheduled_min_d = [max(0, 660 - m) for m in per_day_busy_min_d]
    results["G21-D"] = {
        "explicit_cap_override": None,
        "inferred_relaxed_pace_cap": inferred_cap_d,
        "activities_per_day": per_day_counts_d,
        "within_max_3_per_day": all(c <= 3 for c in per_day_counts_d) and bool(per_day_counts_d),
        "busy_minutes_per_day": per_day_busy_min_d,
        "unscheduled_window_minutes_per_day": per_day_unscheduled_min_d,
        "funnel": _funnel_summary(disc_d, sched_d),
    }

    # ------------------------------------------------------------------
    # G21-E — Counterfactual preferences (identical city/dates/budget/pool/pace/routes)
    # ------------------------------------------------------------------
    def _lisbon_brief(tid: str, interests: tuple[str, ...], style: str = "balanced") -> TripPlanningBrief:
        return TripPlanningBrief(
            trip_id=tid, trip_name=tid, destination="Lisbon, Portugal",
            start_date=date(2027, 6, 12), end_date=date(2027, 6, 13),
            currency="EUR", participant_count=2,
            hard_constraints=(HardConstraintSpec(f"{tid}-b", "budget_ceiling", {"max_total_per_person": 140.0, "currency": "EUR"}, "Within EUR 140."),),
            soft_preferences=SoftPreferenceSummary(interests=interests, travel_styles=(style,)),
            member_preferences=(AnonymousMemberPreference("slot-0", interests=interests, travel_style=style),),
        )

    brief_ea = _lisbon_brief("g21-e-user-a", ("architecture", "history", "art"), "balanced")
    brief_eb = _lisbon_brief("g21-e-user-b", ("local food", "photography", "neighborhoods"), "balanced")
    brief_eb_relaxed = _lisbon_brief("g21-e-user-b-relaxed", ("local food", "photography", "neighborhoods"), "relaxed")

    disc_ea = discover_and_shortlist(brief=brief_ea, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R1")
    disc_eb = discover_and_shortlist(brief=brief_eb, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R1")
    disc_eb_rel = discover_and_shortlist(brief=brief_eb_relaxed, retriever=FrozenDiscoveryRetriever(lis_pool), strategy="R1")

    ws_ea = _make_workspace(brief_ea, lis_routes, ())
    di_ea, sel_ea = deterministic_select_optional_candidates(brief=brief_ea, discovery=disc_ea)
    sched_ea = schedule_discovered_selection(workspace=ws_ea, brief=brief_ea, discovery=disc_ea, required_anchors=(), day_intents=di_ea, selected_optional_ids=sel_ea)

    ws_eb = _make_workspace(brief_eb, lis_routes, ())
    di_eb, sel_eb = deterministic_select_optional_candidates(brief=brief_eb, discovery=disc_eb)
    sched_eb = schedule_discovered_selection(workspace=ws_eb, brief=brief_eb, discovery=disc_eb, required_anchors=(), day_intents=di_eb, selected_optional_ids=sel_eb)

    ws_eb_rel = _make_workspace(brief_eb_relaxed, lis_routes, ())
    di_eb_rel, sel_eb_rel = deterministic_select_optional_candidates(brief=brief_eb_relaxed, discovery=disc_eb_rel)
    sched_eb_rel = schedule_discovered_selection(workspace=ws_eb_rel, brief=brief_eb_relaxed, discovery=disc_eb_rel, required_anchors=(), day_intents=di_eb_rel, selected_optional_ids=sel_eb_rel)

    # Fixed eligible-pool preference-scoring comparison (full identical-shortlist model replay is PA-05G.2.2)
    shared_pool_ids = tuple(sorted(set(disc_ea.eligible_places) & set(disc_eb.eligible_places)))
    top4_a_fixed = sorted(shared_pool_ids, key=lambda pid: (-disc_ea.scores[pid].total, pid))[:4]
    top4_b_fixed = sorted(shared_pool_ids, key=lambda pid: (-disc_eb.scores[pid].total, pid))[:4]

    set_ea, set_eb = set(sched_ea.retained_optional_ids), set(sched_eb.retained_optional_ids)
    jaccard_ab = round(len(set_ea & set_eb) / len(set_ea | set_eb), 4) if (set_ea | set_eb) else 1.0
    results["G21-E"] = {
        "user_a_retained": list(sched_ea.retained_optional_ids),
        "user_b_retained": list(sched_eb.retained_optional_ids),
        "user_a_only": sorted(set_ea - set_eb),
        "user_b_only": sorted(set_eb - set_ea),
        "optional_jaccard_overlap": jaccard_ab,
        "fixed_eligible_pool_comparison_note": (
            "Re-ranks identical shared eligible pool by User A vs User B preference scores; "
            "identical-shortlist model selection replay is reserved for PA-05G.2.2."
        ),
        "fixed_eligible_pool_top4_user_a": top4_a_fixed,
        "fixed_eligible_pool_top4_user_b": top4_b_fixed,
        "pace_counterfactual_balanced_count": len(sched_eb.retained_optional_ids),
        "pace_counterfactual_relaxed_count": len(sched_eb_rel.retained_optional_ids),
    }

    # ------------------------------------------------------------------
    # G21-F — Negative control (no worthwhile additional candidate)
    # ------------------------------------------------------------------
    brief_f = TripPlanningBrief(
        trip_id="g21-f", trip_name="Chicago Negative Control", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        hard_constraints=(
            HardConstraintSpec("g21f-avoid", "avoid_tag", {"tags": ["shopping"]}, "Exclude shopping."),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("surfing", "alpine skiing")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("surfing", "alpine skiing"), travel_style="relaxed"),),
    )
    disc_f = discover_and_shortlist(
        brief=brief_f, retriever=FrozenDiscoveryRetriever(chi_pool),
        required_anchors=chi_anchors, strategy="R1",
    )
    ws_f = _make_workspace(brief_f, chi_routes, reqs_a)
    base_f = schedule_discovered_selection(
        workspace=ws_f, brief=brief_f, discovery=disc_f,
        required_anchors=chi_anchors, day_intents=anchor_intents, selected_optional_ids=(),
    )
    di_f, sel_f = deterministic_select_optional_candidates(
        brief=brief_f, discovery=disc_f, required_anchors=chi_anchors,
        existing_draft=base_f.draft,
    )
    sched_f = schedule_discovered_selection(
        workspace=ws_f, brief=brief_f, discovery=disc_f,
        required_anchors=chi_anchors, day_intents=di_f,
        selected_optional_ids=sel_f, existing_draft=base_f.draft,
    )
    before_sig_f = _draft_user_visible_signature(base_f.draft, brief_f)
    after_sig_f = _draft_user_visible_signature(sched_f.draft, brief_f)
    results["G21-F"] = {
        "shortlist_empty": len(disc_f.shortlist) == 0,
        "selected_optional_empty": len(sched_f.selected_optional_ids) == 0,
        "optimization_status": sched_f.optimization_status,
        "existing_draft_preserved": (sched_f.draft is not None and before_sig_f == after_sig_f),
        "preserved_signature_before": before_sig_f,
        "preserved_signature_after": after_sig_f,
        "funnel": _funnel_summary(disc_f, sched_f),
    }

    payload = {
        "phase": "PA-05G.2.1",
        "real_llm_calls": 0,
        "real_provider_calls": 0,
        "paid_cost": 0,
        "cases": results,
    }
    itineraries_md = "\n".join(itinerary_sections)

    if write_report:
        out = output_dir or REPORT_DIR
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf8")
        (out / "itineraries.md").write_text(itineraries_md, encoding="utf8")

    return {"summary": payload, "itineraries_md": itineraries_md}


if __name__ == "__main__":
    res = run_all_cases(write_report=True)
    print(json.dumps(res["summary"], indent=2))
