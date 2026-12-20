"""Derive caller-owned planning inputs from submitted Preferences V2.

Detached data stays application-local. Only explicit model disclosure permits
interest projection; exact external place resolution requires both permissions.
Neither a custom interest nor an optional place creates a completion requirement.
"""
from dataclasses import replace

from .contracts import GoalRequirement
from .entity_resolution import _identity_text


def authorized_interest_topics(brief):
    topics = {}
    for profile in brief.member_preferences:
        if not profile.submitted:
            continue
        for selection in profile.interest_selections:
            if selection.get("model_disclosure") is not True:
                continue
            label = str(selection.get("label") or "").strip()
            if label:
                topics.setdefault(" ".join(label.casefold().split()), label)
    return tuple(topics.values())


def safe_model_interests(topics, registry):
    """Only explicitly authorized topics, sanitized without losing public overlap."""
    out = {}
    for raw in topics:
        clean = str(raw).strip()
        safe = registry.redact_public_entity_name(clean) if registry is not None else clean
        if clean and safe == clean and "[private]" not in safe:
            out.setdefault(" ".join(safe.casefold().split()), safe)
    return tuple(out.values())


def specific_place_requests(brief):
    """Deduplicate named intent, conservatively intersecting permissions."""
    requests = {}
    for profile in brief.member_preferences:
        if not profile.submitted:
            continue
        for row in profile.place_requests:
            key = _identity_text(row.name).removeprefix("the ")
            # Do not drop corrupted historical must-visit records merely
            # because identity normalization fails; completion stays unresolved.
            if not key:
                key = "invalid:" + row.name.casefold()
            if key in requests:
                prior = requests[key]
                row = replace(prior, intent=("must_visit"
                    if "must_visit" in (row.intent, prior.intent) else "prefer_to_visit"),
                    model_disclosure=prior.model_disclosure and row.model_disclosure,
                    provider_lookup=prior.provider_lookup and row.provider_lookup)
            requests[key] = row
    return tuple(requests.values())


def place_requirements(brief):
    return tuple(GoalRequirement("activity", r.name, verified_identity_required=True)
                 for r in specific_place_requests(brief) if r.intent == "must_visit")


def project_product_preferences(request, brief):
    rows = specific_place_requests(brief)
    effective = place_requirements(brief)
    visible = {r.name for r in rows if r.model_disclosure and r.provider_lookup
               and _identity_text(r.name).removeprefix("the ")}
    return replace(request, product_preferences=True,
        requirements=tuple(dict.fromkeys((*request.requirements, *effective))),
        public_requirements=tuple(dict.fromkeys((*request.public_requirements,
            *(req for req in effective if req.subject in visible)))),
        public_planning_interests=authorized_interest_topics(brief),
        public_preferred_places=tuple(r.name for r in rows
            if r.intent == "prefer_to_visit" and r.name in visible))


def required_place_binding_key(name):
    """Server-only key shared with current final validation."""
    from hashlib import sha256
    return sha256(_identity_text(name).removeprefix("the ").encode("utf8")).hexdigest()


def required_place_item_identity(item):
    """Keep verified place identity separate from editable schedule placement."""
    from hashlib import sha256
    evidence = item.planning_evidence or {}
    coordinates = tuple(None if v is None else float(v) for v in (item.lat, item.lng))
    return sha256(repr((item.id, item.title, item.place, coordinates,
                        evidence.get("place_id"))).encode("utf8")).hexdigest()
