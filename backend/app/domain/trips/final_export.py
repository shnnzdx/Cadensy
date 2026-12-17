"""Public cost disclosures for the current persisted export projection."""
from math import isfinite

from ..plans.published_evidence import cost_identity, verified_cost


def activity_cost_label(item, currency, hour):
    evidence = item.planning_evidence or {}
    if not evidence:
        return None
    if hour is None or evidence.get("cost_binding") != cost_identity(item, hour):
        return "Cost unverified"
    cost = evidence.get("cost") or {}
    if cost.get("kind") == "estimated" and cost.get("currency") == currency:
        lower, upper = cost.get("lower"), cost.get("upper")
        if all(isinstance(v, (int, float)) and isfinite(v) and v >= 0 for v in (lower, upper)) and lower <= upper:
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
