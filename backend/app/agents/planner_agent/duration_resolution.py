"""Resolve planning durations without turning estimates into place facts."""
from dataclasses import dataclass

from .contracts import FactSourceKind


@dataclass(frozen=True)
class DurationResolution:
    minutes: int
    source: str
    uncertainty: str | None = None


_CATEGORIES = (
    ("large_museum", 120, ("large_museum",)),
    ("museum", 90, ("entertainment.museum", "museum")),
    ("gallery", 60, ("entertainment.culture.gallery", "art_gallery")),
    ("exterior", 25, ("architecture_exterior",)),
    ("landmark", 30, ("public_landmark",)),
    ("viewpoint", 30, ("tourism.attraction.viewpoint", "viewpoint")),
    ("park", 45, ("leisure.park", "park")),
    ("historic_neighborhood", 75, ("historic_neighborhood",)),
    ("restaurant", 75, ("catering.restaurant", "restaurant")),
    ("cafe", 40, ("catering.cafe", "cafe")),
    ("market", 60, ("public_market",)),
)
_FIXED = ("tourism.tour", "tour", "cruise", "performance", "theatre", "theater",
          "concert", "reservation", "booking", "appointment", "transport",
          "scheduled", "booked", "timed", "ticketed", "departure", "flight",
          "ferry", "train", "ticketed_performance", "fixed_duration", "tourism.cruise")


def _matches(value, prefix):
    return value == prefix or value.startswith(prefix + ".")


def fixed_duration(place):
    values = {str(v).strip().casefold().replace(" ", "_")
              for v in (getattr(place, "category", None), *getattr(place, "tags", ())) if v}
    return getattr(place, "duration_type", "unknown") == "fixed" or any(
        _matches(v, marker) or ("." not in marker and marker in v.replace(".", "_").split("_"))
        for v in values for marker in _FIXED
    )


def category_duration(place):
    if not place.provenance.verified or fixed_duration(place):
        return None
    values = {str(v).strip().casefold().replace(" ", "_")
              for v in (place.category, *place.tags) if v}
    matches = {name for name, _, aliases in _CATEGORIES
               if any(_matches(v, a) for v in values for a in aliases)}
    if "large_museum" in matches:
        matches.discard("museum")
    if len(matches) != 1:
        return None
    if (getattr(place, "is_meal_venue", False) or "catering" in values) and not matches <= {"restaurant", "cafe", "market"}:
        return None
    return next(minutes for name, minutes, _ in _CATEGORIES if name in matches)


def resolve_duration(place, intent=None, *, allow_category=True):
    """Known user/store or verified place duration, model estimate, category, unknown."""
    if place is None or not place.provenance.verified:
        return None
    if type(place.duration_min) is int and place.duration_min > 0:
        source = "user_provided" if place.provenance.source is FactSourceKind.CADENSY_TRIP_STORE else "place_fact"
        return DurationResolution(place.duration_min, source)
    if fixed_duration(place):
        return None
    if (intent and intent.duration_source == "model_estimate"
            and type(intent.estimated_duration_min) is int
            and 15 <= intent.estimated_duration_min <= 480
            and intent.uncertainty in {"low", "medium", "high"}):
        return DurationResolution(intent.estimated_duration_min, "model_estimate", intent.uncertainty)
    minutes = category_duration(place) if allow_category else None
    return DurationResolution(minutes, "category_estimate", "high") if minutes else None
