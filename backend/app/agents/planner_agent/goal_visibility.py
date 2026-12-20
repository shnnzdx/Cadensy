"""Project explicitly public completion requirements into the model goal."""

from dataclasses import replace

from .security import ProtectedDataRegistry, SecurityBoundaryError


def public_fact_templates(subject, kind, audience=None):
    """Exact templates shared by registration and program research."""
    if kind == "opening_hours":
        return (f"{subject} opening hours", f"{subject} visitor hours")
    if kind == "price":
        return (f"{subject} {audience + ' ' if audience else ''}admission price",)
    return ()


def model_visible_goal(request, brief, registry, protected_secrets):
    safe_goal = registry.redact(request.goal)
    if not request.public_requirements and not request.public_preferred_places:
        return safe_goal

    # Public place names can contain words also used as private interests.
    # Retain all other protections when displaying an explicitly public name.
    sensitive = ProtectedDataRegistry()
    sensitive.register((request.trip_id, request.actor_membership_id, *protected_secrets))
    without_interests = replace(brief, member_preferences=tuple(
        replace(profile, interests=(), interest_selections=()) for profile in brief.member_preferences))
    sensitive.register_group(without_interests)
    if request.product_preferences:
        # Public entity names may overlap ordinary interest words, but never
        # private venue/custom text or the protected non-interest registry.
        sensitive.protected_literals.update(registry.non_interest_literals)
        sensitive.non_interest_literals.update(registry.non_interest_literals)
        sensitive.protected_numbers.update(registry.protected_numbers)
        sensitive.model_private_literals.update(registry.model_private_literals)
    lines = []
    for req in dict.fromkeys(request.public_requirements):
        if (req not in request.requirements or req.kind not in {"activity", "fact"}
                or sensitive.redact(req.subject) != req.subject
                or sensitive.redact_model_private(req.subject) != req.subject):
            continue
        try:
            sensitive.check_outbound_text(req.subject)
        except SecurityBoundaryError:
            continue
        registry.public_place_names.add(req.subject.casefold())
        registry.public_place_guards[req.subject.casefold()] = sensitive
        if req.kind == "activity":
            lines.append(f"Activity location: {req.subject}")
        else:
            audience = f" ({req.audience})" if req.audience else ""
            lines.append(f"Evidence for {req.subject}: {req.fact_type}{audience}")
            for query in public_fact_templates(req.subject, req.fact_type, req.audience):
                registry.public_fact_guards[" ".join(query.casefold().split())] = sensitive
    preferences = []
    for name in dict.fromkeys(request.public_preferred_places):
        if sensitive.redact_public_entity_name(name) != name:
            continue
        try:
            sensitive.check_outbound_text(name)
        except SecurityBoundaryError:
            continue
        registry.public_place_names.add(name.casefold())
        registry.public_place_guards[name.casefold()] = sensitive
        preferences.append(f"Optional preferred location: {name}")
    return (safe_goal + ("\nPublic completion requirements:\n" + "\n".join(lines) if lines else "")
            + ("\nOptional preferred locations (not mandatory):\n" + "\n".join(preferences) if preferences else ""))
