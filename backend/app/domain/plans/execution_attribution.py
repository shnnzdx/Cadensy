"""Server-only, content-free attribution for initial Planner execution."""
from collections import Counter
from threading import Lock
from time import monotonic

from ...agents.planner_agent.contracts import ConstraintEvaluationStatus as Status
from ...agents.planner_agent.execution_measurements import ExecutionMeasurements

# These are fixed application codes, never strings from a prompt, exception,
# research result, or private constraint. Do not extend with entity-level data.
_ELIGIBILITY_CODES = frozenset({
    "EXECUTION_UNSAFE", "ROUTE_EVIDENCE_REQUIRED", "DURATION_UNRESOLVED",
    "CANDIDATE_REJECTED", "OUTCOME_REJECTED", "TERMINATION_REJECTED",
    "SCHEDULE_OR_ROUTE_REJECTED", "UNCLASSIFIED_VALIDATION_FAILURE",
    "SAFETY_CONFLICT", "REQUIRED_CHECK_UNRESOLVED", "CONSTRAINT_REJECTED",
    "EMPTY_ITINERARY", "EMPTY_DAY",
})
_TERMINATION_DETAILS = frozenset({
    "main_model_call_limit", "summary_model_call_limit", "tool_call_limit",
    "graph_recursion_limit", "invalid_tool_call_unrecovered",
})
_DEFERRED_REASONS = frozenset({
    "budget", "duration_missing", "authorization_unavailable", "stale_revision",
    "no_supported_schedule", "hard_constraint_conflict", "missing_mandatory_anchor",
    "missing_placement", "missing_fixed_duration", "missing_visit_durations",
    "no_schedulable_activity", "draft_rejected", "placement_or_entity_missing",
    "dates_missing", "construction_budget", "unsafe_candidate", "new_safety_conflict",
    "unresolved_safety_conflict", "worse_task_coverage", "preserve_existing",
})
_TOOL_STAGES = {
    "search_places": "discovery", "get_place_details": "discovery",
    "update_planning_skeleton": "semantic_skeleton", "update_draft_itinerary": "draft",
    "get_route": "routing", "optimize_itinerary": "optimization",
    "validate_draft_itinerary": "validation", "validate_draft_itinerary_tool": "validation",
    "repair_itinerary": "repair", "submit_planner_outcome": "outcome_submission",
}


class RunTimings:
    """Observer and checkpoint producer. No raw payload is retained."""

    def __init__(self, progress=None):
        self.progress = progress
        self.measurements = ExecutionMeasurements()
        self._lock = Lock()
        self._start = monotonic()
        self._execution_start = None
        self._execution_ms = None
        self._finished_at = None
        self._stage = {"last_observed_stage": "input_loading"}
        self._finished = False

    def bind_run(self, **kwargs):
        # The runtime attaches IDs and a protected registry here. Never retain.
        pass

    def mark(self, stage, **fields):
        with self._lock:
            self._stage.update(last_observed_stage=stage, **fields)

    def input_confirmed(self):
        with self._lock:
            self._execution_start = monotonic()
            self._stage["inputs_confirmed"] = True

    def capture_final_grounding(self, workspace):
        discovery = workspace.last_discovery_result
        draft = workspace.draft_itinerary
        fields = dict(
            inputs_loaded=workspace.brief is not None,
            discovery_completed=discovery is not None,
            skeleton_present=workspace.planning_skeleton is not None,
            draft_installed=draft is not None,
            outcome_submitted=workspace.proposed_outcome is not None,
            snapshot_stale=workspace.snapshot_stale,
            invalid_tool_unrecovered=workspace.invalid_tool_call_unrecovered,
            repair_active=workspace.repair_active,
            registered_route_evidence=len(workspace.route_evidence_by_id),
            required_route_legs=sum(max(0, len(day.activities) - 1) for day in draft.days) if draft else 0,
            planned_route_legs=sum(len(day.planned_legs) for day in draft.days) if draft else 0,
            scheduled_activities=sum(len(day.activities) for day in draft.days) if draft else 0,
        )
        if discovery is not None:
            fields.update(raw_candidates=discovery.raw_candidate_count,
                          eligible_candidates=len(discovery.eligible_places),
                          shortlist_count=len(discovery.shortlist))
        self.mark("validation", **fields)

    def record_report(self, report, checks):
        with self._lock:
            self._stage.update(
                independent_validation_valid=report.is_valid,
                validation_error_count=len(report.errors),
                unresolved_hard_constraints=sum(c.status is Status.INSUFFICIENT_DATA
                                                for c in report.constraint_evaluations),
                violated_hard_constraints=sum(c.status is Status.VIOLATED
                                              for c in report.constraint_evaluations),
                unresolved_required_checks=sum(c.status is not Status.SATISFIED for c in checks),
                route_evidence_missing=any(f.code in ("ROUTE_EVIDENCE_MISSING", "PROTECTED_ROUTE_UNVERIFIED")
                                           for f in report.findings),
            )

    def record_validation_snapshot(self, report):
        # Model-tool observations are not authoritative; final report is.
        pass

    def record(self, event, payload=None, **kwargs):
        tool = (payload or {}).get("tool_name")
        if event in ("tool_call_requested", "planner_progress"):
            if self.progress:
                self.progress(tool)
            if tool in _TOOL_STAGES:
                fields = {"outcome_submission_attempted": True} if tool == "submit_planner_outcome" else {}
                self.mark(_TOOL_STAGES[tool], **fields)

    def timed_provider(self, provider):
        return self.measurements.timed_provider(provider)

    def record_result(self, result, candidate_count):
        m = result.metrics
        with self._lock:
            if self._execution_start is not None:
                self._execution_ms = round((monotonic() - self._execution_start) * 1000, 2)
            self._stage.update(planner_outcome=result.status.value, candidate_handoffs=candidate_count)
            if m is None:
                return
            self._stage.update(termination_reason=m.termination_reason.value,
                               termination_detail=m.termination_detail if m.termination_detail in _TERMINATION_DETAILS else None,
                               budget_exhausted=m.budget_exhausted, cleanup_completed=m.cleanup_completed,
                               unfinished_sync_operations=m.unfinished_sync_operations,
                               first_skeleton_turn=m.first_skeleton_turn, first_draft_turn=m.first_draft_turn)
            # The reliability events may contain references/other data. Select
            # only fixed fields from known controller events, never save an event.
            readiness = [e for e in m.reliability_diagnostics if e.get("kind") == "readiness"]
            if readiness:
                for key in ("eligible", "placed", "supported", "missing_placement", "missing_duration", "missing_fixed"):
                    value = readiness[-1].get(key)
                    if type(value) is int and value >= 0:
                        self._stage["readiness_" + key] = value
            self._stage["provisional_early_exit"] = any(
                e.get("kind") == "provisional_ready_early_exit" for e in m.reliability_diagnostics)
            reasons = Counter(e.get("reason") for e in m.reliability_diagnostics
                              if e.get("kind") in ("deferred", "candidate_rejected", "readiness_repair_requested", "preserved")
                              and e.get("reason") in _DEFERRED_REASONS)
            if reasons:
                self._stage["progression_reasons"] = dict(reasons)

    def no_handoff(self):
        with self._lock:
            s = self._stage
            if s.get("candidate_handoffs", 0) > 1:
                reason = "multiple_candidate_handoffs"
            elif not s.get("inputs_loaded", False):
                reason = "input_or_runtime_stopped"
            elif s.get("snapshot_stale"):
                reason = "stale_input"
            elif s.get("invalid_tool_unrecovered"):
                reason = "tool_recovery_exhausted"
            elif s.get("draft_installed"):
                reason = "handoff_not_eligible"
            elif s.get("discovery_completed") and not s.get("shortlist_count"):
                reason = "shortlist_empty"
            elif not s.get("skeleton_present"):
                reason = "no_semantic_proposal"
            elif s.get("readiness_missing_duration"):
                reason = "duration_unresolved"
            elif s.get("readiness_missing_placement"):
                reason = "placement_unresolved"
            elif any(s.get("progression_reasons", {}).get(reason) for reason in (
                    "no_supported_schedule", "hard_constraint_conflict")):
                reason = "optimization_rejected"
            else:
                reason = "draft_not_installed"
            s.update(last_observed_stage="candidate_handoff", failure_reason=reason)

    def eligibility(self, result):
        codes = {c if c in _ELIGIBILITY_CODES else "VALIDATION_REJECTED" for c in result.blocking_codes}
        self.mark("workspace_eligibility", workspace_eligible=result.eligible,
                  eligibility_blockers=sorted(codes))
        if not result.eligible:
            self.mark("workspace_eligibility", failure_reason="workspace_rejected")

    def record_failure(self, code):
        allowed = {"STALE_INPUT", "STALE_CANDIDATE", "ORGANIZER_REQUIRED",
                   "WORKSPACE_EXISTS", "SHUTDOWN", "RUN_FENCE_REJECTED",
                   "CANCELLED", "CANDIDATE_REJECTED", "ROUTE_EVIDENCE_REQUIRED",
                   "RUNTIME_CONFIGURATION_ERROR", "PLANNER_EXECUTION_FAILED",
                   "PUBLICATION_FAILED"}
        with self._lock:
            self._stage["failure_reason"] = code if code in allowed else "EXECUTION_FAILED"

    def finish(self):
        with self._lock:
            if not self._finished:
                self._finished = True
                self._finished_at = monotonic()
                if self._execution_ms is None and self._execution_start is not None:
                    self._execution_ms = round((self._finished_at - self._execution_start) * 1000, 2)

    def snapshot(self):
        measured = self.measurements.snapshot()
        with self._lock:
            end = self._finished_at if self._finished_at is not None else monotonic()
            execution_ms = self._execution_ms
            if execution_ms is None and self._execution_start is not None:
                execution_ms = round((end - self._execution_start) * 1000, 2)
            return {**measured,
                    "measurement_state": "finished" if self._finished else "checkpoint",
                    "execution_ms": execution_ms,
                    "run_elapsed_ms": round((end - self._start) * 1000, 2),
                    "stage_attribution": dict(self._stage)}
