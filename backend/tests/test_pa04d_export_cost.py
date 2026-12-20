from datetime import date
from types import SimpleNamespace

from app.domain.plans.published_evidence import cost_identity
from app.domain.trips.final_export import activity_cost_label


def test_export_only_discloses_current_reliable_cost_bounds():
    item = SimpleNamespace(id="a", day_date=date(2026, 12, 20), duration_min=60,
        title="Museum", place="District", lat=1.0, lng=2.0, price_per_person=None,
        planning_evidence={})
    assert activity_cost_label(item, "USD", 10) is None
    item.planning_evidence = {
        "cost_binding": cost_identity(item, 10),
        "cost": {"kind": "range", "lower": 18, "upper": 22, "currency": "USD",
                 "unit": "per_person", "scope": "activity", "source_unit": "per_person",
                 "lower_reliable": True, "upper_reliable": True},
    }
    assert activity_cost_label(item, "USD", 10) == "USD 18.00–22.00 per person (verified range)"
    assert activity_cost_label(item, "EUR", 10) == "Cost unverified"
    assert activity_cost_label(item, "USD", 11) == "Cost unverified"
    item.planning_evidence["cost"].update(kind="estimated")
    assert activity_cost_label(item, "USD", 10) == "Estimated USD 18.00–22.00 per person"
    item.planning_evidence["cost"].update(kind="range")
    item.planning_evidence["cost"]["lower_reliable"] = False
    assert activity_cost_label(item, "USD", 10) == "Cost unverified"
    item.planning_evidence["cost"].update(kind="unknown", upper=None)
    assert activity_cost_label(item, "USD", 10) == "Cost unverified"
