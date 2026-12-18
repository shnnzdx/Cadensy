"""Opt-in bounded evidence, construction and validation loop."""
from dataclasses import replace
from datetime import date
import threading

from . import candidate_quality, necessary_research
from .contracts import TransportMode, VerificationLevel, EvidenceStatus, EntityResolutionStatus
from .draft_progression import DraftProgression
from .group_alternatives import _brief_state
from .goal_visibility import public_fact_templates
from .effective_facts import current_fact_support
from .optimization import optimize_itinerary
from .validator import validate_draft_itinerary


class EvidencePlanning(DraftProgression):
    def __init__(self, workspace, lifecycle, trip_reader, budget, router, semantic_repair=False):
        super().__init__(workspace, lifecycle, trip_reader, budget)
        self.router = router
        self.semantic_repair = semantic_repair
        self._running = threading.Lock()
        self._research = {}
        self._reported_dedup = set()
        self._requests = set()
        self._deferred = set()
        self._last_schedule = None
        self._last_candidate = None
        self._last_skeleton = None
        self._validated = set()
        self._semantic_requests = set()
        self.feedback = None
        self.termination = None
        self.readiness_checks = 0
        self.attempts = 0

    def open(self):
        return (self.life.can_commit_state() and not self.ws.snapshot_stale and not self.ws.repair_active
                and self.ws.proposed_outcome is None
                and self.life.model_usage.main_model_attempts < self.budget.max_model_calls
                and len(self.ws.tool_call_names) < self.budget.max_tool_calls)

    def authorized(self):
        if not self.open() or self.ws.brief is None:
            return False
        try:
            current = self.life.run_sync_db_blocking(lambda: self.reader.read_trip_brief(
                trip_id=self.ws.trip_id, actor_membership_id=self.ws.actor_membership_id))
            return current is not None and _brief_state(current) == _brief_state(self.ws.brief)
        except Exception:
            return False

    def defer(self, token, reason):
        key = (token, reason)
        if key not in self._deferred:
            self._deferred.add(key)
            self.event("deferred", reason=reason)

    def scheduling_token(self, problem, allowed):
        places = {p: problem.places[p] for p in allowed}
        routes = {k: r for k, r in problem.routes.items()
                  if r.origin_place_id in places and r.destination_place_id in places}
        facts = tuple(sorted((k, repr(f)) for k, f in problem.evidence_store.facts_by_id.items()
                             if f.subject_place_id in places
                             and f.fact_type in {"opening_hours", "price", "dietary"}))
        # Ignore unrelated research, timestamps on the brief, and draft identity.
        return repr((_brief_state(problem.brief), tuple(sorted(places.items())), tuple(sorted(routes.items())),
                     problem.skeleton, tuple(sorted((p, problem.decisions.get(p)) for p in places)), facts))

    def request_key(self, name, args):
        if name == "search_web":
            return (name, " ".join(str(args.get("query", "")).casefold().split()))
        if name == "get_route":
            return (name, args.get("origin_place_id"), args.get("destination_place_id"),
                    args.get("mode", "walk"), args.get("departure_time_iso"))
        if name == "read_web_page":
            return (name, args.get("url"))
        return None

    def model_request(self, name, args):
        key = self.request_key(name, args)
        if key is None:
            return None
        if key in self._requests:
            self.event("research_deduplicated", request_kind=name)
            return {"status": "blocked", "reason_code": "RESEARCH_ALREADY_ATTEMPTED",
                    "next_action": "reuse_evidence_or_report_gap"}
        self._requests.add(key)
        return None

    def charge(self, name):
        if not self.open():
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
        if not p or not p.provenance.verified or not w.evidence_store.is_place_eligible(gap.subject):
            return "authorization_unavailable"
        if not self.authorized():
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
            args = dict(origin_place_id=p.place_id, destination_place_id=dest.place_id, mode="walk")
            key = self.request_key("get_route", args)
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
        # Use the caller's exact public name only through an existing navigable
        # identity binding and a registered complete template.
        query = None
        for req in w.completion_requirements or ():
            match = w.entity_matches.get(req.subject.strip().casefold())
            if (req.kind != "fact" or req.fact_type != gap.kind or not match
                    or match.status is not EntityResolutionStatus.RESOLVED or not match.navigable
                    or not match.coordinates_verified
                    or match.matched_place_id != p.place_id):
                continue
            for candidate in public_fact_templates(req.subject, req.fact_type, req.audience):
                key = " ".join(candidate.casefold().split())
                if key in w.protected_registry.public_fact_guards:
                    query = candidate
                    break
            if query:
                break
        if query is None:
            query = public_fact_templates(p.name, gap.kind, "adult" if gap.kind == "price" else None)[0]
        key = self.request_key("search_web", {"query": query})
        if key in self._requests:
            return "deduplicated"
        self._requests.add(key)
        if not self.charge("search_web"):
            return "budget"
        outcome = self.router.search_web(query=query, max_results=3)
        if outcome.status != "ok" or not outcome.hits:
            return self.research_status(outcome)
        for hit in outcome.hits[:1]:
            cached_page = next((page for page in w.evidence_store.pages_by_id.values()
                                if page.url == hit.url), None)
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
            if not claim:
                return "unsupported_evidence"
            return record_claim(cached_page, claim)
        return "empty"

    def check(self):
        if not self._running.acquire(blocking=False):
            return
        try:
            self._check()
        finally:
            self._running.release()

    def _check(self):
        w = self.ws
        if not self.open():
            self.termination = "lifecycle_or_budget"
            return
        # Research can add facts and routes. Reassess at most once per new gap.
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
                problem = self.problem()
                original = w.draft_itinerary
                required = {m.matched_place_id for m in w.entity_matches.values() if m.navigable}
                intended = {i.place_id for d in (problem.skeleton.days if problem.skeleton else ())
                            for i in d.activity_intents}
                allowed = (required | intended | {p for p, s in problem.decisions.items() if s == "selected"}) & set(problem.places)
                allowed = {p for p in allowed if problem.decisions.get(p) != "discarded"
                           and w.evidence_store.is_place_eligible(p) and problem.places[p].provenance.verified}
                if len(problem.brief.planned_dates) > 1:
                    assigned = {p for d in (problem.skeleton.days if problem.skeleton else ())
                                if d.day_date in problem.brief.planned_dates for p in d.candidate_place_ids}
                    allowed &= assigned
                supported = {p for p in allowed if (type(problem.places[p].duration_min) is int
                    and problem.places[p].duration_min > 0) or any(i.place_id == p and
                    type(i.estimated_duration_min) is int and 15 <= i.estimated_duration_min <= 480
                    and i.duration_source == "model_estimate" and i.uncertainty in {"low", "medium", "high"}
                    for d in (problem.skeleton.days if problem.skeleton else ()) for i in d.activity_intents)}
                token = self.scheduling_token(problem, allowed)
            self.event("readiness", supported=len(supported), missing_duration=len(allowed - supported))
            if not self.authorized():
                self.defer(token, "authorization_unavailable")
                self.termination = "authorization_unavailable"
                return
            if not supported:
                self.defer(token, "duration_or_placement_missing")
            else:
                def validate(draft):
                    rebound = replace(draft, optimization_source_fingerprint=problem.fingerprint) if (
                        draft and draft.optimization_source_fingerprint is not None) else draft
                    report = validate_draft_itinerary(brief=problem.brief, draft=rebound,
                        verified_places=problem.places, evidence_store=problem.evidence_store,
                        route_evidence_by_id=problem.routes, planning_skeleton=problem.skeleton,
                        candidate_decisions=problem.decisions, current_optimization_fingerprint=problem.fingerprint,
                        current_brief=problem.brief, require_current_brief=True)
                    self.event("validation_executed", valid=report.is_valid)
                    return report
                # Refresh validation against current facts before deciding whether to reschedule.
                unchanged_feasible = False
                if original:
                    report = validate(original)
                    validation_key = (problem.fingerprint, original)
                    if validation_key not in self._validated:
                        self._validated.add(validation_key)
                        self.event("revalidation", valid=report.is_valid)
                    unchanged_feasible = (report.is_valid and original is self._last_candidate
                                          and problem.skeleton == self._last_skeleton)
                if token not in self._attempted and self.attempts < 8 and not unchanged_feasible:
                    self._attempted.add(token)
                    self.attempts += 1
                    self.event("draft_attempt", origin="program")
                    decisions = {p: s for p, s in problem.decisions.items() if p in supported}
                    decisions.update({p: "selected" for p in required & supported})
                    search = replace(problem, places={p: problem.places[p] for p in supported}, decisions=decisions)
                    class Stop:
                        def is_set(self):
                            return not self_outer.open()
                    self_outer = self
                    result = optimize_itinerary(search, use_solver=False, cancel_event=Stop())
                    if result.draft:
                        candidate = replace(result.draft, optimization_source_fingerprint=problem.fingerprint,
                            assumptions=result.draft.assumptions + ("Start times are proposals pending review.",))
                        decision, reason = candidate_quality.assess(w, problem, original, candidate, validate)
                        if decision and self.authorized():
                            report = validate(candidate)
                            def install():
                                if w.draft_itinerary != original or self.problem().fingerprint != problem.fingerprint:
                                    return False
                                w.draft_itinerary = candidate
                                w.last_validation = report
                                w.optimization_fingerprint = problem.fingerprint
                                w.group_analysis = None
                                w.planning_events.append("draft_program")
                                if w.first_draft_turn is None:
                                    w.first_draft_turn = self.life.model_usage.main_model_attempts
                                w.last_progress_turn = self.life.model_usage.main_model_attempts
                                return True
                            active, ok = w.commit_if_active(self.life, install)
                            if active and ok:
                                self._last_candidate = candidate
                                self._last_schedule = token
                                self._last_skeleton = problem.skeleton
                                self.event("draft_installed", origin="program", valid=report.is_valid, reason=reason,
                                           replaced=original is not None)
                        else:
                            self.event("preserved", reason=reason)
                            # A better proposed ordering may need its own directional
                            # route. Keep the installed draft while checking that route.
                            if (original and reason == "worse_task_coverage"
                                    and candidate_quality.experience(problem, candidate)["window_misses"]
                                    < candidate_quality.experience(problem, original)["window_misses"]
                                    and all(f.code in candidate_quality._MISSING for f in validate(candidate).errors)):
                                proposed_gaps = necessary_research.route_gaps(w, candidate)
                elif self.attempts >= 8 and token not in self._attempted:
                    self.defer(token, "construction_budget")
                # Rebind only our unchanged candidate after current evidence is checked.
                if (original is not None and original is self._last_candidate and w.draft_itinerary is original
                        and original.optimization_source_fingerprint != problem.fingerprint):
                    rebound = replace(original, optimization_source_fingerprint=problem.fingerprint)
                    report = validate(rebound)
                    def refresh():
                        if w.draft_itinerary is original and self.problem().fingerprint == problem.fingerprint:
                            w.draft_itinerary, w.last_validation = rebound, report
                            self._last_candidate = rebound
                    w.commit_if_active(self.life, refresh)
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
                        if key not in self._semantic_requests and len(self._semantic_requests) < 2:
                            self._semantic_requests.add(key)
                            self.feedback = {"reason": "preferred_window_conflict", "scope": "activity_intents",
                                "goal": "respect_preferred_windows_when_feasible",
                                "window_misses": quality["window_misses"],
                                "candidate": [{"place_id": a.place_id, "start_hour": a.start_hour,
                                               "duration_min": a.duration_min}
                                              for d in w.draft_itinerary.days for a in d.activities
                                              if w.evidence_store.is_place_eligible(a.place_id)],
                                "preferred_windows": [{"place_id": i.place_id, "start": i.preferred_start_hour,
                                    "end": i.preferred_end_hour} for d in w.planning_skeleton.days
                                    for i in d.activity_intents if w.evidence_store.is_place_eligible(i.place_id)],
                                "verified_fact_kinds": sorted({f.fact_type for f in w.evidence_store.facts_by_id.values()
                                    if f.status == EvidenceStatus.SUPPORTED
                                    and f.verification_level == VerificationLevel.CONSTRAINT_ELIGIBLE
                                    and w.evidence_store.is_place_eligible(f.subject_place_id)}),
                                "constraint_kinds": sorted({c.kind for c in w.brief.hard_constraints})}
                            self.event("semantic_repair_requested", count=len(self._semantic_requests))
                return
        self.termination = "round_limit"
