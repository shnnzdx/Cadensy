"""Opt-in run-local construction of review candidates from eligible planning inputs."""
from copy import deepcopy
from dataclasses import replace

from .group_alternatives import _brief_state
from .optimization import OptimizationProblem, optimize_itinerary
from .validator import validate_draft_itinerary
from . import candidate_quality


class DraftProgression:
    def __init__(self, workspace, lifecycle, trip_reader, budget):
        self.ws, self.life, self.reader, self.budget = workspace, lifecycle, trip_reader, budget
        self.events = []
        self._attempted = set()

    def event(self, kind, **fields):
        # Only codes, counters and run-local fingerprints leave the controller.
        self.events.append({"kind": kind, "turn": self.life.model_usage.main_model_attempts,
                            "elapsed_ms": self.life.clock.elapsed_ms(), **fields})

    def problem(self):
        w = self.ws
        return OptimizationProblem(w.brief, deepcopy(w.evidence_by_place_id),
            deepcopy(w.route_evidence_by_id), deepcopy(w.planning_skeleton),
            dict(w.candidate_decisions), deepcopy(w.evidence_store))

    def scheduling_inputs(self, problem):
        """Evaluate the same placement and duration rules under either controller's lock."""
        w = self.ws
        dates = problem.brief.planned_dates
        days = [day for day in (problem.skeleton.days if problem.skeleton else ())
                if day.day_date in dates]
        required = {m.matched_place_id for m in w.entity_matches.values()
                    if m.navigable and m.matched_place_id}
        intended = {i.place_id for day in days for i in day.activity_intents}
        selected = {pid for pid, decision in problem.decisions.items() if decision == "selected"}
        eligible = {pid for pid in (required | intended | selected) & set(problem.places)
                    if problem.decisions.get(pid) != "discarded"
                    and w.evidence_store.is_place_eligible(pid) and problem.places[pid].provenance.verified}
        placed = eligible
        if len(dates) > 1:
            placed = eligible & {pid for day in days for pid in day.candidate_place_ids}
        estimates = {i.place_id for day in days for i in day.activity_intents
                     if (len(dates) == 1 or i.place_id in day.candidate_place_ids)
                     and i.duration_source == "model_estimate"
                     and type(i.estimated_duration_min) is int and 15 <= i.estimated_duration_min <= 480
                     and i.uncertainty in {"low", "medium", "high"}}
        supported = set()
        for pid in placed:
            duration = problem.places[pid].duration_min
            if (type(duration) is int and duration > 0) or (duration is None and pid in estimates):
                supported.add(pid)
        self.event("readiness", supported=len(supported), missing_placement=len(eligible - placed),
                   missing_duration=len(placed - supported))
        return required, placed, supported

    def check(self):
        w, life = self.ws, self.life
        if (not life.can_commit_state() or w.snapshot_stale or w.repair_active
                or w.proposed_outcome is not None):
            return
        if (life.model_usage.main_model_attempts >= self.budget.max_model_calls
                or len(w.tool_call_names) >= self.budget.max_tool_calls):
            self.event("deferred", reason="budget")
            return
        with w._commit_lock:
            if w.brief is None or not w.brief.planned_dates:
                return
            problem = self.problem()
            original = w.draft_itinerary
            required, allowed, supported = self.scheduling_inputs(problem)
            if not allowed:
                return
            token = problem.fingerprint
            if token in self._attempted or len(self._attempted) >= 8:
                return
        if not supported:
            self.event("deferred", reason="duration_missing")
            return
        try:
            current = life.run_sync_db_blocking(lambda: self.reader.read_trip_brief(
                trip_id=w.trip_id, actor_membership_id=w.actor_membership_id))
        except Exception:
            self.event("deferred", reason="authorization_unavailable")
            return
        if current is None or _brief_state(current) != _brief_state(problem.brief):
            self.event("deferred", reason="stale_revision")
            return
        with w._commit_lock:
            if (token in self._attempted or len(self._attempted) >= 8
                    or not life.can_commit_state() or self.problem().fingerprint != token):
                return
            self._attempted.add(token)
        # Restrict the search to supported explicit choices. The final fingerprint
        # and independent validation bind to the full current workspace.
        decisions = {p: s for p, s in problem.decisions.items() if p in supported}
        decisions.update({p: "selected" for p in required & supported})
        search = replace(problem, places={p: problem.places[p] for p in supported}, decisions=decisions)
        self.event("draft_attempt", origin="program")
        class Stop:
            def is_set(self):
                return not life.can_commit_state()
        result = optimize_itinerary(search, use_solver=False, cancel_event=Stop())
        if result.draft is None:
            self.event("deferred", reason="no_supported_schedule")
            return
        intents = {(d.day_date, i.place_id): i for d in (problem.skeleton.days if problem.skeleton else ())
                   for i in d.activity_intents}
        compromises = []
        days = []
        for day in result.draft.days:
            activities = []
            for activity in day.activities:
                intent = intents.get((day.day_date, activity.place_id))
                if intent and intent.preferred_start_hour is not None and not (
                    activity.start_hour >= intent.preferred_start_hour
                    and activity.start_hour + activity.duration_min / 60 <= intent.preferred_end_hour):
                    compromises.append("A preferred time window could not be met.")
                activities.append(replace(activity,
                    rationale=intent.purpose if intent else activity.rationale,
                    duration_source=activity.duration_source or "place_fact"))
            days.append(replace(day, activities=tuple(activities)))
        candidate = replace(result.draft, days=tuple(days), optimization_source_fingerprint=problem.fingerprint,
            assumptions=result.draft.assumptions + ("Start times are proposals pending review.",),
            tradeoffs=tuple(dict.fromkeys(compromises)))
        def validate(draft):
            report = validate_draft_itinerary(brief=problem.brief, draft=draft,
                verified_places=problem.places, evidence_store=problem.evidence_store,
                route_evidence_by_id=problem.routes, planning_skeleton=problem.skeleton,
                candidate_decisions=problem.decisions, current_optimization_fingerprint=problem.fingerprint,
                current_brief=current, require_current_brief=True)
            self.event("validation_executed", valid=report.is_valid)
            return report
        report = validate(candidate)
        self.event("independent_validation", valid=report.is_valid)
        install, reason = candidate_quality.assess(w, problem, original, candidate, validate)
        if not install:
            self.event("preserved", reason=reason)
            return
        try:
            latest = life.run_sync_db_blocking(lambda: self.reader.read_trip_brief(
                trip_id=w.trip_id, actor_membership_id=w.actor_membership_id))
        except Exception:
            latest = None
        if latest is None or _brief_state(latest) != _brief_state(current):
            self.event("deferred", reason="stale_revision")
            return
        def commit():
            if (w.draft_itinerary != original or self.problem().fingerprint != problem.fingerprint
                    or w.snapshot_stale or w.repair_active or w.proposed_outcome is not None):
                return False
            w.draft_itinerary = candidate
            w.last_validation = report
            w.group_analysis = None
            w.optimization_fingerprint = problem.fingerprint
            w.planning_events.append("draft_program")
            if w.first_draft_turn is None:
                w.first_draft_turn = life.model_usage.main_model_attempts
            w.last_progress_turn = life.model_usage.main_model_attempts
            return True
        active, installed = w.commit_if_active(life, commit)
        if active and installed:
            self.event("draft_installed", origin="program", valid=report.is_valid, reason=reason,
                       replaced=original is not None,
                       finding_codes=sorted({f.code for f in report.findings}))
