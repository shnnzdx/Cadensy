"""Interval-based Cost Aggregation & Strict Budget Reasoning (PA-02B B07).

Invariants:
- Supports Exact, Range, Estimated, and Unknown costs.
- Different currencies are NEVER silently added; conversion requires an explicit
  traceable ``fx_rate_to_trip_currency`` and ``fx_rate_timestamp``.
- Hard budget evaluation uses interval reasoning:
    * Reliable lower bound > ceiling -> ``VIOLATED``
    * All applicable costs have reliable upper bounds AND total upper bound <= ceiling
      AND no unconvertible currencies -> ``SATISFIED``
    * Otherwise (unknowns, estimates, missing upper bounds, unconvertible currencies)
      -> ``INSUFFICIENT_DATA``
- Explicitly documents cost scope (activities, meals, ground transport only;
  excludes lodging and flights).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .contracts import (
    ConstraintEvaluationStatus,
    CostEstimate,
    CostKind,
    CostScope,
)


@dataclass(frozen=True)
class CostAggregation:
    """Deterministic interval summary over a sequence of CostEstimates."""

    trip_currency: str
    lower_bound: float
    upper_bound: float | None
    all_upper_reliable: bool
    unknown_count: int
    estimated_count: int
    unconvertible_currencies: tuple[str, ...]
    included_scopes: tuple[CostScope, ...]
    scope_note: str = (
        "Covers activities, meals, and ground transport only; excludes lodging and flights."
    )


def aggregate_cost_intervals(
    costs: Sequence[CostEstimate], *, trip_currency: str
) -> CostAggregation:
    """Aggregate per-item CostEstimates into a trip-currency interval."""
    norm_trip_curr = (trip_currency or "USD").strip().upper()
    lower_sum = 0.0
    upper_sum = 0.0
    all_upper_reliable = True
    unknown_count = 0
    estimated_count = 0
    unconvertible: set[str] = set()
    scopes: list[CostScope] = []

    for item in costs:
        if item.scope not in scopes:
            scopes.append(item.scope)

        if item.kind is CostKind.UNKNOWN:
            unknown_count += 1
            all_upper_reliable = False
            continue
        if item.kind is CostKind.ESTIMATED:
            estimated_count += 1
            all_upper_reliable = False
            continue

        # Currency alignment check
        item_curr = (item.currency or "").strip().upper()
        fx = 1.0
        if item_curr and item_curr != norm_trip_curr:
            if (
                item.fx_rate_to_trip_currency is not None
                and item.fx_rate_to_trip_currency > 0
                and item.fx_rate_timestamp
            ):
                fx = float(item.fx_rate_to_trip_currency)
            else:
                unconvertible.add(item_curr)
                all_upper_reliable = False
                continue
        elif not item_curr:
            all_upper_reliable = False
            continue

        if item.reliable_lower_bound and item.min_amount is not None:
            lower_sum += float(item.min_amount) * fx

        if item.reliable_upper_bound and item.max_amount is not None:
            upper_sum += float(item.max_amount) * fx
        else:
            all_upper_reliable = False

    return CostAggregation(
        trip_currency=norm_trip_curr,
        lower_bound=round(lower_sum, 2),
        upper_bound=round(upper_sum, 2) if all_upper_reliable else None,
        all_upper_reliable=all_upper_reliable,
        unknown_count=unknown_count,
        estimated_count=estimated_count,
        unconvertible_currencies=tuple(sorted(unconvertible)),
        included_scopes=tuple(scopes),
    )


def evaluate_interval_budget_ceiling(
    aggregation: CostAggregation, *, ceiling: float
) -> tuple[ConstraintEvaluationStatus, str]:
    """Evaluate a hard budget ceiling using interval-based reasoning."""
    if aggregation.lower_bound > float(ceiling) + 1e-6:
        return (
            ConstraintEvaluationStatus.VIOLATED,
            (
                f"Reliable minimum cost ({aggregation.lower_bound:.2f} "
                f"{aggregation.trip_currency} per person) already exceeds "
                f"required budget ceiling ({float(ceiling):.2f})."
            ),
        )

    if (
        aggregation.all_upper_reliable
        and aggregation.upper_bound is not None
        and not aggregation.unconvertible_currencies
        and aggregation.upper_bound <= float(ceiling) + 1e-6
    ):
        return (
            ConstraintEvaluationStatus.SATISFIED,
            (
                f"Reliable upper-bound cost ({aggregation.upper_bound:.2f} "
                f"{aggregation.trip_currency} per person) is within budget ceiling "
                f"({float(ceiling):.2f}). ({aggregation.scope_note})"
            ),
        )

    reasons: list[str] = []
    if aggregation.unconvertible_currencies:
        reasons.append(
            "missing FX conversion for "
            + ", ".join(aggregation.unconvertible_currencies)
        )
    if aggregation.unknown_count:
        reasons.append(f"{aggregation.unknown_count} item(s) have unknown cost")
    if aggregation.estimated_count:
        reasons.append(f"{aggregation.estimated_count} item(s) have estimated-only cost")
    if not reasons:
        reasons.append("not all applicable items have a reliable cost upper bound")
    return (
        ConstraintEvaluationStatus.INSUFFICIENT_DATA,
        "Required budget ceiling cannot be verified: " + "; ".join(reasons) + ".",
    )
