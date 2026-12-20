"""Public cost disclosures for the current persisted export projection."""
from math import isfinite

from ..plans.published_evidence import cost_identity, verified_cost, cost_bound


def activity_cost_label(item, currency, hour):
    evidence = item.planning_evidence if isinstance(item.planning_evidence, dict) else {}
    if not evidence:
        return None
    if hour is None or evidence.get("cost_binding") != cost_identity(item, hour):
        return "Cost unverified"
    cost = evidence.get("cost") if isinstance(evidence.get("cost"), dict) else {}
    if cost.get("kind") == "estimated":
        lower, upper = (cost_bound(cost, currency, side, estimated=True) for side in ("lower", "upper"))
        if lower is not None and upper is not None:
            amount = f"{upper:.2f}" if lower == upper else f"{lower:.2f}–{upper:.2f}"
            return f"Estimated {currency} {amount} per person"
    upper = verified_cost(item, currency, hour)
    lower = cost.get("lower")
    if (upper is None or not cost.get("lower_reliable") or not isinstance(lower, (int, float))
            or not isfinite(lower) or lower < 0 or lower > upper):
        return "Cost unverified"
    if cost.get("kind") == "exact" and lower == upper:
        return f"{currency} {upper:.2f} per person (verified)"
    if cost.get("kind") == "range":
        return f"{currency} {lower:.2f}–{upper:.2f} per person (verified range)"
    return "Cost unverified"
