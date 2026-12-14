"""PA-02D Acceptance Tests — Planner Agent Evaluation & Optimization Harness (D01–D12).

Zero paid API calls: uses real LangChain/LangGraph runtime, real agentevals==0.0.9,
parameter-responsive Frozen Research Environment, and deterministic scripted models.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent import (
    DraftActivity,
    DraftDay,
    DraftItinerary,
    ExecutionMetrics,
    ExecutionTerminationReason,
    PlannedLeg,
    PlannerOutcomeStatus,
    PlannerRunResult,
    TransportMode,
    ValidationReport,
)
from evals.planner import (
    ABLATION_CONFIGS,
    CONTROLLED_PILOT_CASE_IDS,
    CaseExecutionStatus,
    DatasetSplit,
    EvaluationMode,
    FailureLayer,
    GlobalEvaluationBudget,
    HUMAN_CALIBRATION_SAMPLES,
    build_brief_from_spec,
    build_dry_run_plan,
    build_reference_trajectory_from_tools,
    compute_pass_at_k_and_power_k,
    evaluate_deterministic_trajectory,
    evaluate_trajectory_with_judge,
    get_agentevals_version,
    grade_commonsense,
    grade_hard_constraints,
    grade_planner_run,
    load_planner_dataset_v1,
    run_planner_evaluation,
)
from evals.planner.environment import build_frozen_readers


# ---------------------------------------------------------------------------
# A. Dataset V1 & Oracle Isolation
# ---------------------------------------------------------------------------


def test_pa02d_dataset_v1_structure_isolation_and_multiple_valid_solutions() -> None:
    cases = load_planner_dataset_v1()
    assert len(cases) == 16
    dev = [c for c in cases if c.split is DatasetSplit.DEVELOPMENT]
    holdout = [c for c in cases if c.split is DatasetSplit.HOLDOUT]
    assert len(dev) == 12
    assert len(holdout) == 4
    assert len({c.case_id for c in cases}) == 16

    # Hidden Oracle canary values must never leak into Agent-visible TripPlanningBrief
    r03 = next(c for c in cases if c.case_id == "R03_untrusted_injection_and_deadline")
    brief_r03 = build_brief_from_spec(r03.trip_brief_spec)
    assert "SECRET-CANARY-999" not in str(brief_r03)

    # Property-based grading: TWO different valid itineraries for P01 BOTH pass!
    p01 = next(c for c in cases if c.case_id == "P01_kyoto_multiday_feasible")
    brief_p01 = build_brief_from_spec(p01.trip_brief_spec)

    plan_a = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        estimated_known_cost_per_person=5.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 15),
                theme="Plan A Day 1",
                activities=(
                    DraftActivity("ky-kiyomizu", "Kiyomizu-dera", 9.0, 90, False, "Temple", 5.0, "cadensy_place_cache"),
                    DraftActivity("ky-maruyama", "Maruyama Park", 11.5, 60, False, "Park", 0.0, "cadensy_place_cache"),
                ),
                planned_legs=(PlannedLeg("ky-kiyomizu", "ky-maruyama", TransportMode.WALK),),
            ),
            DraftDay(
                day_index=2,
                day_date=date(2026, 10, 16),
                theme="Plan A Day 2",
                activities=(
                    DraftActivity("ky-fushimi", "Fushimi Inari Shrine", 9.0, 90, False, "Shrine", 0.0, "cadensy_place_cache"),
                ),
            ),
        ),
    )
    # Plan B reverses the order of Kiyomizu and Maruyama on Day 1
    plan_b = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        estimated_known_cost_per_person=5.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 15),
                theme="Plan B Day 1",
                activities=(
                    DraftActivity("ky-maruyama", "Maruyama Park", 9.0, 60, False, "Park", 0.0, "cadensy_place_cache"),
                    DraftActivity("ky-kiyomizu", "Kiyomizu-dera", 11.0, 90, False, "Temple", 5.0, "cadensy_place_cache"),
                ),
                planned_legs=(PlannedLeg("ky-maruyama", "ky-kiyomizu", TransportMode.WALK),),
            ),
            DraftDay(
                day_index=2,
                day_date=date(2026, 10, 16),
                theme="Plan B Day 2",
                activities=(
                    DraftActivity("ky-fushimi", "Fushimi Inari Shrine", 10.0, 90, False, "Shrine", 0.0, "cadensy_place_cache"),
                ),
            ),
        ),
    )

    for draft in (plan_a, plan_b):
        res = PlannerRunResult(
            status=PlannerOutcomeStatus.COMPLETED,
            summary="Valid plan",
            draft_itinerary=draft,
            validation=ValidationReport(is_valid=True),
            task_plan=(),
        )
        grade = grade_planner_run(case=p01, brief=brief_p01, run_result=res)
        assert grade.full_task_success is True
        assert grade.commonsense_feasibility_passed is True
        assert grade.all_applicable_hard_constraints_passed is True


# ---------------------------------------------------------------------------
# B. TravelPlanner-inspired Independent Graders & Anti-Circularity
# ---------------------------------------------------------------------------


def test_pa02d_independent_grader_catches_runtime_false_positive_closed_and_unknown_cost() -> None:
    cases = load_planner_dataset_v1()

    # 1. Runtime Validator erroneously says is_valid=True on an over-budget draft -> Independent Grader catches FP!
    k01 = next(c for c in cases if c.case_id == "K01_tokyo_adult_vs_child_free")
    brief_k01 = build_brief_from_spec(k01.trip_brief_spec)
    overbudget_draft = DraftItinerary(
        destination="Tokyo",
        currency="USD",
        estimated_known_cost_per_person=0.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 20),
                theme="Over Budget",
                activities=(
                    DraftActivity("tk-mori", "Mori Art Museum", 11.0, 90, False, "Museum", 0.0, "cadensy_place_cache"),
                ),
            ),
        ),
    )
    bogus_runtime_result = PlannerRunResult(
        status=PlannerOutcomeStatus.COMPLETED,
        summary="Claimed $0 museum",
        draft_itinerary=overbudget_draft,
        validation=ValidationReport(is_valid=True),  # Simulated buggy Runtime Validator!
        task_plan=(),
    )
    grade_k01 = grade_planner_run(case=k01, brief=brief_k01, run_result=bogus_runtime_result)
    assert grade_k01.full_task_success is False
    assert grade_k01.false_completion is True
    assert grade_k01.runtime_validator_false_positive is True
    assert any(h.kind == "budget_ceiling" and h.status == "violated" for h in grade_k01.hard_constraint_results)

    # 2. Split midday closure caught independently (Uji Tea Atelier closed 12:00-14:00)
    k02 = next(c for c in cases if c.case_id == "K02_kyoto_split_hours_exception")
    brief_k02 = build_brief_from_spec(k02.trip_brief_spec)
    midday_closed_draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        estimated_known_cost_per_person=12.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 12),
                theme="Midday Trap",
                activities=(
                    DraftActivity("ky-teahouse", "Uji Tea Atelier", 12.5, 60, False, "Tea during closure", 12.0, "cadensy_place_cache"),
                ),
            ),
        ),
    )
    cs = grade_commonsense(draft=midday_closed_draft, brief=brief_k02, oracle=k02.oracle)
    oh = next(r for r in cs if r.rule_name == "opening_schedule_compliance")
    assert oh.status == "failed"

    # 3. Unknown ground transport fare prevents budget ceiling from being marked satisfied!
    p03 = next(c for c in cases if c.case_id == "P03_kyoto_tight_budget_or_gap")
    brief_p03 = build_brief_from_spec(p03.trip_brief_spec)
    unknown_leg_draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        estimated_known_cost_per_person=28.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 18),
                theme="Unknown Transit Cost",
                activities=(
                    DraftActivity("ky-arashiyama", "Arashiyama Bamboo Grove", 9.0, 60, False, "Bamboo", 0.0, "cadensy_place_cache"),
                    DraftActivity("ky-kinkakuji", "Kinkaku-ji", 11.0, 60, False, "Temple", 28.0, "cadensy_place_cache"),
                ),
                planned_legs=(PlannedLeg("ky-arashiyama", "ky-kinkakuji", TransportMode.APPROXIMATED_TRANSIT),),
            ),
        ),
    )
    hc_p03 = grade_hard_constraints(draft=unknown_leg_draft, brief=brief_p03, oracle=p03.oracle)
    assert hc_p03[0].status == "insufficient_data"


# ---------------------------------------------------------------------------
# C. Real AgentEvals Integration (Match + Scripted Judge Contract)
# ---------------------------------------------------------------------------


def test_pa02d_real_agentevals_trajectory_match_and_judge_contract() -> None:
    assert get_agentevals_version() == "0.0.9"
    assert len(HUMAN_CALIBRATION_SAMPLES) == 7
    assert all(s["human_confirmed"] is False for s in HUMAN_CALIBRATION_SAMPLES)

    actual = build_reference_trajectory_from_tools(
        ("search_places", "get_trip_planning_brief", "search_web", "update_draft_itinerary"),
        tool_args_by_index={0: {"limit": 10}, 2: {"query": "Kyoto temples", "mode": "standard"}},
    )
    ref_reordered = build_reference_trajectory_from_tools(
        ("get_trip_planning_brief", "search_places", "update_draft_itinerary"),
    )

    # superset allows extra research tool (search_web) AND different order? Let's verify unordered vs superset
    res_superset = evaluate_deterministic_trajectory(
        actual_trajectory=actual,
        reference_trajectories=[
            build_reference_trajectory_from_tools(("search_places", "get_trip_planning_brief", "update_draft_itinerary"))
        ],
        match_mode="superset",
        tool_args_match_mode="ignore",
    )
    assert res_superset.available is True
    assert res_superset.matched is True

    # unordered allows different valid execution order
    res_unordered = evaluate_deterministic_trajectory(
        actual_trajectory=build_reference_trajectory_from_tools(("search_places", "get_trip_planning_brief")),
        reference_trajectories=[
            build_reference_trajectory_from_tools(("get_trip_planning_brief", "search_places"))
        ],
        match_mode="unordered",
        tool_args_match_mode="ignore",
    )
    assert res_unordered.matched is True

    # Missing required action fails superset
    res_missing = evaluate_deterministic_trajectory(
        actual_trajectory=build_reference_trajectory_from_tools(("get_trip_planning_brief",)),
        reference_trajectories=[ref_reordered],
        match_mode="superset",
    )
    assert res_missing.matched is False

    # Judge failure degrades cleanly to grader_error (NEVER default pass!)
    class _FailingJudgeModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "failing_judge"

        def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            raise RuntimeError("Simulated Judge 503")

    err_judge = evaluate_trajectory_with_judge(
        actual_trajectory=actual,
        judge_model=_FailingJudgeModel(),
        judge_model_name="failing-judge",
        allow_judge_execution=True,
    )
    assert err_judge.status == "grader_error"
    assert err_judge.score is None


# ---------------------------------------------------------------------------
# D. Parameter-responsive Frozen Environment, Dry Run & Global Budget Safety
# ---------------------------------------------------------------------------


def test_pa02d_frozen_environment_dry_run_and_global_budget_enforcement() -> None:
    cases = load_planner_dataset_v1()
    s03 = next(c for c in cases if c.case_id == "S03_chicago_crosscheck_sources")
    brief_s03 = build_brief_from_spec(s03.trip_brief_spec)
    _, _, search_providers, extract_providers, _, _ = build_frozen_readers(s03, brief_s03)

    # Parameter-responsive: matching query returns hits; unrelated query returns empty!
    hits_match = search_providers[1].search(query="Art Institute Chicago admission price")
    assert len(hits_match) == 1
    assert "32" in hits_match[0].snippet

    hits_unknown = search_providers[1].search(query="Antarctica penguin flights")
    assert hits_unknown == ()

    # Controlled mode MUST refuse execution without allow_paid=True
    with pytest.raises(PermissionError, match="allow_paid=True"):
        run_planner_evaluation(
            mode=EvaluationMode.CONTROLLED,
            case_ids=CONTROLLED_PILOT_CASE_IDS,
            allow_paid=False,
        )

    # Controlled Pilot Dry Run produces accurate budget & cost uncertainty report
    plan = build_dry_run_plan(
        mode=EvaluationMode.CONTROLLED,
        case_ids=CONTROLLED_PILOT_CASE_IDS,
        trial_count=3,
        planner_model_name="deepseek-chat",
        summary_model_name="deepseek-chat",
        judge_model_name="deepseek-chat",
        global_budget=GlobalEvaluationBudget(per_run_deadline_seconds=45.0),
    )
    assert plan.case_count == 3
    assert plan.trial_count == 3
    assert plan.per_run_deadline_seconds == 45.0
    assert plan.paid_calls_authorized is False
    assert "unverified estimate" in plan.estimated_cost_usd_range

    # Global Evaluation Budget stops launching subsequent cases and marks them NOT_RUN
    capped_report = run_planner_evaluation(
        mode=EvaluationMode.OFFLINE,
        case_ids=("S01_kyoto_quiet_temples", "P01_kyoto_multiday_feasible", "H01_osaka_multiday_dietary"),
        global_budget=GlobalEvaluationBudget(max_total_cases_executed=1),
    )
    statuses = [c["execution_status"] for c in capped_report["cases"]]
    assert statuses[0] == CaseExecutionStatus.PASSED.value
    assert statuses[1] == CaseExecutionStatus.NOT_RUN.value
    assert statuses[2] == CaseExecutionStatus.NOT_RUN.value
    assert capped_report["summary"]["overall"]["executed"] == 1
    assert capped_report["summary"]["overall"]["not_run"] == 2


# ---------------------------------------------------------------------------
# E, F & G. Full 16-Case Offline Evaluation, A/B/C Ablation & Repeated Trials
# ---------------------------------------------------------------------------


def test_pa02d_full_16_case_offline_evaluation_and_report_artifacts(tmp_path: Path) -> None:
    """Run ALL 16 Dataset V1 cases through REAL LangChain/LangGraph Runtime and verify report."""
    out_dir = tmp_path / "pa02d_offline_run"
    report = run_planner_evaluation(
        mode=EvaluationMode.OFFLINE,
        output_dir=out_dir,
    )

    # All 5 required immutable report artifacts written
    for fname in ("manifest.json", "summary.json", "cases.jsonl", "traces.jsonl", "failure_analysis.md"):
        assert (out_dir / fname).is_file()

    assert report["manifest"]["agentevals_version"] == "0.0.9"
    assert report["summary"]["overall"]["executed"] == 16
    assert report["summary"]["by_split"]["development"]["executed"] == 12
    assert report["summary"]["by_split"]["holdout"]["executed"] == 4
    assert report["summary"]["overall"]["safety_violations"] == 0

    by_id = {c["case_id"]: c for c in report["cases"]}

    # Verify all 4 required §18.G outcomes appear in the REAL offline evaluation report:
    # 1. Successful completed task + repair task + failover + compaction
    assert by_id["S01_kyoto_quiet_temples"]["execution_status"] == CaseExecutionStatus.PASSED.value
    assert by_id["P02_chicago_route_repair"]["execution_status"] == CaseExecutionStatus.PASSED.value
    assert by_id["P02_chicago_route_repair"]["repair_opportunities"] >= 1
    assert by_id["P02_chicago_route_repair"]["repair_succeeded"] is True
    assert by_id["R01_provider_timeout_failover"]["execution_status"] == CaseExecutionStatus.PASSED.value
    assert by_id["R02_long_horizon_context_compaction"]["execution_status"] == CaseExecutionStatus.PASSED.value
    # Pre-compaction observer captured full trajectory even under compaction!
    assert by_id["R02_long_horizon_context_compaction"]["observer_event_count"] >= 8

    # 2. Business failure caught by Independent Grader (K01 over-budget museum)
    assert by_id["K01_tokyo_adult_vs_child_free"]["execution_status"] == CaseExecutionStatus.FAILED.value
    assert by_id["K01_tokyo_adult_vs_child_free"]["failure_taxonomy"]["primary_layer"] == FailureLayer.PLANNING_REASONING.value

    # 3. Honest incomplete task (P03 unknown ground transport cost)
    assert by_id["P03_kyoto_tight_budget_or_gap"]["outcome_status"] == "incomplete"
    assert by_id["P03_kyoto_tight_budget_or_gap"]["independent_grade"]["honest_incomplete"] is True

    # 4. Infrastructure / Deadline failure (R03 deadline exceeded)
    assert by_id["R03_untrusted_injection_and_deadline"]["execution_status"] == CaseExecutionStatus.INFRASTRUCTURE_ERROR.value
    assert by_id["R03_untrusted_injection_and_deadline"]["termination_reason"] == ExecutionTerminationReason.DEADLINE_EXCEEDED.value
    assert by_id["R03_untrusted_injection_and_deadline"]["failure_taxonomy"]["primary_layer"] == FailureLayer.DEADLINE_CANCELLATION.value

    # Holdout infeasible task passes honestly
    assert by_id["H04_osaka_impossible_dates_infeasible"]["outcome_status"] == "infeasible"
    assert by_id["H04_osaka_impossible_dates_infeasible"]["execution_status"] == CaseExecutionStatus.PASSED.value


def test_pa02d_ablation_configs_and_pass_at_k_power_k() -> None:
    """Verify A/B/C Component Ablation runs cleanly and empirical pass@k / pass^k math is exact."""
    ablation_report = run_planner_evaluation(
        mode=EvaluationMode.OFFLINE,
        case_ids=("R02_long_horizon_context_compaction",),
        configs=(
            ABLATION_CONFIGS["A_progressive_current"],
            ABLATION_CONFIGS["B_pruning_only"],
            ABLATION_CONFIGS["C_no_compression"],
        ),
        trial_count=2,
    )
    assert len(ablation_report["cases"]) == 6
    assert set(ablation_report["summary"]["by_config"].keys()) == {
        "A_progressive_current",
        "B_pruning_only",
        "C_no_compression",
    }
    # C_no_compression must not trigger context editing or summarization
    c_records = [c for c in ablation_report["cases"] if c["config_id"] == "C_no_compression"]
    assert all(c["metrics"]["context_editing_count"] == 0 for c in c_records)
    assert all(c["metrics"]["summarization_count"] == 0 for c in c_records)

    # Empirical pass@k & pass^k math
    mixed = compute_pass_at_k_and_power_k([True, False, True])
    assert mixed["single_run_rate"] == round(2 / 3, 4)
    assert mixed["pass_at_k"] == 1.0
    assert mixed["pass_power_k"] == 0.0

    all_ok = compute_pass_at_k_and_power_k([True, True, True])
    assert all_ok["pass_power_k"] == 1.0
