"""Project explicitly public completion requirements into the model goal."""

from dataclasses import replace

from .security import ProtectedDataRegistry, SecurityBoundaryError


def model_visible_goal(request, brief, registry, protected_secrets):
    safe_goal = registry.redact(request.goal)
    if not request.public_requirements:
        return safe_goal

    # Public place names can contain words also used as private interests.
    # Retain all other protections when displaying an explicitly public name.
    sensitive = ProtectedDataRegistry()
    sensitive.register((request.trip_id, request.actor_membership_id, *protected_secrets))
    without_interests = replace(brief, member_preferences=tuple(
        replace(profile, interests=()) for profile in brief.member_preferences))
    sensitive.register_group(without_interests)
    lines = []
    for req in dict.fromkeys(request.public_requirements):
        if (req not in request.requirements or req.kind not in {"activity", "fact"}
                or sensitive.redact(req.subject) != req.subject):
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
            if req.fact_type == "opening_hours":
                templates = (f"{req.subject} opening hours", f"{req.subject} visitor hours")
            elif req.fact_type == "price":
                audience_word = f"{req.audience} " if req.audience else ""
                templates = (f"{req.subject} {audience_word}admission price",)
            else:
                templates = ()
            for query in templates:
                registry.public_fact_guards[" ".join(query.casefold().split())] = sensitive
    return safe_goal + ("\nPublic completion requirements:\n" + "\n".join(lines) if lines else "")
