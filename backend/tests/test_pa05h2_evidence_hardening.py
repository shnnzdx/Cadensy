"""Price and malformed evidence contract regressions."""
from datetime import date

import pytest

from app.db.models import PlanItem
from app.domain.plans.published_evidence import (
    activity_projection, cost_identity, current_route, published_cost_bounds, publication_contract,
)
from types import SimpleNamespace


def item_with_cost(cost):
    item = PlanItem(id="card", day_date=date(2027, 3, 1), start_hour=9, duration_min=60,
                    title="Museum", place="Museum")
    item.planning_evidence = {"cost": cost, "cost_binding": cost_identity(item, 9)}
    return item


@pytest.mark.parametrize("kind,lower,upper,state,values", [
    ("exact", 32, 32, "verified_exact", {"amount": 32}),
    ("exact", 0, 0, "verified_exact", {"amount": 0}),
    ("range", 20, 35, "verified_range", {"minimum": 20, "maximum": 35}),
    ("estimated", 12, 18, "estimated", {"minimum": 12, "maximum": 18}),
    ("unknown", None, None, "unverified", {}),
    ("range", 35, 20, "unverified", {}),
    ("exact", 1, float("inf"), "unverified", {}),
    ("exact", float("nan"), float("nan"), "unverified", {}),
    ("exact", True, True, "unverified", {}),
    ("exact", -1, -1, "unverified", {}),
])
def test_price_projection(kind, lower, upper, state, values):
    cost = dict(kind=kind, lower=lower, upper=upper, currency="USD", unit="per_person",
                scope="activity", source_unit="per_person", lower_reliable=True, upper_reliable=True)
    item = item_with_cost(cost)
    assert activity_projection(item, 9, "USD")["price"] == {"state": state, "currency": "USD", **values}
    assert activity_projection(item, 9, "EUR")["price"] == {"state": "unverified", "currency": "EUR"}
    assert activity_projection(item, 10, "USD")["price"]["state"] == "unverified"
    if kind == "range" and lower == 20:
        projection = SimpleNamespace(activities=[SimpleNamespace(activity_card_id="card", time_value=9)])
        assert published_cost_bounds([item], projection, "USD") == (20, 35, None)
    cost["scope"] = "ground_transport"
    assert activity_projection(item, 9, "USD")["price"]["state"] == "unverified"


@pytest.mark.parametrize("bad", [[], ["bad"], "bad", {"cost": ["bad"]},
    {"opening_hours": ["bad"]}, {"cost": {"kind": "exact", "upper": float("nan")}}])
def test_malformed_evidence_is_unverified(bad):
    item = item_with_cost({})
    item.planning_evidence = bad
    projection = SimpleNamespace(activities=[SimpleNamespace(activity_card_id="card", time_value=9)])
    assert activity_projection(item, 9, "USD")["price"]["state"] == "unverified"
    assert published_cost_bounds([item], projection, "USD") == (None, None, None)


@pytest.mark.parametrize("bad", [[], ["bad"], "bad", {"version": 99},
    {"version": 2, "participant_count": 2, "required_hours_item_ids": [{}]}])
def test_incompatible_publication_is_rejected(bad):
    assert publication_contract(bad)[1] is False


def test_malformed_route_is_unverified():
    a, b = item_with_cost({}), item_with_cost({})
    for route in (["bad"], {"duration_sec": float("nan"), "buffer_min": 0},
                  {"duration_sec": 10, "buffer_min": 0, "mode": "walk", "departure": 42}):
        b.incoming_route = route
        assert current_route(a, b, 9, 11) is None


@pytest.mark.parametrize("field,value", [
    ("unit", "per_group"), ("scope", "ground_transport"), ("source_unit", "unknown"),
    ("upper", None), ("lower", None),
])
def test_incomplete_price_metadata_cannot_verify_budget(field, value):
    cost = dict(kind="exact", lower=20, upper=20, currency="USD", unit="per_person",
                scope="activity", source_unit="per_person", lower_reliable=True, upper_reliable=True)
    cost[field] = value
    item = item_with_cost(cost)
    projection = SimpleNamespace(activities=[SimpleNamespace(activity_card_id="card", time_value=9)])
    assert activity_projection(item, 9, "USD")["price"]["state"] == "unverified"
    assert published_cost_bounds([item], projection, "USD") == (None, None, None)
