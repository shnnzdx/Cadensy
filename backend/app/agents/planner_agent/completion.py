"""Independent, fail-closed checks for caller-owned planning requirements."""
from __future__ import annotations

import re
import hashlib
from urllib.parse import urlsplit

from .contracts import (
    CompletionCheck, ConstraintEvaluationStatus as Status, EvidenceStatus,
    GoalRequirement, VerificationLevel,
)
from .evidence import canonicalize_url


def _norm(value):
    return " ".join(str(value or "").casefold().split())


def requirement_place_ids(workspace, subject, *, verified_identity_required=False):
    """Resolve only exact names or an existing verified identity binding."""
    from .contracts import EntityResolutionStatus
    store = workspace.evidence_store
    places = workspace.evidence_by_place_id
    ids = (set() if verified_identity_required else {
        p.place_id for p in places.values() if store.is_place_eligible(p.place_id) and p.provenance.verified
        and _norm(subject) in {_norm(p.place_id), _norm(p.name), _norm(p.local_name)} - {""}})
    for key, match in workspace.entity_matches.items():
        p = places.get(match.matched_place_id)
        if (_norm(key) == _norm(subject) and match.status is EntityResolutionStatus.RESOLVED
                and match.navigable and match.coordinates_verified and p and p.provenance.verified
                and store.is_place_eligible(p.place_id)):
            ids.add(p.place_id)
    return ids


def brief_fingerprint(brief):
    from .group_alternatives import _brief_state
    return hashlib.sha256(repr(_brief_state(brief)).encode()).hexdigest()


def authorization_binding(trip_id, actor_id, brief):
    return hashlib.sha256(repr((trip_id, actor_id, brief_fingerprint(brief))).encode()).hexdigest()


def place_fingerprint(places):
    return hashlib.sha256(repr(tuple(sorted(places.items()))).encode()).hexdigest()


def _source_host(url):
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
            return ""
        parts = host.split(".")
        if len(parts) < 2:
            return ""
        # Group subdomains conservatively under their publisher domain.
        suffix = 3 if len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "gov", "ac", "net"} else 2
        return ".".join(parts[-suffix:])
    except ValueError:
        return ""


def requirements_fingerprint(requirements):
    return hashlib.sha256(repr(tuple(requirements)).encode("utf8")).hexdigest()


def evidence_fingerprint(store=None, routes=None, matches=None, queries=None):
    rows = (tuple(sorted((k, repr(v)) for k, v in store.facts_by_id.items())) if store else (),
            tuple(sorted((k, repr(v)) for k, v in store.conflicts_by_id.items())) if store else (),
            tuple(sorted((k, repr(v)) for k, v in store._raw_sources.items())) if store else (),
            tuple(sorted((k, repr(v)) for k, v in store.web_hits_by_id.items())) if store else (),
            tuple(sorted((k, repr(v)) for k, v in (routes or {}).items())),
            tuple(sorted((k, repr(v)) for k, v in (matches or {}).items())),
            tuple(sorted(queries or ())))
    if store and store.invalidated_place_ids:
        rows += (tuple(sorted(store.invalidated_place_ids)),)
    return hashlib.sha256(repr(rows).encode("utf8")).hexdigest()


def candidate_fingerprint(result):
    payload = (result.status, result.draft_itinerary, result.validation, result.completion_checks,
               result.requirements_fingerprint, result.effective_evidence_fingerprint,
               result.source_trip_id, result.source_plan_revision, result.source_itinerary_revision,
               result.source_input_fingerprint, result.source_authorization_binding,
               result.source_place_fingerprint)
    return hashlib.sha256(repr(payload).encode("utf8")).hexdigest()


def requirements_from_goal(goal: str) -> tuple[GoalRequirement, ...]:
    """Recognize a small explicit research grammar. Unsupported commands need review.

    Structured caller requirements are preferred. Ordinary planning preferences
    are not promoted to mandatory tasks by this parser.
    """
    requirements = []
    pattern = re.compile(
        r"\b(cross[- ]check|verify)\s+(.+?)\s+(admission price|ticket price|price|opening hours)"
        r"(?=\s+across\s+(?:search\s+)?(?:providers|sources)|[.,;]|$)", re.I)
    consumed = []
    for match in pattern.finditer(goal):
        cross = match.group(1).casefold().startswith("cross")
        suffix = goal[match.end():]
        if cross and not re.match(r"\s+across\s+(?:search\s+)?(?:providers|sources)\b", suffix, re.I):
            requirements.append(GoalRequirement("unsupported", ""))
        else:
            requirements.append(GoalRequirement("fact", match.group(2).strip(),
                "opening_hours" if "hours" in match.group(3).casefold() else "price",
                2 if cross else 1))
        consumed.append(match.span())
    for match in re.finditer(r"\b(?:visiting|must visit|must include)\s+([^.;]+)", goal, re.I):
        names = re.split(r"\s+(?:with|on|during|under|using)\s+", match.group(1), maxsplit=1, flags=re.I)[0]
        subjects = [s.strip(" ,") for s in re.split(r"\s+and\s+|,\s*", names) if s.strip(" ,")]
        if subjects:
            requirements.extend(GoalRequirement("activity", s) for s in subjects)
            consumed.append(match.span())
    for match in re.finditer(r"\bfind\s+(?:an?\s+)?([^,.;]+?)\s+in\s+([^,.;]+?)(?=\s+via\b|[,.;]|$)", goal, re.I):
        requirements.append(GoalRequirement("discovery", match.group(1).strip()))
        consumed.append(match.span())
        # Geographic resolution is part of the discovery check.
        tail = re.match(r"\s*(?:via web search)?\s*,\s*resolve its geographic entity", goal[match.end():], re.I)
        if tail:
            consumed.append((match.end(), match.end() + tail.end()))
    for match in re.finditer(r"\bconduct multi-step\s+(.+?)\s+research across several web sources\b", goal, re.I):
        requirements.append(GoalRequirement("research", match.group(1).strip(), min_independent_sources=3))
        consumed.append(match.span())
    # Detect explicit research or inclusion commands outside the supported grammar.
    commands = re.finditer(r"\b(?:cross[- ]check|verify|research|investigate|confirm|must|visiting|find|"
                           r"required|ensure|compare|check|book|reserve|resolve)\b", goal, re.I)
    if any(not any(a <= m.start() < b for a, b in consumed) for m in commands):
        requirements.append(GoalRequirement("unsupported", ""))
    return tuple(requirements)


def evaluate_requirements(requirements, workspace):
    checks = []
    draft = workspace.draft_itinerary
    places = workspace.evidence_by_place_id
    store = workspace.evidence_store
    for req in requirements:
        status = Status.INSUFFICIENT_DATA
        code = "UNSUPPORTED_REQUIRED_TASK"
        if req.kind == "activity" and req.subject:
            code = "REQUIRED_ACTIVITY"
            ids = requirement_place_ids(workspace, req.subject,
                                        verified_identity_required=req.verified_identity_required)
            if req.verified_identity_required:
                code = "REQUIRED_PLACE_UNRESOLVED" if len(ids) != 1 else "REQUIRED_PLACE_NOT_SCHEDULED"
                if len(ids) != 1:
                    ids = set()
            scheduled = {a.place_id for d in draft.days for a in d.activities} if draft else set()
            if ids & scheduled:
                status = Status.SATISFIED
                if req.verified_identity_required:
                    code = "REQUIRED_PLACE_SCHEDULED"
        elif req.kind == "discovery" and req.subject:
            from .contracts import EntityResolutionStatus
            code = "REQUIRED_DISCOVERY"
            scheduled = {a.place_id for d in draft.days for a in d.activities} if draft else set()
            for match in workspace.entity_matches.values():
                p = places.get(match.matched_place_id)
                if (match.status is EntityResolutionStatus.RESOLVED and match.navigable
                        and match.coordinates_verified and p and store.is_place_eligible(p.place_id) and p.provenance.verified and p.place_id in scheduled
                        and any(_norm(req.subject) in _norm(h.title + " " + h.snippet)
                                and _norm(p.name) in _norm(h.title + " " + h.snippet)
                                for h in store.web_hits_by_id.values())):
                    status = Status.SATISFIED
                    break
        elif req.kind == "research" and req.subject:
            code = "REQUIRED_RESEARCH"
            hits = [h for h in store.web_hits_by_id.values()
                    if _norm(req.subject) in _norm(h.title + " " + h.snippet)]
            urls = {canonicalize_url(h.url) for h in hits if urlsplit(h.url).scheme in {"http", "https"}}
            if len(urls) >= max(1, req.min_independent_sources) and len(workspace.successful_web_queries) >= 2:
                status = Status.SATISFIED
        elif req.kind == "fact" and req.subject and req.fact_type in {"price", "opening_hours"}:
            from .effective_facts import current_fact_support, resolve_effective_activity_facts
            code = "REQUIRED_FACT"
            ids = requirement_place_ids(workspace, req.subject)
            dates = workspace.brief.planned_dates if workspace.brief else ()
            def supported(place_id, day):
                facts = current_fact_support(evidence_store=store, place_id=place_id,
                    fact_type=req.fact_type, day_date=day,
                    audience=(req.audience or "adult") if req.fact_type == "price" else req.audience)
                effective = resolve_effective_activity_facts(place=places[place_id], day_date=day,
                    trip_currency=workspace.brief.currency, participant_count=workspace.brief.participant_count,
                    audience=req.audience or "adult", evidence_store=store)
                if not any(f.evidence_id in effective.active_evidence_ids for f in facts):
                    return False
                groups = {}
                for f in facts:
                    if (f.verification_level not in {VerificationLevel.SEMANTICALLY_VERIFIED,
                                                      VerificationLevel.CONSTRAINT_ELIGIBLE}
                            or f.source_evidence_id not in store._raw_sources or f.value is None):
                        continue
                    raw = store._raw_sources[f.source_evidence_id]
                    if f.original_source_url != raw.original_url:
                        continue
                    host = _source_host(raw.canonical_url)
                    if not host or not f.supporting_excerpt.strip():
                        continue
                    if req.fact_type == "price" and (not f.currency or len(f.currency.strip()) != 3
                            or _norm(f.unit) not in {"per_person", "per_group", "per_visit"}
                            or _norm(f.audience) not in {req.audience or "adult", "general"}):
                        continue
                    key = (repr(f.value), _norm(f.currency), _norm(f.unit),
                           _norm(f.audience) or "general")
                    groups.setdefault(key, []).append((host, _norm(f.supporting_excerpt)))
                for rows in groups.values():
                    # Distinct search providers or URL paths do not establish independence.
                    hosts, excerpts = set(), set()
                    for host, excerpt in sorted(rows):
                        if host not in hosts and excerpt not in excerpts:
                            hosts.add(host)
                            excerpts.add(excerpt)
                    if len(hosts) >= req.min_independent_sources:
                        return True
                return False
            if dates and any(all(supported(pid, day) for day in dates) for pid in ids):
                status = Status.SATISFIED
        checks.append(CompletionCheck(code, status))
    return tuple(checks)
