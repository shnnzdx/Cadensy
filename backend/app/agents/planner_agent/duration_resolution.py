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
          "concert", "event", "events", "reservation", "booking", "appointment", "transport",
          "scheduled", "booked", "timed", "ticketed", "departure", "flight",
          "ferry", "train", "ticketed_performance", "fixed_duration", "tourism.cruise")

# A castle is a plausible self-paced visit, but its visit length varies too
# widely for a dependable category duration. Broad building categories do not qualify.
_VARIABLE_VISITS = ("tourism.sights.castle",)


def _values(place):
    return {str(v).strip().casefold().replace(" ", "_")
            for v in (getattr(place, "category", None), *getattr(place, "tags", ())) if v}


def _matches(value, prefix):
    return value == prefix or value.startswith(prefix + ".")


def fixed_duration(place):
    values = _values(place)
    return getattr(place, "duration_type", "unknown") == "fixed" or any(
        _matches(v, marker) or ("." not in marker and marker in v.replace(".", "_").split("_"))
        for v in values for marker in _FIXED
    )


def category_duration(place):
    if not place.provenance.verified or fixed_duration(place):
        return None
    values = _values(place)
    if any(_matches(v, a) for v in values for a in _VARIABLE_VISITS):
        return None
    matches = {name for name, _, aliases in _CATEGORIES
               if any(_matches(v, a) for v in values for a in aliases)}
    if "large_museum" in matches:
        matches.discard("museum")
    if len(matches) != 1:
        return None
    if (getattr(place, "is_meal_venue", False) or "catering" in values) and not matches <= {"restaurant", "cafe", "market"}:
        return None
    return next(minutes for name, minutes, _ in _CATEGORIES if name in matches)


def editable_visit(place):
    """Require positive evidence before asking for a variable visit length."""
    if not place or not place.provenance.verified or fixed_duration(place):
        return False
    values = _values(place)
    variable = any(_matches(v, a) for v in values for a in _VARIABLE_VISITS)
    if variable and (getattr(place, "is_meal_venue", False) or "catering" in values
                     or any(_matches(v, a) for v in values for _, _, aliases in _CATEGORIES for a in aliases)):
        return False
    return (getattr(place, "duration_type", "unknown") == "self_paced"
            or variable or category_duration(place) is not None)


def duration_guidance(place):
    if place is None:
        return "unknown"
    if place.duration_min is not None:
        return "use_known_duration"
    if fixed_duration(place):
        return "fixed_duration_unknown"
    return "recommend_editable_duration" if editable_visit(place) else "unknown"


def safe_duration_subtypes(place):
    """Allowlisted structured categories only, for evaluation evidence."""
    allowed = (*_VARIABLE_VISITS, *(a for _, _, aliases in _CATEGORIES for a in aliases),
               "entertainment.culture.theatre", "tourism.tour", "tourism.cruise")
    return sorted({a for a in allowed if any(_matches(v, a) for v in _values(place))})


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
