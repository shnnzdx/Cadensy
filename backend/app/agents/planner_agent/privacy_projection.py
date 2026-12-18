"""Projection of internal validation and outcomes for shared consumers."""
from dataclasses import replace

from ...domain.trips.probing_defense import (
    CATEGORY_LABELS,
    feasible_alternative_for_category,
    public_category_for_code,
)
from .contracts import ValidationFinding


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
    return replace(report, findings=tuple(findings), constraint_evaluations=())


def private_seen_set(findings):
    return {f.severity for f in findings if f.code == "REQUIRED_CONSTRAINT_REVIEW"}


def project_outcome(result, workspace):
    registry = workspace.protected_registry
    redact = registry.redact
    brief = workspace.brief
    private = bool(brief and (brief.member_preferences or any(c.visibility != "everyone"
                   for c in (*brief.hard_constraints, *brief.flexible_constraints))))
    stale = any(f.code in {"STALE_AUTHORIZED_TRIP_FACTS", "STALE_OPTIMIZATION_RESULT"}
                for f in result.validation.errors)
    draft = result.draft_itinerary
    if stale:
        from .contracts import PlannerOutcomeStatus
        result = replace(result, status=PlannerOutcomeStatus.INCOMPLETE,
                         summary="Planning inputs changed or authorization could not be verified.",
                         blockers=("Refresh planning inputs and validate again.",))
        draft = None
    elif draft is not None:
        draft = replace(draft, days=tuple(
            replace(day, theme="" if private else redact(day.theme), activities=tuple(
                replace(a, place_name=redact(a.place_name), rationale="" if private else redact(a.rationale))
                for a in day.activities)) for day in draft.days),
            assumptions=() if private else tuple(map(redact, draft.assumptions)),
            tradeoffs=() if private else tuple(map(redact, draft.tradeoffs)))
    # Free-form model text can paraphrase private requirements. Use bounded messages
    # whenever private member data is present.
    return replace(result, draft_itinerary=draft, validation=project_validation(result.validation),
                   summary=("Candidate itinerary ready for review." if result.status.value == "completed"
                            else "Planning requires further review.") if private and not stale else redact(result.summary),
                   task_plan=tuple(replace(t, content="Planning task" if private else redact(t.content))
                                   for t in result.task_plan),
                   blockers=tuple("A planning requirement needs review." for _ in result.blockers)
                   if private and not stale else tuple(map(redact, result.blockers)),
                   clarifying_questions=() if private else tuple(map(redact, result.clarifying_questions)),
                   assumptions=() if private else tuple(map(redact, result.assumptions)),
                   tradeoffs=() if private else tuple(map(redact, result.tradeoffs)))
