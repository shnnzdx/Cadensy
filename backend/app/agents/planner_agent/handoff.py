"""Server-only handoff. No persistence or model capabilities are exposed here."""
from copy import deepcopy
from hashlib import sha256
from dataclasses import dataclass, replace
from types import SimpleNamespace

from .completion import (brief_fingerprint, candidate_fingerprint, evaluate_requirements, place_fingerprint,
                         evidence_fingerprint, requirements_fingerprint)
from .contracts import ConstraintEvaluationStatus, PlannerOutcomeStatus
from .validator import validate_draft_itinerary


@dataclass(frozen=True)
class InternalCandidate:
    result: object
    brief: object
    requirements: tuple
    places: dict
    evidence: object
    routes: dict
    matches: dict
    queries: set
    skeleton: object
    decisions: dict
    handoff_fingerprint: str = ""


def _binding(candidate):
    payload = (candidate.result.validated_candidate_fingerprint, brief_fingerprint(candidate.brief),
               candidate.requirements, candidate.places, candidate.evidence, candidate.routes,
               candidate.matches, sorted(candidate.queries), candidate.skeleton, candidate.decisions,
               candidate.result.metrics.termination_reason, candidate.result.metrics.cancellation_state)
    return sha256(repr(payload).encode("utf8")).hexdigest()


def capture_candidate(result, workspace, requirements, validation):
    # The public projection may omit private validation details. Keep the full
    # deterministic report and evidence exclusively in this server-local object.
    internal_result = replace(result, draft_itinerary=workspace.draft_itinerary, validation=validation,
        requirements_fingerprint=requirements_fingerprint(requirements),
        effective_evidence_fingerprint=evidence_fingerprint(workspace.evidence_store,
            workspace.route_evidence_by_id, workspace.entity_matches, workspace.successful_web_queries))
    internal_result = replace(internal_result, validated_candidate_fingerprint=candidate_fingerprint(internal_result))
    candidate = deepcopy(InternalCandidate(internal_result, workspace.brief, tuple(requirements),
        workspace.evidence_by_place_id, workspace.evidence_store, workspace.route_evidence_by_id,
        workspace.entity_matches, workspace.successful_web_queries, workspace.planning_skeleton,
        workspace.candidate_decisions))
    return replace(candidate, handoff_fingerprint=_binding(candidate))


def revalidate_candidate(candidate, current_brief):
    """Return independently recomputed evidence only for an intact, current handoff."""
    from .optimization import OptimizationProblem
    r = candidate.result
    if (not r.metrics or candidate.handoff_fingerprint != _binding(candidate)
            or not current_brief or brief_fingerprint(current_brief) != brief_fingerprint(candidate.brief)
            or not r.draft_itinerary
            or r.source_place_fingerprint != place_fingerprint(candidate.places)
            or r.validated_candidate_fingerprint != candidate_fingerprint(r)
            or r.requirements_fingerprint != requirements_fingerprint(candidate.requirements)
            or r.effective_evidence_fingerprint != evidence_fingerprint(candidate.evidence,
                candidate.routes, candidate.matches, candidate.queries)):
        return None
    from .preference_projection import place_requirements
    # The authoritative preferences independently determine required places.
    if not set(place_requirements(current_brief)).issubset(candidate.requirements):
        return None
    problem = OptimizationProblem(candidate.brief, candidate.places, candidate.routes, candidate.skeleton,
                                  candidate.decisions, candidate.evidence)
    report = validate_draft_itinerary(brief=candidate.brief, draft=r.draft_itinerary,
        verified_places=candidate.places, evidence_store=candidate.evidence,
        route_evidence_by_id=candidate.routes, planning_skeleton=candidate.skeleton,
        candidate_decisions=candidate.decisions, current_optimization_fingerprint=problem.fingerprint,
        current_brief=current_brief, require_current_brief=True)
    ws = SimpleNamespace(draft_itinerary=r.draft_itinerary, evidence_by_place_id=candidate.places,
        evidence_store=candidate.evidence, brief=current_brief, entity_matches=candidate.matches,
        successful_web_queries=candidate.queries)
    checks = evaluate_requirements(candidate.requirements, ws)
    if report != r.validation or checks != r.completion_checks:
        return None
    return report, checks


def validate_candidate(candidate, current_brief):
    """Strict completion remains the contract for callers requiring completion."""
    r = candidate.result
    if (r.status is not PlannerOutcomeStatus.COMPLETED or not r.metrics
            or r.metrics.termination_reason.value != 'normal_completion'
            or r.metrics.cancellation_state.value != 'none'):
        return False
    checked = revalidate_candidate(candidate, current_brief)
    return bool(checked and checked[0].is_valid and all(
        c.status is ConstraintEvaluationStatus.SATISFIED for c in checked[1]))
