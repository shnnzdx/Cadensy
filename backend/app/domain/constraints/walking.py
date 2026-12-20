"""Daily walking limits use known, current planned-transfer facts in metres.

Unknown portions do not erase a reliable lower bound. Only an explicit
planned-transfer scope may pass from transfer evidence alone; whole-day or
omitted scope retains its original uncertainty.
"""
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from math import isfinite
from typing import Iterable


class WalkingStatus(str, Enum):
    SATISFIED = "satisfied"
    VIOLATED = "violated"
    INSUFFICIENT_DATA = "insufficient_data"


def _meters(value) -> Decimal | None:
    if type(value) not in (int, float, Decimal):
        return None
    try:
        if not isfinite(value) or value < 0:
            return None
    except (ValueError, OverflowError):
        return None
    return Decimal(str(value))


@dataclass(frozen=True)
class TransferWalking:
    known_m: Decimal | None
    complete: bool

    @classmethod
    def from_route(cls, mode, walking_m, complete=None):
        known = _meters(walking_m)
        # A pure walking route's measured walking distance is complete;
        # older mixed-mode evidence lacks proof of complete leg coverage.
        # Missing distances, including motorized routes with no walking
        # breakdown, are never silently converted into zero.
        return cls(known, known is not None and (
            complete is True or (mode == "walk" and complete is None)))

    @classmethod
    def unknown(cls):
        return cls(None, False)


@dataclass(frozen=True)
class DayWalking:
    known_m: Decimal | None
    complete: bool
    transfer_count: int

    @classmethod
    def from_transfers(cls, transfers: Iterable[TransferWalking]):
        rows = tuple(transfers)
        known = [r.known_m for r in rows if r.known_m is not None]
        return cls(sum(known, Decimal(0)) if known else None,
                   all(r.complete for r in rows), len(rows))

    @property
    def known_km(self) -> float | None:
        return float(self.known_m / 1000) if self.known_m is not None else None


def evaluate_walking_limit(params: dict, facts: DayWalking) -> WalkingStatus:
    limit = _meters(params.get("max_km_per_day"))
    if limit is None:
        return WalkingStatus.INSUFFICIENT_DATA
    if facts.known_m is not None and facts.known_m > limit * 1000:
        return WalkingStatus.VIOLATED
    if params.get("scope") == "planned_transfers" and facts.complete:
        return WalkingStatus.SATISFIED
    return WalkingStatus.INSUFFICIENT_DATA


def walking_transfer_for_route(route, origin, destination) -> TransferWalking:
    """Project directional route evidence only for unchanged known coordinates.

    The caller also checks applicability, time and mode when selecting the
    route. This is shared by the scheduler and the independent validator.
    """
    if route is None or origin is None or destination is None:
        return TransferWalking.unknown()
    for place, lat, lon in ((origin, route.origin_lat, route.origin_lon),
                            (destination, route.destination_lat, route.destination_lon)):
        for current, recorded in ((place.latitude, lat), (place.longitude, lon)):
            if (type(current) not in (int, float) or type(recorded) not in (int, float)
                    or not isfinite(current) or not isfinite(recorded) or abs(current - recorded) > 1e-6):
                return TransferWalking.unknown()
    return TransferWalking.from_route(route.mode.value, route.walking_distance_m,
                                      route.walking_distance_complete)
