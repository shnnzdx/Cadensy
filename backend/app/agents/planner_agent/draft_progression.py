"""Unified opt-in run-local draft progression, bounded evidence research, and validation."""
from copy import deepcopy
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from datetime import date
import threading

from . import candidate_quality, necessary_research
from .contracts import EntityResolutionStatus, EvidenceStatus, FactSourceKind, TransportMode, VerificationLevel
from .effective_facts import current_fact_support
from .execution_measurements import measure_execution
from .duration_resolution import resolve_duration, fixed_duration, editable_visit
from .goal_visibility import public_fact_templates
from .group_alternatives import _brief_state
from .optimization import OptimizationProblem, optimize_itinerary
from .validator import validate_draft_itinerary


def _default_duration_source(place):
    if place is not None and place.provenance.source is FactSourceKind.CADENSY_TRIP_STORE:
        return "user_provided"
    return "place_fact"


_EARLY_EXIT_EXTERNAL_EVIDENCE_CODES = frozenset({
    "UNKNOWN_OPENING_HOURS",
    "UNKNOWN_PRICE",
    "UNKNOWN_DURATION",
    "ROUTE_EVIDENCE_MISSING",
    "PROTECTED_ROUTE_UNVERIFIED",
    "FACT_NOT_SEMANTICALLY_VERIFIED",
    "HARD_CONSTRAINT_UNVERIFIED_BUDGET",
    "HARD_CONSTRAINT_UNVERIFIED_WALK_LIMIT",
    "HARD_CONSTRAINT_UNVERIFIED_TIME_WINDOW",
    "HARD_CONSTRAINT_UNVERIFIED_DIETARY",
    "CURRENCY_CONVERSION_MISSING",
    "PROTECTED_COST_UNKNOWN",
})


class DraftProgression:
    def __init__(self, workspace, lifecycle, trip_reader, budget, router=None, *,
                 evidence_research: bool = False, semantic_repair: bool = False,
                 early_provisional_exit: bool = False):
        self.ws, self.life, self.reader, self.budget = workspace, lifecycle, trip_reader, budget
        self.router, self.evidence_research, self.semantic_repair = router, evidence_research, semantic_repair
        self.early_provisional_exit = early_provisional_exit
        self.events, self._attempted, self._running = [], set(), threading.Lock()
        self._research, self._reported_dedup, self._requests, self._deferred = {}, set(), set(), set()
        self._last_schedule = self._last_candidate = self._last_skeleton = self.feedback = self.termination = None
        self._validated, self._semantic_requests, self._rejected_repair_tokens = set(), set(), set()
        self.readiness_checks = self.attempts = 0
        self.duration_gaps, self.placement_gaps = set(), set()
        self._readiness_repair_sent = False
        self._readiness_lock = threading.Lock()
        self._readiness_response_pending = False
        self._processing_response = threading.local()
        self.observer = None

    def draft_status(self, events):
        """Project current readiness through approved run-local references only."""
        w = self.ws
        installed = any(e["kind"] == "draft_installed" for e in events)
        refs = getattr(w, "semantic_place_refs", None)
        by_ref = refs.by_ref if refs else {}
        def public_refs(ids):
            return sorted(ref for ref, pid in by_ref.items() if pid in ids
                          and w.evidence_store.is_place_eligible(pid))
        if w.draft_itinerary is not None and (
                any(day.activities for day in w.draft_itinerary.days)
                or getattr(getattr(w, "brief", None), "protected_commitments", ())):
            status = {"installed": installed, "preserved_existing": not installed,
                    "scheduled_activities": sum(len(d.activities) for d in w.draft_itinerary.days),
                    "validation_valid": bool(w.last_validation and w.last_validation.is_valid),
                    "next_action": "finalize_or_summarize" if installed else "review_preserved_draft_or_finalize"}
            if any(e["kind"] == "preserved" for e in events):
                status["reason"] = "draft_rejected"
            if self.duration_gaps:
                status["unresolved_duration_refs"] = public_refs(self.duration_gaps)
                status["next_action"] = "review_unresolved_or_finalize"
            return status
        ready = next((e for e in reversed(events) if e["kind"] == "readiness"), {})
        fixed = {p for p in self.duration_gaps if fixed_duration(w.evidence_by_place_id[p])}
        editable = {p for p in self.duration_gaps if editable_visit(w.evidence_by_place_id[p])}
        reason, gaps, action = "draft_deferred", set(), "report_unresolved"
        if getattr(self, "mandatory_gaps", set()):
            reason, gaps = "missing_mandatory_anchor", self.mandatory_gaps
            if any(pid in by_ref.values() for pid in gaps):
                action = "place_activities"
        elif ready.get("missing_placement"):
            reason, gaps, action = "missing_placement", self.placement_gaps, "place_activities"
        elif ready.get("missing_duration"):
            gaps = self.duration_gaps
            if fixed and not editable:
                reason = "missing_fixed_duration"
            elif editable:
                reason, action = "missing_visit_durations", "provide_duration_estimates"
                gaps = editable
            else:
                reason = "external_evidence_gap"
        elif not ready or not ready.get("supported"):
            reason = "no_schedulable_activity"
        elif any(e["kind"] == "preserved" for e in events):
            reason = "draft_rejected"
        elif any(e.get("reason") == "hard_constraint_conflict" for e in events):
            reason = "hard_constraint_conflict"
        elif any(e.get("reason") == "no_supported_schedule" for e in events):
            reason = "no_supported_schedule"
        if action != "report_unresolved" and not self._request_readiness_repair(reason):
            action = "report_unresolved"
        return {"installed": False, "reason": reason,
                "affected_refs": public_refs(gaps),
                "next_action": action,
                **({"guidance": "Provide editable minutes and uncertainty for these self-paced visits. "
                    "Use interests, pace, purpose and available time."}
                   if action == "provide_duration_estimates" else {})}

    def _request_readiness_repair(self, reason):
        # One controller-owned opportunity shared by skeleton feedback and
        # premature outcome submission; repeated unchanged submissions never
        # consume another repair turn.
        with self._readiness_lock:
            if self._readiness_repair_sent or not self.open():
                return False
            self._readiness_repair_sent = True
            self._readiness_response_pending = True
            self.event("readiness_repair_requested", reason=reason)
            return True

    def premature_outcome_status(self):
        """Return current, bounded readiness feedback for a proposed completion.

        Called only for completed/incomplete submissions on the semantic
        shortlist path. No additional research or fabricated activities.
        """
        w = self.ws
        if w.discovery_shortlist_ids is None:
            return None
        draft = w.draft_itinerary
        # Use the same independent identity binding as completion. Missing
        # required entities must not be disguised by a partial draft.
        from .completion import requirement_place_ids
        scheduled = {a.place_id for d in draft.days for a in d.activities} if draft else set()
        unscheduled_required = set()
        for req in w.completion_requirements or ():
            if req.kind != "activity":
                continue
            ids = requirement_place_ids(w, req.subject,
                                        verified_identity_required=req.verified_identity_required)
            if not ids or (req.verified_identity_required and len(ids) != 1):
                return {"installed": bool(draft), "reason": "required_place_unresolved",
                        "next_action": "report_unresolved"}
            if not (ids & scheduled):
                unscheduled_required.update(ids)
        if draft is not None and (scheduled or getattr(w.brief, "protected_commitments", ())):
            report = w.last_validation
            if unscheduled_required:
                ref_map = getattr(w, "semantic_place_refs", None)
                affected = sorted(ref for ref, pid in (ref_map.by_ref.items() if ref_map else ())
                                  if pid in unscheduled_required and w.evidence_store.is_place_eligible(pid))
                can_repair = (affected and not (report and report.has_known_safety_conflict)
                              and self.open() and self.authorized()
                              and self._request_readiness_repair("missing_mandatory_anchor"))
                return {"installed": True, "reason": "missing_mandatory_anchor",
                        "affected_refs": affected, "next_action": "place_activities" if can_repair else "report_unresolved"}
            # External route evidence may remain missing even with an installed
            # draft. Existing evidence-research and admission gates own this;
            # don't request an identical route retry or prevent honest exit.
            if report is not None and any(f.code in {"ROUTE_EVIDENCE_MISSING", "PROTECTED_ROUTE_UNVERIFIED"}
                                          for f in report.errors):
                return {"installed": True, "reason": "missing_route_evidence",
                        "next_action": "report_unresolved"}
            return None
        if not self.open() or not self.authorized():
            return {"installed": False, "reason": "recovery_unavailable", "next_action": "report_unresolved"}
        status = self.draft_status(self.events)
        if status["next_action"] != "report_unresolved":
            return status
        if status["reason"] not in {"no_schedulable_activity", "draft_deferred"}:
            return status
        refs = getattr(w, "semantic_place_refs", None)
        available_refs = sorted(
            ref for ref, pid in (refs.by_ref.items() if refs else ())
            if w.candidate_decisions.get(pid) != "discarded"
            and w.evidence_store.is_place_eligible(pid)
            and (place := w.evidence_by_place_id.get(pid)) is not None
            and place.provenance.verified
            and (editable_visit(place) or (type(place.duration_min) is int and place.duration_min > 0))
        )
        if available_refs:
            missing_skeleton = w.planning_skeleton is None
            reason = "missing_skeleton" if missing_skeleton else "insufficient_selected_activities"
            can_repair = self._request_readiness_repair(reason)
            return {"installed": False, "reason": reason, "affected_refs": available_refs,
                    "next_action": "submit_skeleton" if can_repair else "report_unresolved"}
        return status

    def event(self, kind, **fields):
        # Only codes, counters and run-local fingerprints leave the controller.
        self.events.append({"kind": kind, "turn": self.life.model_usage.main_model_attempts,
                            "elapsed_ms": self.life.clock.elapsed_ms(), **fields})
        phase_tool = {"draft_attempt": "optimize_itinerary",
                      "independent_validation": "validate_draft_itinerary",
                      "readiness_repair_requested": "repair_itinerary"}.get(kind)
        if phase_tool and self.observer:
            self.observer.record("planner_progress", {"tool_name": phase_tool})

    def problem(self):
        w = self.ws
        return OptimizationProblem(w.brief, deepcopy(w.evidence_by_place_id), deepcopy(w.route_evidence_by_id),
                                   deepcopy(w.planning_skeleton), dict(w.candidate_decisions), deepcopy(w.evidence_store),
                                   category_estimates_enabled=getattr(w, "discovery_shortlist_ids", None) is not None)

    def can_request_model(self):
        return self.life.model_usage.main_model_attempts < self.budget.max_model_calls

    def open(self):
        return (self.life.can_commit_state() and not self.ws.snapshot_stale and not self.ws.repair_active
                and self.ws.proposed_outcome is None
                and (self.can_request_model() or getattr(self._processing_response, "accepted", False))
                and (len(self.ws.tool_call_names) < self.budget.max_tool_calls
                     or (getattr(self._processing_response, "accepted", False)
                         and len(self.ws.tool_call_names) == self.budget.max_tool_calls)))

    def process_accepted_skeleton(self):
        """Finish the accepted tool response without reserving another model call."""
        attempts = self.life.model_usage.main_model_attempts
        if attempts == 0:
            self.check()
            return
        if attempts > self.budget.max_model_calls:
            return
        previous = getattr(self._processing_response, "accepted", False)
        self._processing_response.accepted = True
        try:
            self.check()
        finally:
            self._processing_response.accepted = previous

    def _read_current_brief(self):
        if self.ws.brief is None:
            return None
        try:
            return self.life.run_sync_db_blocking(lambda: self.reader.read_trip_brief(
                trip_id=self.ws.trip_id, actor_membership_id=self.ws.actor_membership_id))
        except Exception:
            return None

    def authorized(self, expected_brief=None):
        if not self.open() or self.ws.brief is None:
            return False
        current = self._read_current_brief()
        return current is not None and _brief_state(current) == _brief_state(expected_brief or self.ws.brief)

    def defer(self, token, reason):
        key = (token, reason)
        if key not in self._deferred:
            self._deferred.add(key)
            self.event("deferred", reason=reason)

    def scheduling_inputs(self, problem):
        """Evaluate placement and duration readiness under the workspace commit lock."""
        w, dates = self.ws, problem.brief.planned_dates
        days = [d for d in (problem.skeleton.days if problem.skeleton else ()) if d.day_date in dates]
        reqs = getattr(w, "completion_requirements", None)
        if reqs is not None:
            req_subjects = {r.subject.strip().casefold() for r in reqs if getattr(r, "kind", None) == "activity"}
            # Explicit user activity requirements always retain precedence even if
            # candidate_decisions was marked "shortlisted"; optional candidates not
            # in req_subjects never become mandatory.
            required = {
                m.matched_place_id
                for key, m in w.entity_matches.items()
                if m.navigable and m.matched_place_id
                and key.strip().casefold() in req_subjects
            }
        else:
            required = {
                m.matched_place_id
                for m in w.entity_matches.values()
                if m.navigable and m.matched_place_id
                and problem.decisions.get(m.matched_place_id) != "shortlisted"
            }
        intended = {i.place_id for d in days for i in d.activity_intents}
        selected = {pid for pid, dec in problem.decisions.items() if dec == "selected"}
        eligible = {pid for pid in (required | intended | selected) & set(problem.places)
                    if problem.decisions.get(pid) != "discarded"
                    and w.evidence_store.is_place_eligible(pid) and problem.places[pid].provenance.verified}
        placed = eligible if len(dates) <= 1 else eligible & {pid for d in days for pid in d.candidate_place_ids}
        intents = {i.place_id: i for d in days for i in d.activity_intents
                   if len(dates) == 1 or i.place_id in d.candidate_place_ids}
        durations = {pid: resolve_duration(problem.places[pid], intents.get(pid),
                                           allow_category=getattr(problem, "category_estimates_enabled", False))
                     for pid in placed}
        supported = {pid for pid, duration in durations.items() if duration is not None}
        self.event("readiness", eligible=len(eligible), placed=len(placed), supported=len(supported),
                   missing_placement=len(eligible - placed), missing_duration=len(placed - supported),
                   missing_fixed=sum(fixed_duration(problem.places[p]) for p in placed - supported),
                   duration_sources=dict(Counter(d.source for d in durations.values() if d)))
        self.duration_gaps = placed - supported
        self.placement_gaps = eligible - placed
        self.mandatory_gaps = required - placed
        return required, placed, supported

    def scheduling_token(self, problem, allowed):
        places = {p: problem.places[p] for p in allowed}
        routes = {k: r for k, r in problem.routes.items()
                  if r.origin_place_id in places and r.destination_place_id in places}
        facts = tuple(sorted((k, repr(f)) for k, f in problem.evidence_store.facts_by_id.items()
                             if f.subject_place_id in places and f.fact_type in {"opening_hours", "price", "dietary"}))
        return repr((_brief_state(problem.brief), tuple(sorted(places.items())), tuple(sorted(routes.items())),
                     problem.skeleton, tuple(sorted((p, problem.decisions.get(p)) for p in places)), facts))

    def request_key(self, name, args):
        if name == "search_web":
            return (name, " ".join(str(args.get("query", "")).casefold().split()))
        if name == "get_route":
            return (name, args.get("origin_place_id"), args.get("destination_place_id"),
                    args.get("mode", "walk"), args.get("departure_time_iso"))
        return (name, args.get("url")) if name == "read_web_page" else None

    def model_request(self, name, args):
        key = self.request_key(name, args) if self.evidence_research else None
        if key is None:
            return None
        if key in self._requests:
            self.event("research_deduplicated", request_kind=name)
            return {"status": "blocked", "reason_code": "RESEARCH_ALREADY_ATTEMPTED",
                    "next_action": "reuse_evidence_or_report_gap"}
        self._requests.add(key)
        return None

    def charge(self, name):
        if not self.open() or len(self.ws.tool_call_names) >= self.budget.max_tool_calls:
            return False
        self.ws.tool_call_names.append("program_" + name)
        return True

    @staticmethod
    def research_status(outcome):
        codes = {e.get("code") for e in outcome.errors}
        for code in ("timeout", "rate_limited", "auth_failed", "unavailable"):
            if code in codes:
                return code
        return outcome.status

    def research_gap(self, gap):
        w = self.ws
        p = w.evidence_by_place_id.get(gap.subject)
        if not p or not p.provenance.verified or not w.evidence_store.is_place_eligible(gap.subject) or not self.authorized():
            return "authorization_unavailable"
        if gap.kind in {"opening_hours", "price"} and any(
            f.verification_level == VerificationLevel.CONSTRAINT_ELIGIBLE for f in current_fact_support(
                evidence_store=w.evidence_store, place_id=p.place_id, fact_type=gap.kind,
                day_date=date.fromisoformat(gap.day), audience="adult" if gap.kind == "price" else None)):
            self.event("fact_reused", gap_kind=gap.kind)
            return "resolved"
        if gap.kind == "route":
            dest = w.evidence_by_place_id.get(gap.destination)
            if not dest or not dest.provenance.verified or not w.evidence_store.is_place_eligible(gap.destination):
                return "authorization_unavailable"
            key = self.request_key("get_route", dict(origin_place_id=p.place_id, destination_place_id=dest.place_id, mode="walk"))
            if key in self._requests:
                return "deduplicated"
            self._requests.add(key)
            if not self.charge("get_route"):
                return "budget"
            if None in (p.latitude, p.longitude, dest.latitude, dest.longitude):
                return "missing_coordinates"
            outcome = self.router.get_route(origin_place_id=p.place_id, destination_place_id=dest.place_id,
                origin_lat=p.latitude, origin_lon=p.longitude, destination_lat=dest.latitude,
                destination_lon=dest.longitude, mode=TransportMode.WALK)
            if not outcome.route:
                return self.research_status(outcome)
            if not self.authorized():
                return "authorization_unavailable"
            route = outcome.route
            def install():
                if not all(w.evidence_store.is_place_eligible(i) for i in (p.place_id, dest.place_id)):
                    return False
                w.route_evidence_by_id[route.route_evidence_id] = route
                w.last_validation = None
                return True
            active, ok = w.commit_if_active(self.life, install)
            return "resolved" if active and ok else "authorization_unavailable"
        if sum(q.name.casefold() == p.name.casefold() for q in w.evidence_by_place_id.values()) > 1:
            return "ambiguous_entity"
        locality = p.city or (w.brief.destination.split(",")[0].strip() if w.brief else "")

        def record_claim(page, claim):
            if not self.authorized():
                return "authorization_unavailable"
            if not self.charge("record_fact"):
                return "budget_exceeded"
            def record():
                if not w.evidence_store.is_place_eligible(p.place_id):
                    return None
                fact, _ = w.evidence_store.record_candidate_fact(subject_place_id=p.place_id,
                    fact_type=gap.kind, source_evidence_id=page.evidence_id,
                    verified_entity_names=tuple(n for n in (p.name, p.local_name) if n),
                    subject_entity_name=p.name, entity_identity_verified=True, **claim)
                w.last_validation = None
                return fact
            active, fact = w.commit_if_active(self.life, record)
            if not active or fact is None:
                return "authorization_unavailable"
            if fact.status == EvidenceStatus.CONFLICTING:
                return "conflicting_evidence"
            return ("resolved" if fact.status == EvidenceStatus.SUPPORTED and
                    fact.verification_level == VerificationLevel.CONSTRAINT_ELIGIBLE else "unsupported_evidence")

        for page in w.evidence_store.pages_by_id.values():
            claim = necessary_research.extract_claim(gap.kind, page, p.name, gap.day, w.brief.currency, locality)
            if claim:
                return record_claim(page, claim)
        query = None
        for req in w.completion_requirements or ():
            match = w.entity_matches.get(req.subject.strip().casefold())
            if (req.kind != "fact" or req.fact_type != gap.kind or not match
                    or match.status is not EntityResolutionStatus.RESOLVED or not match.navigable
                    or not match.coordinates_verified or match.matched_place_id != p.place_id):
                continue
            for cand in public_fact_templates(req.subject, req.fact_type, req.audience):
                if " ".join(cand.casefold().split()) in w.protected_registry.public_fact_guards:
                    query = cand
                    break
            if query:
                break
        query = query or public_fact_templates(p.name, gap.kind, "adult" if gap.kind == "price" else None)[0]
        key = self.request_key("search_web", {"query": query})
        if key in self._requests:
            return "deduplicated"
        self._requests.add(key)
        if not self.charge("search_web"):
            return "budget"
        outcome = self.router.search_web(query=query, max_results=3)
        if outcome.status != "ok" or not outcome.hits:
            return self.research_status(outcome)
        hit = outcome.hits[0]
        cached_page = next((pg for pg in w.evidence_store.pages_by_id.values() if pg.url == hit.url), None)
        key = self.request_key("read_web_page", {"url": hit.url})
        if key in self._requests and cached_page is None:
            return "deduplicated"
        if cached_page is None:
            self._requests.add(key)
            if not self.charge("read_web_page"):
                return "budget"
            page = self.router.read_web_page(url=hit.url)
            if page.status != "ok" or not page.page:
                return self.research_status(page)
            cached_page = page.page
        claim = necessary_research.extract_claim(gap.kind, cached_page, p.name, gap.day, w.brief.currency, locality)
        return record_claim(cached_page, claim) if claim else "unsupported_evidence"

    def _build_candidate(self, problem, required, supported, *, stop_check):
        decisions = {p: s for p, s in problem.decisions.items() if p in supported}
        decisions.update({p: "selected" for p in required & supported})
        search = replace(problem, places={p: problem.places[p] for p in supported}, decisions=decisions)
        class Stop:
            def is_set(self):
                return stop_check()
        result = optimize_itinerary(search, use_solver=False, cancel_event=Stop())
        if result.draft is None:
            conflict = any(b.startswith(("mandatory_known_cost_exceeds_hard_budget", "protected_overlap"))
                           for b in result.blockers)
            self.event("candidate_rejected", reason="hard_constraint_conflict" if conflict else "no_supported_schedule",
                       optimization_status=result.status.value)
            return None
        if result.omitted_optional_reasons:
            self.event(
                "optional_omitted_for_pace",
                count=len(result.omitted_optional_reasons),
                omitted=list(result.omitted_optional_reasons),
            )
        intents = {(d.day_date, i.place_id): i for d in (problem.skeleton.days if problem.skeleton else ())
                   for i in d.activity_intents}
        free_by_date = {
            d.day_date: getattr(d, "intentional_free_time", ())
            for d in (problem.skeleton.days if problem.skeleton else ())
        }
        compromises, days = [], []
        for day in result.draft.days:
            activities = []
            for act in day.activities:
                intent = intents.get((day.day_date, act.place_id))
                if (intent and intent.preferred_start_hour is not None and intent.preferred_end_hour is not None
                        and act.duration_min is not None and not (
                            act.start_hour >= intent.preferred_start_hour
                            and act.start_hour + act.duration_min / 60 <= intent.preferred_end_hour)):
                    compromises.append("A preferred time window could not be met.")
                activities.append(replace(act, rationale=intent.purpose if intent else act.rationale,
                    duration_source=act.duration_source or _default_duration_source(problem.places.get(act.place_id))))
            days.append(replace(
                day,
                activities=tuple(activities),
                intentional_free_time=free_by_date.get(day.day_date, ()),
            ))
        return replace(result.draft, days=tuple(days), optimization_source_fingerprint=problem.fingerprint,
            assumptions=result.draft.assumptions + ("Start times are proposals pending review.",),
            tradeoffs=tuple(dict.fromkeys((*result.draft.tradeoffs, *compromises))))

    def _validate(self, problem, draft, *, current_brief, rebind_fingerprint=False):
        target = (replace(draft, optimization_source_fingerprint=problem.fingerprint)
                  if (rebind_fingerprint and draft and draft.optimization_source_fingerprint is not None) else draft)
        report = validate_draft_itinerary(brief=problem.brief, draft=target, verified_places=problem.places,
            evidence_store=problem.evidence_store, route_evidence_by_id=problem.routes,
            planning_skeleton=problem.skeleton, candidate_decisions=problem.decisions,
            current_optimization_fingerprint=problem.fingerprint, current_brief=current_brief, require_current_brief=True)
        self.event("validation_executed", valid=report.is_valid)
        return report

    def _install_candidate(self, problem, original, candidate, report):
        w, life = self.ws, self.life
        def commit():
            if (w.draft_itinerary != original or self.problem().fingerprint != problem.fingerprint
                    or w.snapshot_stale or w.repair_active or w.proposed_outcome is not None):
                return False
            w.draft_itinerary, w.last_validation = candidate, report
            w.group_analysis, w.optimization_fingerprint = None, problem.fingerprint
            w.planning_events.append("draft_program")
            if w.first_draft_turn is None:
                w.first_draft_turn = life.model_usage.main_model_attempts
            w.last_progress_turn = life.model_usage.main_model_attempts
            return True
        return w.commit_if_active(life, commit)

    def _rebind_unchanged(self, problem, original, validate):
        w = self.ws
        if (original is not None and original is self._last_candidate and w.draft_itinerary is original
                and original.optimization_source_fingerprint != problem.fingerprint):
            rebound = replace(original, optimization_source_fingerprint=problem.fingerprint)
            report = validate(rebound)
            def refresh():
                if w.draft_itinerary is original and self.problem().fingerprint == problem.fingerprint:
                    w.draft_itinerary, w.last_validation, self._last_candidate = rebound, report, rebound
            w.commit_if_active(self.life, refresh)

    def check(self):
        if not self.evidence_research:
            self._check_draft_only()
            return
        if not self._running.acquire(blocking=False):
            return
        try:
            self._check_with_research()
        finally:
            self._running.release()

    def _check_draft_only(self):
        w, life = self.ws, self.life
        if not life.can_commit_state() or w.snapshot_stale or w.repair_active or w.proposed_outcome is not None:
            return
        if not self.open():
            self.event("deferred", reason="budget")
            return
        with w._commit_lock:
            if w.brief is None or not w.brief.planned_dates:
                return
            problem, original = self.problem(), w.draft_itinerary
            token = problem.fingerprint
            if token in self._attempted or len(self._attempted) >= 8:
                return
            required, allowed, supported = self.scheduling_inputs(problem)
            if not allowed:
                return
        if not supported:
            self.event("deferred", reason="duration_missing")
            return
        current = self._read_current_brief()
        if current is None:
            self.event("deferred", reason="authorization_unavailable")
            return
        if _brief_state(current) != _brief_state(problem.brief):
            self.event("deferred", reason="stale_revision")
            return
        with w._commit_lock:
            if token in self._attempted or len(self._attempted) >= 8 or not life.can_commit_state() or self.problem().fingerprint != token:
                return
            self._attempted.add(token)
        self.event("draft_attempt", origin="program")
        with measure_execution("repair") if original is not None else nullcontext():
            candidate = self._build_candidate(problem, required, supported, stop_check=lambda: not life.can_commit_state())
        if candidate is None:
            self.event("deferred", reason="no_supported_schedule")
            return
        validate = lambda draft: self._validate(problem, draft, current_brief=current)
        report = validate(candidate)
        self.event("independent_validation", valid=report.is_valid)
        install, reason = candidate_quality.assess(w, problem, original, candidate, validate)
        if not install:
            self.event("preserved", reason=reason)
            self._rebind_unchanged(problem, original, validate)
            return
        latest = self._read_current_brief()
        if latest is None or _brief_state(latest) != _brief_state(current):
            self.event("deferred", reason="stale_revision")
            return
        active, installed = self._install_candidate(problem, original, candidate, report)
        if active and installed:
            self._last_candidate, self._last_skeleton = candidate, problem.skeleton
            self.event("draft_installed", origin="program", valid=report.is_valid, reason=reason,
                       replaced=original is not None, finding_codes=sorted({f.code for f in report.findings}))

    def _eligible_for_early_provisional_exit(self) -> bool:
        """Allow early provisional exit only when no actionable semantic work remains.

        Separates early-exit eligibility from candidate_quality._MISSING so empty
        itineraries, unexplained empty days with eligible candidates, and genuine
        UNFILLED_PLANNING_NEEDS are not exited prematurely while budget allows repair.
        """
        w = self.ws
        if (not self.early_provisional_exit
                or self.feedback is not None
                or w.discovery_shortlist_ids is None
                or w.draft_itinerary is None
                or w.last_validation is None
                or w.last_validation.is_valid
                or w.proposed_outcome is not None
                or w.snapshot_stale
                or w.last_validation.has_known_safety_conflict):
            return False
        draft = w.draft_itinerary
        protected_dates = (
            {c.day_date for c in w.brief.protected_commitments}
            if w.brief is not None
            else set()
        )
        if not draft.days or not any(
            d.activities or d.day_date in protected_dates for d in draft.days
        ):
            return False
        error_codes = {f.code for f in w.last_validation.errors}
        # Only non-actionable external evidence gaps (plus explicitly handled empty days)
        # may bypass additional semantic turns; UNFILLED_PLANNING_NEEDS, EMPTY_ITINERARY,
        # MISSING_DRAFT, and all safety/hard-constraint/conflict errors block early exit.
        disallowed = error_codes - (_EARLY_EXIT_EXTERNAL_EVIDENCE_CODES | {"EMPTY_DAY", "INCOMPLETE_DAY_COVERAGE"})
        if disallowed:
            return False
        if error_codes & {"EMPTY_DAY", "INCOMPLETE_DAY_COVERAGE"}:
            populated_dates = {
                d.day_date for d in draft.days if d.activities or d.day_date in protected_dates
            }
            planned_dates = tuple(w.brief.planned_dates) if w.brief is not None else tuple(d.day_date for d in draft.days)
            uncovered_dates = [dd for dd in planned_dates if dd not in populated_dates]
            # Only an explicit kind="free_day" justifies an intentionally unscheduled day;
            # short intra-day intervals (rest, meal_open, flexible_exploration, buffer) do not.
            free_dates = {
                d.day_date for d in draft.days
                if any(s.kind == "free_day" for s in d.intentional_free_time)
            }
            if w.planning_skeleton is not None:
                free_dates |= {
                    d.day_date for d in w.planning_skeleton.days
                    if any(s.kind == "free_day" for s in d.intentional_free_time)
                }
            unexplained_empty = [dd for dd in uncovered_dates if dd not in free_dates]
            if unexplained_empty:
                scheduled_ids = {a.place_id for d in draft.days for a in d.activities}
                unused_eligible = [
                    pid for pid in w.discovery_shortlist_ids
                    if pid not in scheduled_ids
                    and w.candidate_decisions.get(pid) != "discarded"
                    and w.evidence_store.is_place_eligible(pid)
                    and pid in w.evidence_by_place_id
                    and w.evidence_by_place_id[pid].provenance.verified
                    and (
                        (type(w.evidence_by_place_id[pid].duration_min) is int and w.evidence_by_place_id[pid].duration_min > 0)
                        or getattr(w.evidence_by_place_id[pid], "duration_type", "unknown") != "fixed"
                    )
                ]
                if unused_eligible:
                    return False
        from .completion import evaluate_requirements
        from .contracts import ConstraintEvaluationStatus
        req_checks = evaluate_requirements(w.completion_requirements or (), w)
        return all(c.status is ConstraintEvaluationStatus.SATISFIED for c in req_checks)

    def _check_with_research(self):
        w = self.ws
        if not self.open():
            self.termination = "lifecycle_or_budget"
            return
        for _ in range(8):
            if not self.open():
                self.termination = "lifecycle_or_budget"
                return
            self.readiness_checks += 1
            proposed_gaps = ()
            with w._commit_lock:
                if not w.brief or not w.brief.planned_dates:
                    self.defer("dates", "dates_missing")
                    self.termination = "dates_missing"
                    return
                problem, original = self.problem(), w.draft_itinerary
                required, allowed, supported = self.scheduling_inputs(problem)
                token = self.scheduling_token(problem, allowed)
            if not self.authorized(problem.brief):
                self.defer(token, "authorization_unavailable")
                self.termination = "authorization_unavailable"
                return
            if not supported:
                self.defer(token, "duration_missing" if allowed else "placement_or_entity_missing")
            else:
                validate = lambda draft: self._validate(problem, draft, current_brief=problem.brief, rebind_fingerprint=True)
                unchanged_feasible = False
                if original:
                    report = validate(original)
                    vkey = (problem.fingerprint, original)
                    if vkey not in self._validated:
                        self._validated.add(vkey)
                        self.event("revalidation", valid=report.is_valid)
                    unchanged_feasible = report.is_valid and original is self._last_candidate and problem.skeleton == self._last_skeleton
                if token not in self._attempted and self.attempts < 8 and not unchanged_feasible:
                    self._attempted.add(token)
                    self.attempts += 1
                    self.event("draft_attempt", origin="program")
                    with measure_execution("repair") if original is not None else nullcontext():
                        candidate = self._build_candidate(problem, required, supported, stop_check=lambda: not self.open())
                    if candidate is not None:
                        decision, reason = candidate_quality.assess(w, problem, original, candidate, validate)
                        if decision and self.authorized(problem.brief):
                            report = validate(candidate)
                            active, ok = self._install_candidate(problem, original, candidate, report)
                            if active and ok:
                                self._last_candidate, self._last_schedule, self._last_skeleton = candidate, token, problem.skeleton
                                self.event("draft_installed", origin="program", valid=report.is_valid, reason=reason,
                                           replaced=original is not None)
                        else:
                            self.event("preserved", reason=reason)
                            if self._semantic_requests and reason == "preserve_existing":
                                self._rejected_repair_tokens.add(
                                    self.scheduling_token(problem, set(w.evidence_by_place_id))
                                )
                            cand_exp = candidate_quality.experience(problem, candidate) if original else None
                            orig_exp = candidate_quality.experience(problem, original) if original else None
                            if (original and reason == "worse_task_coverage"
                                    and (cand_exp["priority_misses"] < orig_exp["priority_misses"]
                                         or cand_exp["window_misses"] < orig_exp["window_misses"])
                                    and all(f.code in candidate_quality._MISSING for f in validate(candidate).errors)):
                                proposed_gaps = necessary_research.route_gaps(w, candidate)
                elif self.attempts >= 8 and token not in self._attempted:
                    self.defer(token, "construction_budget")
                self._rebind_unchanged(problem, original, validate)
            gaps = tuple(dict.fromkeys((*necessary_research.identify(w), *proposed_gaps)))
            changed = False
            for gap in gaps:
                if gap in self._research:
                    if gap not in self._reported_dedup:
                        self._reported_dedup.add(gap)
                        self.event("research_deduplicated", request_kind=gap.kind)
                    continue
                self.event("necessary_gap", gap_kind=gap.kind, reason=gap.reason, priority=gap.priority)
                try:
                    status = self.research_gap(gap)
                except Exception:
                    status = "research_failed"
                self._research[gap] = status
                self.event("research_result", gap_kind=gap.kind, status=status)
                changed |= status == "resolved"
                if not self.open():
                    break
            if not changed:
                self.termination = "no_actionable_gap" if not gaps else "unresolved_evidence"
                if self.semantic_repair and w.draft_itinerary and w.planning_skeleton:
                    quality = candidate_quality.experience(self.problem(), w.draft_itinerary)
                    if quality["window_misses"] and self.attempts < 8:
                        key = self.scheduling_token(self.problem(), set(w.evidence_by_place_id))
                        if (key not in self._semantic_requests
                                and key not in self._rejected_repair_tokens
                                and len(self._semantic_requests) < 2):
                            self._semantic_requests.add(key)
                            self.feedback = {
                                "reason": "preferred_window_conflict", "scope": "activity_intents",
                                "goal": "respect_preferred_windows_when_feasible", "window_misses": quality["window_misses"],
                                "candidate": [{"place_id": a.place_id, "start_hour": a.start_hour, "duration_min": a.duration_min}
                                              for d in w.draft_itinerary.days for a in d.activities
                                              if w.evidence_store.is_place_eligible(a.place_id)],
                                "preferred_windows": [{"place_id": i.place_id, "start": i.preferred_start_hour, "end": i.preferred_end_hour}
                                                      for d in w.planning_skeleton.days for i in d.activity_intents
                                                      if w.evidence_store.is_place_eligible(i.place_id)],
                                "verified_fact_kinds": sorted({f.fact_type for f in w.evidence_store.facts_by_id.values()
                                    if f.status == EvidenceStatus.SUPPORTED and f.verification_level == VerificationLevel.CONSTRAINT_ELIGIBLE
                                    and w.evidence_store.is_place_eligible(f.subject_place_id)}),
                                "constraint_kinds": sorted({c.kind for c in w.brief.hard_constraints})}
                            self.event("semantic_repair_requested", count=len(self._semantic_requests))
                if self._eligible_for_early_provisional_exit():
                    from .tools import completion_state_binding
                    def _bind_provisional():
                        w.provisional_ready_binding = completion_state_binding(w)
                        return True
                    active, bound = w.commit_if_active(self.life, _bind_provisional)
                    if active and bound:
                        self.event("provisional_ready_early_exit")
                return
        self.termination = "round_limit"
