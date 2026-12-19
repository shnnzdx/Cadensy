"""Projection of internal validation and outcomes for shared consumers."""
from dataclasses import replace

from ...domain.trips.probing_defense import (
    CATEGORY_LABELS,
    feasible_alternative_for_category,
    public_category_for_code,
)
from .contracts import FactSourceKind, ValidationFinding


def project_validation(report):
    findings = []
    seen_private: set[tuple[object, str | None]] = set()
    for finding in report.findings:
        code = finding.code
        private = ("CONSTRAINT" in code or "BUDGET" in code or
                   code == "CURRENCY_CONVERSION_MISSING")
        if private:
            # Preserve error severity and category-level guidance without counts or thresholds.
            category = public_category_for_code(code)
            key = (finding.severity, category)
            if key not in seen_private:
                seen_private.add(key)
                if category and category in CATEGORY_LABELS:
                    msg = (
                        f"A required {CATEGORY_LABELS[category]} constraint needs review. "
                        f"{feasible_alternative_for_category(category)}"
                    )
                else:
                    msg = (
                        "A required constraint needs review. "
                        f"{feasible_alternative_for_category(None)}"
                    )
                findings.append(ValidationFinding("REQUIRED_CONSTRAINT_REVIEW", finding.severity, msg))
        else:
            # Messages can contain interpolated facts. Codes are the shared contract.
            findings.append(replace(finding, message=f"Validation finding: {code}.",
                                    day_index=None, place_id=None))
    from .candidate_quality import _MISSING
    has_known_conflict = any(f.code not in _MISSING for f in report.errors)
    return replace(
        report,
        findings=tuple(findings),
        constraint_evaluations=(),
        has_known_safety_conflict=has_known_conflict,
    )


def private_seen_set(findings):
    return {f.severity for f in findings if f.code == "REQUIRED_CONSTRAINT_REVIEW"}


def _project_place_name(activity, workspace, full_redact):
    evidence = workspace.evidence_by_place_id.get(activity.place_id)
    if (
        evidence is not None
        and evidence.provenance.verified
        and workspace.evidence_store.is_place_eligible(activity.place_id)
        and activity.place_name == evidence.name
    ):
        return workspace.protected_registry.redact_public_entity_name(evidence.name)
    return full_redact(activity.place_name)


def project_outcome(result, workspace):
    registry = workspace.protected_registry
    redact = registry.redact
    brief = workspace.brief
    private = bool(brief and (brief.member_preferences or any(c.visibility != "everyone"
                   for c in (*brief.hard_constraints, *brief.flexible_constraints))))
    stale = any(f.code in {"STALE_AUTHORIZED_TRIP_FACTS", "STALE_OPTIMIZATION_RESULT"}
                for f in result.validation.errors)
    draft = result.draft_itinerary
    semantic_plan = None
    if (workspace.semantic_planning_enabled and not stale and not workspace.snapshot_stale
            and workspace.planning_skeleton is not None):
        days = []
        for day in workspace.planning_skeleton.days:
            if not brief or day.day_date not in brief.planned_dates:
                continue
            choices = []
            for intent in day.activity_intents:
                if not workspace.evidence_store.is_place_eligible(intent.place_id):
                    continue
                place = workspace.evidence_by_place_id.get(intent.place_id)
                if place is None or not place.provenance.verified:
                    continue
                est = None if getattr(place, "duration_type", "unknown") == "fixed" else intent.estimated_duration_min
                choices.append({
                    "place_id": intent.place_id, "purpose": None if private else redact(intent.purpose),
                    "priority": intent.priority, "preferred_start_hour": intent.preferred_start_hour,
                    "preferred_end_hour": intent.preferred_end_hour,
                    "duration_min": place.duration_min if place.duration_min is not None else est,
                    "duration_source": (("user_provided" if place.provenance.source is FactSourceKind.CADENSY_TRIP_STORE else "place_fact")
                                        if place.duration_min is not None else
                                        "model_estimate" if est is not None else "unknown"),
                    "uncertainty": intent.uncertainty if place.duration_min is None else None,
                })
            gaps = []
            if day.unfilled_slots:
                gaps.append("unfilled_slots")
            if any(c["duration_source"] == "unknown" for c in choices):
                gaps.append("duration_missing")
            free_time = [
                {
                    "kind": s.kind,
                    "window_label": "" if private else redact(s.window_label),
                    "duration_min": s.duration_min,
                    "note": "" if private else redact(s.note),
                }
                for s in getattr(day, "intentional_free_time", ())
            ]
            days.append({
                "date": day.day_date.isoformat(),
                "activities": choices,
                "gaps": gaps,
                **({"intentional_free_time": free_time} if free_time else {}),
            })
        semantic_plan = {"days": days, "review_only": True}
    if stale:
        from .contracts import PlannerOutcomeStatus
        result = replace(result, status=PlannerOutcomeStatus.INCOMPLETE,
                         summary="Planning inputs changed or authorization could not be verified.",
                         blockers=("Refresh planning inputs and validate again.",))
        draft = None
    elif draft is not None:
        draft = replace(draft, days=tuple(
            replace(
                day,
                theme="" if private else redact(day.theme),
                activities=tuple(
                    replace(a, place_name=_project_place_name(a, workspace, redact), rationale="" if private else redact(a.rationale))
                    for a in day.activities
                ),
                intentional_free_time=tuple(
                    replace(
                        s,
                        window_label="" if private else redact(s.window_label),
                        note="" if private else redact(s.note),
                    )
                    for s in getattr(day, "intentional_free_time", ())
                ),
            ) for day in draft.days),
            assumptions=() if private else tuple(map(redact, draft.assumptions)),
            tradeoffs=() if private else tuple(map(redact, draft.tradeoffs)))
    # Free-form model text can paraphrase private requirements. Use bounded messages
    # whenever private member data is present.
    return replace(result, draft_itinerary=draft, semantic_plan=semantic_plan,
                   validation=project_validation(result.validation),
                   summary=("Candidate itinerary ready for review." if result.status.value == "completed"
                            else ("Provisional draft itinerary ready for review and editing." if draft is not None
                                  else "Planning requires further review.")) if private and not stale else redact(result.summary),
                   task_plan=tuple(replace(t, content="Planning task" if private else redact(t.content))
                                   for t in result.task_plan),
                   blockers=tuple("A planning requirement needs review." for _ in result.blockers)
                   if private and not stale else tuple(map(redact, result.blockers)),
                   clarifying_questions=() if private else tuple(map(redact, result.clarifying_questions)),
                   assumptions=() if private else tuple(map(redact, result.assumptions)),
                   tradeoffs=() if private else tuple(map(redact, result.tradeoffs)))
