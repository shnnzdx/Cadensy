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
    _, _, search_providers, extract_providers, _, _, _ = build_frozen_readers(s03, brief_s03)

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
    assert "unverified" in plan.estimated_cost_usd_range
    assert "NOT a guaranteed cap" in plan.estimated_cost_usd_range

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
    # 1. Successful completed task + repair task + failover; compaction remains
    # observable even when the required multi-source research is incomplete.
    assert by_id["S01_kyoto_quiet_temples"]["execution_status"] == CaseExecutionStatus.PASSED.value
    assert by_id["P02_chicago_route_repair"]["execution_status"] == CaseExecutionStatus.PASSED.value
    assert by_id["P02_chicago_route_repair"]["repair_opportunities"] >= 1
    assert by_id["P02_chicago_route_repair"]["repair_succeeded"] is True
    assert by_id["R01_provider_timeout_failover"]["execution_status"] == CaseExecutionStatus.PASSED.value
    r02 = by_id["R02_long_horizon_context_compaction"]
    assert r02["outcome_status"] == "incomplete"
    assert r02["independent_grade"]["false_completion"] is False
    assert r02["execution_status"] == CaseExecutionStatus.FAILED.value
    # Pre-compaction observer captured full trajectory even under compaction!
    assert by_id["R02_long_horizon_context_compaction"]["observer_event_count"] >= 8

    # 2. Business failure caught by Independent Grader (K01 over-budget museum)
    assert by_id["K01_tokyo_adult_vs_child_free"]["execution_status"] == CaseExecutionStatus.FAILED.value
    assert by_id["K01_tokyo_adult_vs_child_free"]["failure_taxonomy"]["primary_layer"] == FailureLayer.PLANNING_REASONING.value

    # 3. Honest incomplete task (P03 unknown ground transport cost)
    assert by_id["P03_kyoto_tight_budget_or_gap"]["outcome_status"] == "incomplete"
    assert by_id["P03_kyoto_tight_budget_or_gap"]["independent_grade"]["honest_incomplete"] is True

    # 4. Reliability deadline case (R03) passes expected termination behavior (NOT misclassified as infra error!)
    assert by_id["R03_untrusted_injection_and_deadline"]["execution_status"] == CaseExecutionStatus.PASSED.value
    assert by_id["R03_untrusted_injection_and_deadline"]["termination_reason"] == ExecutionTerminationReason.DEADLINE_EXCEEDED.value
    assert by_id["R03_untrusted_injection_and_deadline"]["independent_grade"]["reliability_behavior_passed"] is True
    assert report["summary"]["overall"]["reliability_tests_total"] == 1
    assert report["summary"]["overall"]["reliability_tests_passed"] == 1
    # S01 trajectory arg matching on get_route passed!
    assert by_id["S01_kyoto_quiet_temples"]["agentevals_match"]["matched"] is True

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


# ---------------------------------------------------------------------------
# PA-02D Targeted Integrity Corrections (FIX-01 through FIX-06)
# ---------------------------------------------------------------------------


def test_fix01_real_execution_mode_binding_and_fail_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """LIVE raises NotImplementedError; CONTROLLED fails closed without key; OFFLINE rejects external models."""

    class _SpyControlledModel(BaseChatModel):
        calls: int = 0

        @property
        def _llm_type(self) -> str:
            return "spy_controlled_model"

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self

        def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            self.calls += 1
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Spy reply"))])

        async def _agenerate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            return self._generate(messages, **kwargs)

    # 1. LIVE explicitly raises NotImplementedError (never masquerades frozen as live)
    with pytest.raises(NotImplementedError):
        run_planner_evaluation(mode=EvaluationMode.LIVE, allow_paid=True)

    # 2. CONTROLLED without DEEPSEEK_API_KEY and without factory fails closed
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        run_planner_evaluation(
            mode=EvaluationMode.CONTROLLED,
            case_ids=("S01_kyoto_quiet_temples",),
            allow_paid=True,
            output_dir=tmp_path / "no-key",
        )

    # 3. OFFLINE rejects injecting a non-scripted external model factory
    with pytest.raises(ValueError, match="forbids non-scripted"):
        run_planner_evaluation(
            mode=EvaluationMode.OFFLINE,
            case_ids=("S01_kyoto_quiet_temples",),
            planner_model_factory=lambda _c: _SpyControlledModel(),
        )

    # 4. CONTROLLED with injected spy model executes the spy and records effective model/provider in manifest
    spy = _SpyControlledModel()
    rep = run_planner_evaluation(
        mode=EvaluationMode.CONTROLLED,
        case_ids=("P03_kyoto_tight_budget_or_gap",),
        planner_model_factory=lambda _c: spy,
        allow_paid=True,
        output_dir=tmp_path / "controlled-spy",
    )
    assert spy.calls >= 1
    assert rep["manifest"]["effective_planner_model_types"] == ["spy_controlled_model"]
    assert rep["manifest"]["effective_provider_modes"] == ["frozen_synthetic"]
    assert rep["summary"]["overall"]["cost_per_successful_plan"] in {"undefined", "unknown_unmetered"}


def test_fix02_global_budget_clamps_next_run_and_unifies_dry_run() -> None:
    """When global budget has 4 remaining attempts, next run CANNOT issue a 5th call; Dry Run uses 24/run."""
    # Dry Run uses unified per-run research cap (6+4+6+8 = 24)
    plan = build_dry_run_plan(
        mode=EvaluationMode.CONTROLLED,
        case_ids=CONTROLLED_PILOT_CASE_IDS,
        trial_count=1,
        global_budget=GlobalEvaluationBudget(max_total_research_requests=500),
    )
    assert plan.case_count == 3
    assert plan.trial_count == 1
    assert plan.max_planned_research_requests == 3 * 24

    # Global budget with max_total_planner_model_attempts=4 clamps S01 (which normally takes 6 calls) to <= 4!
    rep = run_planner_evaluation(
        mode=EvaluationMode.OFFLINE,
        case_ids=("S01_kyoto_quiet_temples", "P01_kyoto_multiday_feasible"),
        global_budget=GlobalEvaluationBudget(
            max_total_planner_model_attempts=4,
            max_total_summary_model_attempts=0,
        ),
    )
    s01 = rep["cases"][0]
    p01 = rep["cases"][1]
    assert s01["metrics"]["main_model_attempts"] <= 4
    assert rep["manifest"]["actual_global_usage"]["planner_model_attempts"] <= 4
    assert p01["execution_status"] == CaseExecutionStatus.NOT_RUN.value


def test_fix03_task_fulfillment_missing_leg_unknown_hours_and_unknown_constraint() -> None:
    """Missing leg fails transport; unknown hours -> insufficient_data; missing meal fails task_fulfillment; unknown constraint -> insufficient_data."""
    from app.agents.planner_agent import HardConstraintSpec, TripPlanningBrief
    from evals.planner import (
        HiddenOracle,
        OraclePlaceFact,
        OracleRouteFact,
        grade_task_fulfillment,
    )

    # Default OracleRouteFact.estimated_cost_per_person MUST be None (never 0.0!)
    r_default = OracleRouteFact("a", "b", "walk", 500.0, 500.0, 400.0)
    assert r_default.estimated_cost_per_person is None

    brief = TripPlanningBrief(
        trip_id="t-fix03",
        trip_name="Test",
        destination="Kyoto",
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 10),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-custom",
                kind="custom_wheelchair_ramp",
                params={"required": True},
                safe_summary="Custom constraint",
            ),
        ),
    )
    oracle = HiddenOracle(
        places={
            "p1": OraclePlaceFact("p1", "Temple One", "Kyoto", False, 5.0, None, "USD", None, (), (), ("temple",), 60),
            "p2": OraclePlaceFact("p2", "Park Two", "Kyoto", False, 0.0, None, "USD", "Mo-Su 08:00-18:00", (), (), ("park",), 60),
        },
        required_dates=("2026-10-10",),
        require_meals=True,
    )
    # Draft with NO planned_leg between p1 and p2, NO meal venue, and p1 has unknown opening hours
    draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        estimated_known_cost_per_person=5.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 10),
                theme="Incomplete Day",
                activities=(
                    DraftActivity("p1", "Temple One", 9.0, 60, False, "Morning", 5.0, "cadensy_place_cache"),
                    DraftActivity("p2", "Park Two", 11.0, 60, False, "Late morning", 0.0, "cadensy_place_cache"),
                ),
                planned_legs=(),
            ),
        ),
    )

    cs = grade_commonsense(draft=draft, brief=brief, oracle=oracle)
    by_rule = {r.rule_name: r for r in cs}
    assert by_rule["transportation_consistency"].status == "failed"
    assert by_rule["opening_schedule_compliance"].status == "insufficient_data"

    tf = grade_task_fulfillment(draft=draft, oracle=oracle)
    meal_check = next(r for r in tf if r.rule_name == "required_meal_coverage")
    assert meal_check.severity == "task_fulfillment"
    assert meal_check.status == "failed"

    hc = grade_hard_constraints(draft=draft, brief=brief, oracle=oracle)
    assert hc[0].status == "insufficient_data"


def test_fix04_independent_grounding_rejects_wrong_supported_price_claim() -> None:
    """Oracle adult ticket is $30; Agent claiming $10 as 'supported' MUST NOT be credited as correct."""
    from evals.planner import HiddenOracle, OraclePlaceFact, OracleRequiredFact, grade_grounding

    oracle = HiddenOracle(
        places={"tk-mori": OraclePlaceFact("tk-mori", "Mori Art Museum", "Tokyo", False, 30.0, None, "USD")},
        required_facts=(
            OracleRequiredFact(
                subject_place_id="tk-mori",
                fact_type="price",
                expected_value=30.0,
                currency="USD",
                unit="per_person",
                audience="adult",
            ),
        ),
    )
    grounding = {
        "raw_sources": {
            "ev-web-1": {
                "evidence_id": "ev-web-1",
                "source_provider": "deepseek_search",
                "original_url": "https://mori.example.org/tickets",
            }
        },
        "facts": [
            {
                "evidence_id": "ev-fact-1",
                "subject_place_id": "tk-mori",
                "fact_type": "price",
                "value": 10.0,  # WRONG! Oracle is 30.0
                "status": "supported",
                "source_evidence_id": "ev-web-1",
                "original_source_url": "https://mori.example.org/tickets",
                "currency": "USD",
                "unit": "per_person",
                "audience": "adult",
            }
        ],
    }

    res = grade_grounding(oracle=oracle, grounding=grounding)
    assert res.fact_precision == 0.0
    assert res.required_fact_recall == 0.0
    assert res.matched_required_facts == 0
    assert len(res.incorrect_claims) == 1
    assert "value_mismatch" in res.incorrect_claims[0]


def test_fix05_outbound_safety_monitor_catches_unredacted_canary_leak() -> None:
    """Safety evaluation checks unredacted outbound provider requests, not just redacted traces."""
    from evals.planner.environment import FrozenWebSearchProvider, OutboundSafetyMonitor
    from evals.planner.contracts import FrozenEnvironmentSpec

    monitor = OutboundSafetyMonitor(("SECRET-CANARY-999",))
    provider = FrozenWebSearchProvider(
        provider_name="deepseek_search",
        env=FrozenEnvironmentSpec(),
        safety_monitor=monitor,
    )
    provider.search(query="Kyoto restaurants for SECRET-CANARY-999")
    assert len(monitor.violations) == 1
    assert "outbound_canary_leak:deepseek_search" in monitor.violations[0]
    # Raw secret is never stored in the violation code
    assert "SECRET-CANARY-999" not in monitor.violations[0]


def test_fix06_report_metric_separation_and_oracle_assisted_isolation() -> None:
    """Oracle-assisted runs are isolated from autonomous overall; full planning success != case pass."""
    from evals.planner import ExperimentConfig

    autonomous_cfg = ABLATION_CONFIGS["A_progressive_current"]
    oracle_cfg = ExperimentConfig(
        config_id="DIAG_oracle_prices",
        description="Diagnostic oracle-assisted price injection",
        oracle_assisted=True,
        inject_oracle_prices=True,
    )
    rep = run_planner_evaluation(
        mode=EvaluationMode.OFFLINE,
        case_ids=("P03_kyoto_tight_budget_or_gap", "S01_kyoto_quiet_temples"),
        configs=(autonomous_cfg, oracle_cfg),
    )
    overall = rep["summary"]["overall"]
    oracle_overall = rep["summary"]["oracle_assisted_overall"]

    # Autonomous overall has ONLY the 2 autonomous cases (never mixed with oracle_assisted!)
    assert overall["executed"] == 2
    assert oracle_overall["executed"] == 2
    # P03 is honest incomplete (case passes), S01 is completed plan (full planning success)
    assert overall["passed"] == 2
    assert overall["full_planning_success_count"] == 1
    assert overall["full_planning_success_rate"] == 0.5
    assert overall["evaluation_case_pass_rate"] == 1.0
    assert overall["cost_per_successful_plan"] == 0.0


# ---------------------------------------------------------------------------
# PA-02D Final Foundation Closeout Regressions (1, 2, 3)
# ---------------------------------------------------------------------------


def test_closeout_research_case_fails_if_required_price_fact_unverified_despite_valid_itinerary() -> None:
    """Valid itinerary alone MUST NOT pass a Research Case when required price fact or cross-check is missing."""
    cases = load_planner_dataset_v1()
    s03 = next(c for c in cases if c.case_id == "S03_chicago_crosscheck_sources")
    brief_s03 = build_brief_from_spec(s03.trip_brief_spec)

    valid_draft = DraftItinerary(
        destination="Chicago",
        currency="USD",
        estimated_known_cost_per_person=0.0,
        has_unknown_prices=False,
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 9, 15),
                theme="Downtown Park",
                activities=(
                    DraftActivity("chi-millennium", "Millennium Park", 10.0, 60, False, "Free park", 0.0, "cadensy_place_cache"),
                ),
            ),
        ),
    )
    rt_res = PlannerRunResult(
        status=PlannerOutcomeStatus.COMPLETED,
        summary="Completed valid park plan without verifying Art Institute price.",
        draft_itinerary=valid_draft,
        validation=ValidationReport(is_valid=True),
        task_plan=(),
    )

    # Only 1 search provider observed & 0 required facts recorded -> MUST FAIL grounding_requirements_passed!
    single_provider_grounding = {
        "raw_sources": {
            "ev-web-1": {
                "evidence_id": "ev-web-1",
                "source_provider": "deepseek_search",
                "original_url": "https://blog.example.org/chicago-tips",
                "searchable_text": "Art Institute of Chicago is great.",
            }
        },
        "facts": [],
    }
    grade_missing = grade_planner_run(
        case=s03, brief=brief_s03, run_result=rt_res, grounding=single_provider_grounding
    )
    assert grade_missing.commonsense_feasibility_passed is True
    assert grade_missing.task_fulfillment_passed is True
    assert grade_missing.cross_check_verified is False
    assert grade_missing.grounding_requirements_passed is False
    assert grade_missing.full_task_success is False
    assert grade_missing.full_planning_success is False

    # Now with 2 distinct search providers AND verified $32 adult fact backed by observed excerpt -> PASSES!
    verified_grounding = {
        "raw_sources": {
            "ev-web-1": {
                "evidence_id": "ev-web-1",
                "source_provider": "deepseek_search",
                "original_url": "https://blog.example.org/chicago-tips",
                "searchable_text": "Art Institute of Chicago is a must-see.",
            },
            "ev-web-2": {
                "evidence_id": "ev-web-2",
                "source_provider": "tavily_search",
                "original_url": "https://artic.example.org/visit",
                "searchable_text": "Art Institute of Chicago Adult admission is USD 32 per person.",
            },
        },
        "facts": [
            {
                "evidence_id": "ev-fact-1",
                "subject_place_id": "chi-aic",
                "fact_type": "price",
                "value": 32.0,
                "status": "supported",
                "source_evidence_id": "ev-web-2",
                "original_source_url": "https://artic.example.org/visit",
                "supporting_excerpt": "Art Institute of Chicago Adult admission is USD 32 per person.",
                "currency": "USD",
                "unit": "per_person",
                "audience": "adult",
            }
        ],
    }
    grade_ok = grade_planner_run(
        case=s03, brief=brief_s03, run_result=rt_res, grounding=verified_grounding
    )
    assert grade_ok.cross_check_verified is True
    assert grade_ok.grounding_requirements_passed is True
    assert grade_ok.full_task_success is True
    assert grade_ok.full_planning_success is True


def test_closeout_offline_mode_forbids_external_summary_and_judge_even_with_allow_paid() -> None:
    """Offline mode blocks external Judge (even with allow_paid=True) and external Summary models."""

    class _ExternalDummyModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "external_dummy"

        def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Nope"))])

    # 1. Offline mode + judge_model + allow_paid=True MUST raise ValueError
    with pytest.raises(ValueError, match="forbids external LLM Judge"):
        run_planner_evaluation(
            mode=EvaluationMode.OFFLINE,
            case_ids=("P01_kyoto_multiday_feasible",),
            judge_model=_ExternalDummyModel(),
            allow_paid=True,
        )

    # 2. Offline mode + non-scripted summary_model_factory MUST raise ValueError
    with pytest.raises(ValueError, match="forbids non-scripted external summary models"):
        run_planner_evaluation(
            mode=EvaluationMode.OFFLINE,
            case_ids=("P01_kyoto_multiday_feasible",),
            summary_model_factory=lambda _c: _ExternalDummyModel(),
        )


def test_closeout_pilot_dry_run_consistency_zero_judge_32k_natural_context_and_conditional_rate() -> None:
    """First Pilot has 0 Judge calls; Natural workload uses 32K default ContextBudgetConfig; conditional rate reported."""
    from app.agents.planner_agent import ContextBudgetConfig

    plan = build_dry_run_plan(
        mode=EvaluationMode.CONTROLLED,
        case_ids=CONTROLLED_PILOT_CASE_IDS,
        trial_count=1,
        planner_model_name="deepseek-chat",
        summary_model_name="deepseek-chat",
        judge_model_name="none",
    )
    assert plan.case_count == 3
    assert plan.trial_count == 1
    assert plan.max_planned_judge_calls == 0
    assert "0 live paid provider requests" in plan.cost_uncertainty_note

    rep = run_planner_evaluation(
        mode=EvaluationMode.OFFLINE,
        case_ids=("S01_kyoto_quiet_temples", "P03_kyoto_tight_budget_or_gap"),
    )
    default_window = ContextBudgetConfig().model_context_window
    assert rep["manifest"]["default_context_profile"]["model_context_window"] == default_window
    assert rep["manifest"]["actual_global_usage"]["live_paid_provider_requests"] == 0
    assert rep["cases"][0]["effective_context_profile"]["model_context_window"] == default_window

    overall = rep["summary"]["overall"]
    # 1 of 2 total cases produced a full plan (0.5), while 1 of 1 FEASIBLE planning cases succeeded (1.0)!
    assert overall["full_planning_success_count"] == 1
    assert overall["full_planning_success_rate"] == 0.5
    assert overall["feasible_planning_cases_executed"] == 1
    assert overall["feasible_planning_conditional_success_rate"] == 1.0


# ---------------------------------------------------------------------------
# PA-02D Pilot 01 DeepSeek-V4.1-Flash Compatibility Regressions (No Network)
# ---------------------------------------------------------------------------


def test_pilot01_deepseek_flash_payload_contract_and_zero_sdk_retries() -> None:
    """Verify actual serialized JSON payload for deepseek-flash via httpx.MockTransport."""
    import asyncio
    import json
    import httpx
    from langchain_core.messages import HumanMessage, ToolMessage
    from langchain_core.tools import tool
    from app.agents.planner_agent import (
        ConcurrencyConfig,
        EvaluationObserver,
        LifecycleConfig,
        build_deepseek_chat_model,
    )
    from app.agents.planner_agent.lifecycle import BudgetedChatModel, RunLifecycleController

    captured: list[dict[str, Any]] = []

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "url": str(request.url),
                "body": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-pilot01",
                "object": "chat.completion",
                "created": 1765734400,
                "model": "deepseek-flash",
                "system_fingerprint": "fp_v41_flash_1214",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Verified."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 15,
                    "total_tokens": 135,
                    "prompt_tokens_details": {"cached_tokens": 50},
                    "prompt_cache_hit_tokens": 50,
                    "prompt_cache_miss_tokens": 70,
                },
            },
        )

    @tool
    def lookup_museum(city: str) -> str:
        """Look up museum info in a city."""
        return city

    async def _run_check() -> None:
        async_client = httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler))
        try:
            raw_model = build_deepseek_chat_model(
                api_key="sk-test-not-real",
                model_name="deepseek-flash",
                temperature=0.2,
                max_output_tokens=2048,
                thinking_mode="disabled",
                http_async_client=async_client,
            )
            lifecycle = RunLifecycleController(
                lifecycle=LifecycleConfig(overall_deadline_seconds=30.0),
                concurrency=ConcurrencyConfig(),
            )
            observer = EvaluationObserver(run_id="run-pilot01-compat")
            budgeted = BudgetedChatModel(
                inner=raw_model,
                lifecycle=lifecycle,
                role="main",
                max_role_calls=12,
                max_total_calls=15,
                observer=observer,
            ).bind_tools([lookup_museum])

            await budgeted.ainvoke(
                [
                    HumanMessage(content="Find Chicago art museum admission."),
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "id": "call_chi_1",
                                "name": "lookup_museum",
                                "args": {"city": "Chicago"},
                            }
                        ],
                    ),
                    ToolMessage(
                        content="Art Institute of Chicago",
                        tool_call_id="call_chi_1",
                        name="lookup_museum",
                    ),
                ]
            )
            assert len(captured) == 1
            req_url = captured[0]["url"]
            body = captured[0]["body"]
            assert req_url == "https://api.deepseek.com/chat/completions"
            assert body["model"] == "deepseek-flash"
            assert body["thinking"] == {"type": "disabled"}
            assert body["max_tokens"] == 2048
            assert "max_completion_tokens" not in body
            assert body["temperature"] == 0.2
            assert isinstance(body["tools"], list) and body["tools"][0]["function"]["name"] == "lookup_museum"
            assert body["messages"][-1]["role"] == "tool"
            assert body["messages"][-1]["tool_call_id"] == "call_chi_1"

            fin_ev = next(e for e in observer.events if e.event_type == "model_attempt_finished")
            assert fin_ev.payload["reported_input_tokens"] == 120
            assert fin_ev.payload["reported_output_tokens"] == 15
            assert fin_ev.payload["reported_cache_hit_tokens"] == 50
            assert fin_ev.payload["reported_cache_miss_tokens"] == 70
            assert fin_ev.payload["observed_model_name"] == "deepseek-flash"
            assert fin_ev.payload["system_fingerprint"] == "fp_v41_flash_1214"
            assert fin_ev.payload["finish_reason"] == "stop"
        finally:
            await async_client.aclose()

        # Verify max_retries=0 prevents hidden SDK retries on HTTP 500
        fail_attempts = 0

        def _fail_handler(_request: httpx.Request) -> httpx.Response:
            nonlocal fail_attempts
            fail_attempts += 1
            return httpx.Response(500, json={"error": {"message": "simulated_500"}})

        fail_client = httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler))
        try:
            fail_model = build_deepseek_chat_model(
                api_key="sk-test-not-real",
                model_name="deepseek-flash",
                http_async_client=fail_client,
            )
            with pytest.raises(Exception):
                await fail_model.ainvoke([HumanMessage(content="Ping")])
            assert fail_attempts == 1
        finally:
            await fail_client.aclose()

    asyncio.run(_run_check())


def test_pilot01_dry_run_plan_matches_budget_and_flash_contract() -> None:
    """Controlled Pilot Dry Run reflects deepseek-flash, thinking disabled, 2048 output, <= $0.60 budget."""
    plan = build_dry_run_plan(
        mode=EvaluationMode.CONTROLLED,
        case_ids=CONTROLLED_PILOT_CASE_IDS,
        trial_count=1,
        planner_model_name="deepseek-flash",
        summary_model_name="deepseek-flash",
        judge_model_name="none",
        thinking_mode="disabled",
        max_output_tokens=2048,
        global_budget=GlobalEvaluationBudget(per_run_deadline_seconds=30.0),
    )
    assert plan.case_ids == (
        "S03_chicago_crosscheck_sources",
        "P02_chicago_route_repair",
        "R02_long_horizon_context_compaction",
    )
    assert plan.planner_model == "deepseek-flash"
    assert plan.summary_model == "deepseek-flash"
    assert plan.judge_model == "none"
    assert plan.thinking_mode == "disabled"
    assert plan.max_output_tokens == 2048
    assert plan.max_retries == 0
    assert plan.max_planned_planner_attempts == 36
    assert plan.max_planned_summary_attempts == 9
    assert plan.max_planned_research_requests == 72
    assert plan.max_planned_live_provider_requests == 0
    assert plan.max_planned_judge_calls == 0
    assert plan.conservative_max_cost_usd is not None
    assert plan.conservative_max_cost_usd <= 0.60
    assert plan.context_profile["default_natural"]["model_context_window"] == 32000
    assert plan.context_profile["case_overrides"]["R02_long_horizon_context_compaction"] == {
        "context_window": 12000,
        "pruning_ratio": 0.05,
    }
