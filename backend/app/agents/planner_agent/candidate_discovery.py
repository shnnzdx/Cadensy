"""Reusable preference-aware candidate discovery and shortlisting (PA-05G.2.1).

Design invariants:
- Reuses ``evaluate_selection_match`` (experience_semantics), ``_distance_km``
  (optimization), ``_identity_text`` / ``_IDENTITY_HINT_TOLERANCE_KM``
  (entity_resolution), and ``ProtectedDataRegistry`` (security).
- Private member preferences and raw user text NEVER leave the authorized local
  boundary; external retrieval uses only authorized destination, public
  categories, and anchor coordinates.
- Broad category recall never certifies specific experience coverage.
- Straight-line distance is a geographic screening signal only, never verified
  travel time.
- Unknown price is never treated as free; unknown fixed-duration activities
  remain unscheduled.
- Optional discovered candidates never become mandatory requirements.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping, Protocol, Sequence

from .contracts import (
    ActivityIntent,
    InterestMatchClassification,
    PlaceEvidence,
    PlanningDayIntent,
    PlanningSkeleton,
    TripPlanningBrief,
)
from .entity_resolution import _IDENTITY_HINT_TOLERANCE_KM, _identity_text
from .duration_resolution import duration_guidance, editable_visit
from .experience_semantics import (
    GENERAL_FAMILIES,
    evaluate_selection_match,
    member_interest_selections,
    selection_identity_key,
)
from .optimization import _distance_km
from .place_query import normalize_text, tokenize_normalized
from .providers import ProviderAuthError, ProviderError
from .security import ProtectedDataRegistry

# Public allowlisted retrieval categories (never derived from private free text).
PUBLIC_DISCOVERY_CATEGORIES: tuple[str, ...] = (
    "museum",
    "park",
    "restaurant",
    "gallery",
    "landmark",
    "neighborhood",
    "market",
    "cafe",
    "viewpoint",
    "tour",
    "architecture",
)

# Canonical public discovery category -> verified Geoapify Places v2 categories.
# Reference: https://apidocs.geoapify.com/docs/places/
PUBLIC_DISCOVERY_GEOAPIFY_MAP: Mapping[str, tuple[str, ...]] = {
    "museum": ("entertainment.museum",),
    "gallery": ("entertainment.culture.gallery", "entertainment.culture.arts_centre"),
    "landmark": ("tourism.sights", "tourism.attraction"),
    "architecture": ("building.historic", "heritage"),
    "neighborhood": ("heritage", "tourism.sights"),
    "tour": ("tourism.attraction",),
    "park": ("leisure.park", "natural"),
    "viewpoint": ("tourism.attraction.viewpoint",),
    "restaurant": ("catering.restaurant",),
    "cafe": ("catering.cafe",),
    "market": ("commercial.marketplace",),
}

# Thematic batches keep destination-level provider HTTP requests compact (at most 4
# thematic Places calls per run) while preserving category diversity and exclusions.
PUBLIC_DISCOVERY_THEMATIC_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("culture", ("museum", "gallery")),
    ("sights", ("landmark", "architecture", "neighborhood", "tour")),
    ("parks", ("park", "viewpoint")),
    ("food", ("restaurant", "cafe", "market")),
)

# Initial experimental weights (hypotheses, not empirically optimized).
DEFAULT_WEIGHTS: dict[str, float] = {
    "wp": 0.45,  # Preference relevance
    "wg": 0.25,  # Geographic convenience (straight-line screening)
    "wc": 0.20,  # Complementarity with existing planned activities
    "wf": 0.10,  # Known operational feasibility
}

DEFAULT_MMR_LAMBDA: float = 0.70


class CandidateRetriever(Protocol):
    """Injectable offline/provider retrieval seam aligned with GeoPlacesProvider."""

    def search_places(
        self,
        *,
        destination: str,
        categories: Sequence[str] = (),
        query: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 20,
    ) -> Sequence[PlaceEvidence]: ...


class _PlaceReaderDiscoveryAdapter:
    """Explicit adapter translating CandidateRetriever calls to local PlaceEvidenceReader."""

    def __init__(self, reader: Any) -> None:
        self._reader = reader

    def search_places(
        self,
        *,
        destination: str,
        categories: Sequence[str] = (),
        query: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 20,
    ) -> tuple[PlaceEvidence, ...]:
        del latitude, longitude, radius_m
        by_id: dict[str, PlaceEvidence] = {}
        if not categories:
            for p in self._reader.search_places(destination=destination, query=query, limit=limit):
                by_id.setdefault(p.place_id, p)
        else:
            for cat in categories:
                for p in self._reader.search_places(
                    destination=destination, query=query, category=cat, limit=limit
                ):
                    by_id.setdefault(p.place_id, p)
        return tuple(by_id.values())[:limit]


def adapt_place_reader_for_discovery(place_reader: Any) -> CandidateRetriever:
    """Wrap a local PlaceEvidenceReader in the CandidateRetriever contract."""
    return _PlaceReaderDiscoveryAdapter(place_reader)


def build_discovery_category_batches(
    categories: Sequence[str],
    avoided: set[str],
) -> tuple[tuple[str, ...], ...]:
    """Map non-avoided public discovery categories into compact Geoapify v2 category batches."""
    allowed_canonical = [
        cat.strip().casefold()
        for cat in categories
        if cat.strip() and cat.strip().casefold() not in avoided
    ]
    allowed_set = set(allowed_canonical)
    batches: list[tuple[str, ...]] = []
    consumed: set[str] = set()
    for _, members in PUBLIC_DISCOVERY_THEMATIC_GROUPS:
        geo_cats: list[str] = []
        for term in members:
            if term not in allowed_set:
                continue
            consumed.add(term)
            for gcat in PUBLIC_DISCOVERY_GEOAPIFY_MAP.get(term, (term,)):
                if gcat not in geo_cats:
                    geo_cats.append(gcat)
        if geo_cats:
            batches.append(tuple(geo_cats))
    for term in allowed_canonical:
        if term in consumed:
            continue
        mapped = PUBLIC_DISCOVERY_GEOAPIFY_MAP.get(term, (term,))
        if mapped:
            batches.append(tuple(dict.fromkeys(mapped)))
    return tuple(batches)


@dataclass(frozen=True)
class CandidateScoreBreakdown:
    """Explainable normalized component scores in [0.0, 1.0]."""

    preference: float
    geography: float
    complementarity: float
    feasibility: float
    total: float
    weights: Mapping[str, float]
    matched_interest_count: int
    unmet_interest_count: int
    broad_recall_only: bool
    anchor_distance_km: float | None
    distance_basis: str
    missing_inputs: tuple[str, ...] = ()
    potential_interest_match: bool = False
    soft_negative_conflict: bool = False


@dataclass(frozen=True)
class CandidateTrace:
    """Per-candidate progression record from retrieval to final retention."""

    place_id: str
    name: str
    stage: str  # retrieved | eligible | visible | selected | scheduled | retained | rejected
    rejection_reason: str | None = None
    merged_into: str | None = None
    geo_group: str | None = None
    score: CandidateScoreBreakdown | None = None


@dataclass(frozen=True)
class ProjectedCandidate:
    """Compact authorized candidate projection safe for future LLM semantic selection."""

    place_id: str
    public_name: str
    category: str | None
    descriptors: tuple[str, ...]
    geo_group: str
    anchor_distance_km: float | None
    distance_note: str
    matched_interest_count: int
    adds_unmet_interest: bool
    duration_min: int | None
    duration_type: str
    uncertainties: tuple[str, ...]
    score_total: float
    interest_match: str = "open_ended"
    explicit_preferred: bool = False


@dataclass(frozen=True)
class DiscoveryResult:
    """Complete deterministic output of candidate discovery and shortlisting."""

    destination: str
    ranking_strategy: str  # "R0" (relevance) | "R1" (mmr)
    required_anchor_ids: tuple[str, ...]
    retrieved_ids: tuple[str, ...]
    eligible_places: dict[str, PlaceEvidence]
    geo_groups: dict[str, str]
    ranked_ids: tuple[str, ...]
    scores: dict[str, CandidateScoreBreakdown]
    shortlist: tuple[ProjectedCandidate, ...]
    traces: tuple[CandidateTrace, ...]
    retrieval_calls: int = 0
    raw_candidate_count: int = 0
    provider_errors: tuple[dict[str, str], ...] = ()
    weights: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    mmr_lambda: float | None = None
    # Counterfactual count from strict relevance filtering of the identical eligible pool.
    strict_shortlist_count: int = 0

    @property
    def visible_ids(self) -> tuple[str, ...]:
        return tuple(c.place_id for c in self.shortlist)


def _brief_interest_selections(brief: TripPlanningBrief) -> tuple[dict[str, Any], ...]:
    """Collect deduplicated interest selections from submitted members or soft_preferences."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for profile in brief.member_preferences:
        if not profile.submitted:
            continue
        for sel in member_interest_selections(profile):
            key = selection_identity_key(sel)
            if key not in seen:
                seen.add(key)
                out.append(sel)
    if not out:
        for raw in brief.soft_preferences.interests:
            clean = raw.strip()
            if not clean:
                continue
            sel = {"kind": "general", "label": clean}
            key = selection_identity_key(sel)
            if key not in seen:
                seen.add(key)
                out.append(sel)
    return tuple(out)


def _avoided_terms(brief: TripPlanningBrief) -> set[str]:
    """Extract normalized avoided categories/tags from hard constraints."""
    raw_avoid: set[str] = set()
    for hc in brief.hard_constraints:
        if hc.kind == "avoid_tag":
            for tag in hc.params.get("tags", ()):
                t = str(tag).strip().casefold()
                if t:
                    raw_avoid.add(t)
    # Expand singular/plural and direct museum/gallery aliases conservatively
    expanded = set(raw_avoid)
    for term in list(raw_avoid):
        if term.endswith("s") and len(term) > 3:
            expanded.add(term[:-1])
        else:
            expanded.add(term + "s")
        for fam in GENERAL_FAMILIES:
            if term in fam and term in {"museum", "museums"}:
                expanded.update({"museum", "museums", "art museum"})
    return expanded


def _place_matches_exclusion(place: PlaceEvidence, avoided: set[str]) -> str | None:
    if not avoided:
        return None
    terms = {t.strip().casefold() for t in place.tags if t.strip()}
    if place.category:
        terms.add(place.category.strip().casefold())
    hit = sorted(terms & avoided)
    if hit:
        return f"explicit_exclusion:{hit[0]}"
    return None


def _known_budget_ceiling(brief: TripPlanningBrief) -> float | None:
    ceilings = [
        float(hc.params["max_total_per_person"])
        for hc in brief.hard_constraints
        if hc.kind == "budget_ceiling"
        and hc.params.get("max_total_per_person") is not None
    ]
    return min(ceilings) if ceilings else None


def _same_destination(place: PlaceEvidence, destination: str) -> bool:
    p_dest = _identity_text(place.destination)
    t_dest = _identity_text(destination)
    if not t_dest:
        return True
    if p_dest == t_dest:
        return True
    p_city = _identity_text(place.city or place.destination.split(",")[0])
    t_city = _identity_text(destination.split(",")[0])
    return bool(p_city and t_city and p_city == t_city)


def _valid_coordinates(place: PlaceEvidence) -> bool:
    return (
        place.latitude is not None
        and place.longitude is not None
        and -90.0 <= place.latitude <= 90.0
        and -180.0 <= place.longitude <= 180.0
    )


def _is_alias_duplicate(a: PlaceEvidence, b: PlaceEvidence) -> bool:
    """Conservative entity deduplication: matching normalized name/alias within 350m."""
    if not (_valid_coordinates(a) and _valid_coordinates(b)):
        return False
    dist = _distance_km(a, b)
    if dist is None or dist > _IDENTITY_HINT_TOLERANCE_KM:
        return False
    names_a = {_identity_text(n).removeprefix("the ") for n in (a.name, a.local_name, *a.aliases) if n}
    names_b = {_identity_text(n).removeprefix("the ") for n in (b.name, b.local_name, *b.aliases) if n}
    names_a.discard("")
    names_b.discard("")
    return bool(names_a & names_b)


def _metadata_richness(place: PlaceEvidence) -> tuple[int, str]:
    score = 0
    if place.address:
        score += 1
    if place.opens_hour is not None and place.closes_hour is not None:
        score += 1
    if place.price_per_person is not None:
        score += 1
    if place.duration_min is not None:
        score += 1
    score += min(3, len(place.tags))
    # Higher score wins; deterministic tie-break by place_id ascending
    return (-score, place.place_id)


def retrieve_candidates(
    *,
    brief: TripPlanningBrief,
    retriever: CandidateRetriever,
    required_anchors: Sequence[PlaceEvidence] = (),
    anchor_radius_m: int = 3500,
    per_query_limit: int = 15,
    categories: Sequence[str] = PUBLIC_DISCOVERY_CATEGORIES,
    errors_out: list[dict[str, str]] | None = None,
    stats_out: dict[str, int] | None = None,
) -> tuple[tuple[PlaceEvidence, ...], int]:
    """Retrieve public candidate places without exporting private preferences.

    - Uses the shared GeoPlacesProvider ``categories: Sequence[str]`` contract with
      verified Geoapify Places v2 thematic category batches.
    - In anchored mode, queries near each anchor with coordinates plus authorized
      destination-level public category batches.
    - In open-ended mode, queries authorized destination-level public category batches.
    - Degrades honestly on ProviderError (preserving partial candidates and recording
      technical errors; stops immediately on ProviderAuthError).
    - Never sends private member interests, member slots, or free-form user notes.
    """
    # Provider traffic is independent of member constraints. Even a missing
    # category in a query batch can reveal a private negative preference;
    # explicit exclusions are always enforced by the local eligibility filter.
    batches = build_discovery_category_batches(categories, set())
    combined_anchor_cats = tuple(dict.fromkeys(c for batch in batches for c in batch))
    by_id: dict[str, PlaceEvidence] = {}
    calls = 0
    raw_received = 0
    auth_failed = False

    def _safe_search(**kwargs: Any) -> Sequence[PlaceEvidence]:
        nonlocal calls, auth_failed
        if auth_failed:
            return ()
        calls += 1
        try:
            return retriever.search_places(**kwargs)
        except ProviderAuthError as exc:
            auth_failed = True
            if errors_out is not None:
                errors_out.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
            return ()
        except ProviderError as exc:
            if errors_out is not None:
                errors_out.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
            return ()

    for anchor in required_anchors:
        if auth_failed or not _valid_coordinates(anchor):
            continue
        found = _safe_search(
            destination=brief.destination,
            categories=combined_anchor_cats,
            latitude=anchor.latitude,
            longitude=anchor.longitude,
            radius_m=anchor_radius_m,
            limit=per_query_limit,
        )
        raw_received += len(found)
        for p in found:
            by_id.setdefault(p.place_id, p)

    for batch in batches:
        if auth_failed:
            break
        found = _safe_search(
            destination=brief.destination,
            categories=batch,
            limit=per_query_limit,
        )
        raw_received += len(found)
        for p in found:
            by_id.setdefault(p.place_id, p)

    if stats_out is not None:
        stats_out["raw_received"] = raw_received
    ordered = tuple(sorted(by_id.values(), key=lambda p: p.place_id))
    return ordered, calls


def filter_and_deduplicate_candidates(
    *,
    brief: TripPlanningBrief,
    raw_candidates: Sequence[PlaceEvidence],
    required_anchors: Sequence[PlaceEvidence] = (),
    evidence_store: Any = None,
    max_radius_km: float = 8.0,
    discarded_ids: Sequence[str] = (),
) -> tuple[dict[str, PlaceEvidence], list[CandidateTrace]]:
    """Verify identity, remove duplicates/aliases, enforce exclusions & radius."""
    avoided = _avoided_terms(brief)
    budget_limit = _known_budget_ceiling(brief)
    required_ids = {p.place_id for p in required_anchors}
    discarded = set(discarded_ids)
    discarded_places = [p for p in raw_candidates if p.place_id in discarded]
    anchor_coords = [p for p in required_anchors if _valid_coordinates(p)]
    traces: list[CandidateTrace] = []
    preliminary: list[PlaceEvidence] = []

    for place in sorted(raw_candidates, key=lambda p: p.place_id):
        if place.place_id in discarded or any(_is_alias_duplicate(place, p) for p in discarded_places):
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "discarded_candidate"))
            continue
        if place.place_id in required_ids:
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "already_required_anchor"))
            continue
        if not place.provenance.verified:
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "unverified_entity"))
            continue
        if evidence_store is not None and not evidence_store.is_place_eligible(place.place_id):
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "invalidated_entity"))
            continue
        if not _same_destination(place, brief.destination):
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "wrong_destination"))
            continue
        if not _valid_coordinates(place):
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "missing_coordinates"))
            continue
        if any(_is_alias_duplicate(place, anchor) for anchor in required_anchors):
            matched_anchor = next(a.place_id for a in required_anchors if _is_alias_duplicate(place, a))
            traces.append(CandidateTrace(
                place.place_id, place.name, "rejected", "duplicate_of_required_anchor", merged_into=matched_anchor
            ))
            continue
        excl_reason = _place_matches_exclusion(place, avoided)
        if excl_reason is not None:
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", excl_reason))
            continue
        if (
            budget_limit is not None
            and place.price_per_person is not None
            and place.price_per_person > budget_limit
        ):
            traces.append(CandidateTrace(place.place_id, place.name, "rejected", "exceeds_known_budget"))
            continue
        preliminary.append(place)

    # Conservative deduplication among optional candidates (prefer richer metadata, tie-break place_id).
    kept: list[PlaceEvidence] = []
    for place in sorted(preliminary, key=_metadata_richness):
        dup_of = next((existing for existing in kept if _is_alias_duplicate(place, existing)), None)
        if dup_of is not None:
            traces.append(CandidateTrace(
                place.place_id, place.name, "rejected", "duplicate_alias", merged_into=dup_of.place_id
            ))
            continue
        kept.append(place)

    # Radius filtering: against anchors (anchored mode) or median cluster center (open-ended mode).
    eligible: dict[str, PlaceEvidence] = {}
    if anchor_coords:
        for place in sorted(kept, key=lambda p: p.place_id):
            min_dist = min(_distance_km(place, a) for a in anchor_coords)
            if min_dist is not None and min_dist > max_radius_km:
                traces.append(CandidateTrace(
                    place.place_id, place.name, "rejected", f"outside_radius_km:{min_dist:.1f}"
                ))
            else:
                eligible[place.place_id] = place
                traces.append(CandidateTrace(place.place_id, place.name, "eligible"))
    else:
        # Open-ended mode: compute median coordinates to filter distant city outliers.
        if kept:
            lats = sorted(p.latitude for p in kept if p.latitude is not None)
            lons = sorted(p.longitude for p in kept if p.longitude is not None)
            med_lat = lats[len(lats) // 2]
            med_lon = lons[len(lons) // 2]
            centroid = PlaceEvidence(
                place_id="__centroid__", name="", destination=brief.destination,
                category=None, address=None, latitude=med_lat, longitude=med_lon,
                price_per_person=None, duration_min=None, opens_hour=None,
                closes_hour=None, opening_hours_text=None, is_meal_venue=False,
            )
            for place in sorted(kept, key=lambda p: p.place_id):
                dist = _distance_km(place, centroid)
                if dist is not None and dist > max_radius_km:
                    traces.append(CandidateTrace(
                        place.place_id, place.name, "rejected", f"outside_radius_km:{dist:.1f}"
                    ))
                else:
                    eligible[place.place_id] = place
                    traces.append(CandidateTrace(place.place_id, place.name, "eligible"))

    return eligible, traces


def assign_geographic_groups(
    eligible_places: Mapping[str, PlaceEvidence],
    required_anchors: Sequence[PlaceEvidence] = (),
    *,
    anchor_group_km: float = 2.5,
    cluster_radius_km: float = 2.0,
) -> dict[str, str]:
    """Assign lightweight proximity groups (anchor-centered or greedy clusters)."""
    groups: dict[str, str] = {}
    anchor_coords = [a for a in required_anchors if _valid_coordinates(a)]
    unassigned: list[PlaceEvidence] = []

    for pid in sorted(eligible_places):
        place = eligible_places[pid]
        if anchor_coords:
            nearest = min(anchor_coords, key=lambda a: (_distance_km(place, a) or 999.0, a.place_id))
            dist = _distance_km(place, nearest)
            if dist is not None and dist <= anchor_group_km:
                groups[pid] = f"near:{nearest.place_id}"
                continue
        unassigned.append(place)

    clusters: list[tuple[str, PlaceEvidence]] = []
    for place in unassigned:
        matched_cluster = None
        for cid, seed in clusters:
            dist = _distance_km(place, seed)
            if dist is not None and dist <= cluster_radius_km:
                matched_cluster = cid
                break
        if matched_cluster is None:
            matched_cluster = f"area:{len(clusters) + 1}"
            clusters.append((matched_cluster, place))
        groups[place.place_id] = matched_cluster

    return groups


def _covered_interest_keys(
    selections: Sequence[dict[str, Any]],
    existing_places: Sequence[PlaceEvidence],
    brief: TripPlanningBrief,
) -> set[tuple[str, str]]:
    """Identify interest keys already covered by required anchors or protected commitments."""
    covered: set[tuple[str, str]] = set()
    for sel in selections:
        key = selection_identity_key(sel)
        if any(evaluate_selection_match(sel, p).certified for p in existing_places):
            covered.add(key)
            continue
        for c in brief.protected_commitments:
            c_terms = {t.strip().casefold() for t in c.tags if t.strip()}
            if sel["label"].strip().casefold() in c_terms:
                covered.add(key)
                break
    return covered


def _simple_terms(text: str) -> set[str]:
    """Local recall only: normalize phrase and simple plural variants."""
    normalized = normalize_text(text)
    terms = {normalized, *tokenize_normalized(normalized)}
    terms |= {term[:-1] for term in terms if term.endswith("s") and len(term) > 3}
    return terms - {""}


_NEGATIVE_MARKERS = frozenset({"no", "not", "avoid", "without", "dislike", "exclude", "except"})


def _negative_custom_terms(selection: Mapping[str, Any]) -> set[str]:
    """Recognize direct negative category terms as ranking hints, not hard constraints.

    Preserve arbitrary/ambiguous custom text as soft text. Never turn negation
    into verified positive coverage or manufacture a hard exclusion from it.
    """
    if selection.get("kind") != "custom":
        return set()
    tokens = tokenize_normalized(normalize_text(str(selection.get("label", ""))))
    negative = next((i for i, token in enumerate(tokens) if token in _NEGATIVE_MARKERS), None)
    if negative is None:
        return set()
    following = tokens[negative+1:]
    boundary = next((i for i, token in enumerate(following) if token in {"but", "however"}), len(following))
    terms = _simple_terms(" ".join(following[:boundary]))
    categories = set(PUBLIC_DISCOVERY_CATEGORIES) | {term for family in GENERAL_FAMILIES for term in family}
    categories |= {"club", "nightclub", "bar", "shopping"}
    hits = terms & categories
    if hits & {"club", "nightclub"}:
        hits |= {"club", "nightclub", "nightclubs"}
    return hits


def _potential_custom_match(selection: Mapping[str, Any], place: PlaceEvidence) -> bool:
    """Recognize compound/variant category hints without certifying the phrase.

    The existing strict matcher remains the only source of certified coverage.
    Never turn apparent negation in custom text into a positive recall hint.
    """
    if selection.get("kind") != "custom":
        return False
    wanted = _simple_terms(str(selection.get("label", "")))
    if wanted & _NEGATIVE_MARKERS:
        return False
    descriptors: set[str] = set()
    for term in (*place.tags, place.category or ""):
        descriptors.update(_simple_terms(term))
    return any(
        wanted.intersection(family) and descriptors.intersection(family)
        for family in GENERAL_FAMILIES
    )


def score_candidates(
    *,
    brief: TripPlanningBrief,
    eligible_places: Mapping[str, PlaceEvidence],
    required_anchors: Sequence[PlaceEvidence] = (),
    geo_groups: Mapping[str, str] = (),
    max_radius_km: float = 8.0,
    weights: Mapping[str, float] | None = None,
) -> dict[str, CandidateScoreBreakdown]:
    """Compute explainable normalized P/G/C/F scores for every eligible candidate."""
    w = dict(DEFAULT_WEIGHTS if weights is None else weights)
    selections = _brief_interest_selections(brief)
    covered_keys = _covered_interest_keys(selections, required_anchors, brief)
    anchor_coords = [a for a in required_anchors if _valid_coordinates(a)]

    # Open-ended centroid for geographic convenience when no anchors exist
    centroid = None
    if not anchor_coords and eligible_places:
        group_counts: dict[str, int] = {}
        for g in geo_groups.values():
            group_counts[g] = group_counts.get(g, 0) + 1
        main_group = max(sorted(group_counts), key=lambda g: group_counts[g]) if group_counts else None
        ref_places = [
            p for pid, p in eligible_places.items()
            if main_group is None or geo_groups.get(pid) == main_group
        ]
        lats = sorted(p.latitude for p in ref_places if p.latitude is not None)
        lons = sorted(p.longitude for p in ref_places if p.longitude is not None)
        if lats and lons:
            centroid = PlaceEvidence(
                place_id="__main_area__", name="", destination=brief.destination,
                category=None, address=None, latitude=lats[len(lats) // 2], longitude=lons[len(lons) // 2],
                price_per_person=None, duration_min=None, opens_hour=None,
                closes_hour=None, opening_hours_text=None, is_meal_venue=False,
            )

    scores: dict[str, CandidateScoreBreakdown] = {}
    for pid in sorted(eligible_places):
        place = eligible_places[pid]
        missing: list[str] = list(place.unknown_fields)

        # P — Preference relevance (never certifies BROAD_RECALL_ONLY)
        matched_count = 0
        unmet_count = 0
        broad_only = False
        potential_match = False
        soft_negative_conflict = False
        if selections:
            raw_sum = 0.0
            for sel in selections:
                # Explicit negative custom text is never a verified positive
                # match. Direct category terms can suppress optional ranking.
                if sel.get("kind") == "custom" and _simple_terms(sel["label"]) & _NEGATIVE_MARKERS:
                    negative_terms = _negative_custom_terms(sel)
                    descriptors = set().union(*(_simple_terms(t) for t in (*place.tags, place.category or "")))
                    soft_negative_conflict |= bool(negative_terms & descriptors)
                    continue
                res = evaluate_selection_match(sel, place)
                if res.certified:
                    matched_count += 1
                    raw_sum += res.score / 100.0
                    if selection_identity_key(sel) not in covered_keys:
                        unmet_count += 1
                elif res.classification is InterestMatchClassification.BROAD_RECALL_ONLY:
                    broad_only = True
                elif _potential_custom_match(sel, place):
                    potential_match = True
            p_score = min(1.0, raw_sum / max(1, min(len(selections), 2)))
        else:
            p_score = 0.5  # Neutral when no preferences specified
            missing.append("member_preferences")

        # G — Geographic convenience (straight-line screening only)
        if anchor_coords:
            dist_km = min(_distance_km(place, a) for a in anchor_coords)
            basis = "straight_line_to_nearest_anchor"
        elif centroid is not None:
            dist_km = _distance_km(place, centroid)
            basis = "straight_line_to_primary_area"
        else:
            dist_km = None
            basis = "coordinates_unavailable"
        g_score = max(0.0, 1.0 - min(1.0, (dist_km or 0.0) / max(0.5, max_radius_km))) if dist_km is not None else 0.5

        # C — Complementarity with existing planned activities
        if selections:
            unmet_total = max(1, len(selections) - len(covered_keys))
            if unmet_count > 0:
                c_score = min(1.0, unmet_count / min(unmet_total, 2))
            elif matched_count > 0 and len(covered_keys) == len(selections):
                c_score = 0.25  # All interests already covered; minor variety value
            else:
                c_score = 0.0
        else:
            anchor_cats = {a.category.casefold() for a in required_anchors if a.category}
            c_score = 1.0 if (place.category and place.category.casefold() not in anchor_cats) else 0.3

        # F — Known operational feasibility (unknown price is never free; unknown fixed duration penalized)
        f_score = 0.5
        if place.opens_hour is not None and place.closes_hour is not None:
            f_score += 0.20
        if place.price_per_person is not None:
            f_score += 0.15
        if place.duration_min is not None:
            f_score += 0.15
        elif getattr(place, "duration_type", "unknown") == "fixed":
            f_score -= 0.35
            missing.append("fixed_duration_unknown")
        elif getattr(place, "duration_type", "unknown") == "self_paced":
            f_score += 0.10
        f_score = max(0.0, min(1.0, f_score))

        total = round(
            w["wp"] * p_score + w["wg"] * g_score + w["wc"] * c_score + w["wf"] * f_score,
            4,
        )
        scores[pid] = CandidateScoreBreakdown(
            preference=round(p_score, 4),
            geography=round(g_score, 4),
            complementarity=round(c_score, 4),
            feasibility=round(f_score, 4),
            total=total,
            weights=w,
            matched_interest_count=matched_count,
            unmet_interest_count=unmet_count,
            broad_recall_only=broad_only and matched_count == 0,
            anchor_distance_km=round(dist_km, 2) if dist_km is not None else None,
            distance_basis=basis,
            missing_inputs=tuple(dict.fromkeys(missing)),
            potential_interest_match=(broad_only or potential_match) and matched_count == 0,
            soft_negative_conflict=soft_negative_conflict,
        )

    return scores


def _descriptor_set(place: PlaceEvidence) -> set[str]:
    terms = {t.strip().casefold() for t in place.tags if t.strip()}
    if place.category:
        terms.add(place.category.strip().casefold())
    return terms


def jaccard_similarity(a: PlaceEvidence, b: PlaceEvidence) -> float:
    sa, sb = _descriptor_set(a), _descriptor_set(b)
    if not sa and not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def rank_candidates(
    *,
    eligible_places: Mapping[str, PlaceEvidence],
    scores: Mapping[str, CandidateScoreBreakdown],
    strategy: str = "R0",
    mmr_lambda: float = DEFAULT_MMR_LAMBDA,
    min_preference_score: float = 0.01,
    has_user_interests: bool = True,
) -> tuple[tuple[str, ...], list[tuple[str, str]]]:
    """Rank eligible candidates using R0 (relevance) or R1 (MMR diversity reranking).

    Returns ``(ranked_ids, filtered_out)`` where ``filtered_out`` records candidates
    dropped for zero preference relevance (supporting empty negative controls).
    """
    filtered_out: list[tuple[str, str]] = []
    pool_ids: list[str] = []
    for pid in sorted(eligible_places):
        sc = scores[pid]
        if sc.soft_negative_conflict:
            filtered_out.append((pid, "soft_negative_preference"))
            continue
        if has_user_interests and sc.preference < min_preference_score:
            reason = "broad_recall_only_no_verified_match" if sc.broad_recall_only else "below_relevance_threshold"
            filtered_out.append((pid, reason))
            continue
        pool_ids.append(pid)

    if not pool_ids:
        return (), filtered_out

    if strategy.upper() == "R0":
        ordered = tuple(sorted(pool_ids, key=lambda pid: (-scores[pid].total, pid)))
        return ordered, filtered_out

    if strategy.upper() == "R1":
        remaining = list(sorted(pool_ids))
        selected: list[str] = []
        while remaining:
            best_pid = None
            best_val = float("-inf")
            for pid in remaining:
                rel = scores[pid].total
                max_sim = (
                    max(jaccard_similarity(eligible_places[pid], eligible_places[s]) for s in selected)
                    if selected else 0.0
                )
                mmr_val = round(mmr_lambda * rel - (1.0 - mmr_lambda) * max_sim, 6)
                if mmr_val > best_val or (mmr_val == best_val and (best_pid is None or pid < best_pid)):
                    best_val = mmr_val
                    best_pid = pid
            assert best_pid is not None
            selected.append(best_pid)
            remaining.remove(best_pid)
        return tuple(selected), filtered_out

    raise ValueError(f"Unsupported ranking strategy: {strategy!r}")


def project_compact_shortlist(
    *,
    ranked_ids: Sequence[str],
    eligible_places: Mapping[str, PlaceEvidence],
    scores: Mapping[str, CandidateScoreBreakdown],
    geo_groups: Mapping[str, str],
    protected_registry: ProtectedDataRegistry | None = None,
    max_visible: int = 12,
    has_user_interests: bool = True,
    preferred_place_ids: Sequence[str] = (),
) -> tuple[ProjectedCandidate, ...]:
    """Build compact, privacy-safe shortlist suitable for semantic selection (8-14 or fewer)."""
    out: list[ProjectedCandidate] = []
    for pid in ranked_ids[: max(0, max_visible)]:
        place = eligible_places[pid]
        sc = scores[pid]
        public_name = (
            protected_registry.redact_public_entity_name(place.name)
            if protected_registry is not None
            else place.name
        )
        uncertainties = list(place.unknown_fields)
        if getattr(place, "duration_type", "unknown") == "fixed" and place.duration_min is None:
            uncertainties.append("fixed_duration_unknown")
        if sc.anchor_distance_km is not None:
            uncertainties.append("straight_line_distance_only")
        out.append(
            ProjectedCandidate(
                place_id=pid,
                public_name=public_name,
                category=place.category,
                descriptors=tuple(place.tags[:6]),
                geo_group=geo_groups.get(pid, "area:1"),
                anchor_distance_km=sc.anchor_distance_km,
                distance_note=sc.distance_basis,
                matched_interest_count=sc.matched_interest_count,
                adds_unmet_interest=sc.unmet_interest_count > 0,
                duration_min=place.duration_min,
                duration_type=getattr(place, "duration_type", "unknown"),
                uncertainties=tuple(dict.fromkeys(uncertainties)),
                score_total=sc.total,
                interest_match=(
                    "open_ended" if not has_user_interests else
                    "verified_match" if sc.matched_interest_count else
                    "potential_match" if sc.potential_interest_match else "neutral_fallback"
                ),
                explicit_preferred=pid in preferred_place_ids,
            )
        )
    return tuple(out)


def validate_selected_candidate_ids(
    chosen_ids: Sequence[str],
    shortlist: Sequence[ProjectedCandidate],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Allowlist check: accept ONLY eligible place_ids from the current shortlist."""
    allowed = {c.place_id for c in shortlist}
    accepted: list[str] = []
    rejected: list[str] = []
    for pid in dict.fromkeys(chosen_ids):
        if pid in allowed:
            accepted.append(pid)
        else:
            rejected.append(pid)
    return tuple(accepted), tuple(rejected)


def format_compact_discovery_context(
    *,
    brief: TripPlanningBrief,
    discovery: DiscoveryResult,
    required_anchors: Sequence[PlaceEvidence] = (),
    protected_registry: ProtectedDataRegistry | None = None,
    registered_shortlist_ids: Sequence[str] | None = None,
    public_planning_interests: Sequence[str] = (),
    neutral_exposure: bool = False,
) -> dict[str, Any]:
    """Build a compact, privacy-safe model context dict for semantic selection.

    Excludes raw provider payloads, full evidence histories, private member
    attribution, private constraint values, and private free-text constraints.
    Only explicitly authorized ``public_planning_interests`` and everyone-visible
    ``avoid_tags`` are projected to the model; private exclusions remain enforced
    locally during candidate filtering. When ``neutral_exposure`` is True, omits
    preference-dependent score and match-count fields so counterfactual preference
    comparisons receive an identical ordered candidate projection.
    """
    def _pub_name(name: str) -> str:
        return (
            protected_registry.redact_public_entity_name(name)
            if protected_registry is not None else name
        )

    def _redact_text(text: str) -> str:
        return protected_registry.redact(text) if protected_registry is not None else text

    anchors_out = [
        {
            "place_id": a.place_id,
            "name": _pub_name(a.name),
            "category": a.category,
            "duration_min": a.duration_min,
            "duration_type": getattr(a, "duration_type", "unknown"),
            "duration_guidance": duration_guidance(a),
            "uncertainties": list(a.unknown_fields),
        }
        for a in required_anchors
    ]
    commitments_out = [
        {
            "day_date": c.day_date.isoformat(),
            "start_hour": c.start_hour,
            "duration_min": c.duration_min,
            "title": _redact_text(c.title),
            "protection": c.protection,
        }
        for c in brief.protected_commitments
    ]
    allowed_shortlist_set = set(registered_shortlist_ids) if registered_shortlist_ids is not None else None
    shortlist_out: list[dict[str, Any]] = []
    for c in discovery.shortlist:
        if allowed_shortlist_set is not None and c.place_id not in allowed_shortlist_set:
            continue
        safe_descriptors = [
            _pub_name(d) for d in c.descriptors
            if not (protected_registry is not None and "[private]" in _pub_name(d))
        ]
        row: dict[str, Any] = {
            "place_id": c.place_id,
            "name": _pub_name(c.public_name),
            "category": c.category,
            "descriptors": safe_descriptors,
            "geo_group": c.geo_group,
            "anchor_distance_km": c.anchor_distance_km,
            "duration_min": c.duration_min,
            "duration_type": c.duration_type,
            "duration_guidance": duration_guidance(discovery.eligible_places.get(c.place_id)),
            "uncertainties": list(c.uncertainties),
        }
        if not neutral_exposure:
            row["adds_unmet_interest"] = c.adds_unmet_interest
            row["matched_interest_count"] = c.matched_interest_count
            row["interest_match"] = c.interest_match
            if c.explicit_preferred:
                row["explicit_preferred"] = True
        shortlist_out.append(row)

    # Privacy-safe preference summary: ONLY explicitly authorized public topics,
    # anonymized pace, and everyone-visible avoid_tags (never private constraints or member attribution).
    authorized_interests: list[str] = []
    for raw in public_planning_interests:
        clean = str(raw).strip()
        if not clean:
            continue
        sanitized = _pub_name(clean)
        if "[private]" in sanitized or sanitized != clean:
            continue
        if sanitized not in authorized_interests:
            authorized_interests.append(sanitized)

    pace_styles = sorted({
        (p.travel_style or "").strip().casefold()
        for p in brief.member_preferences if p.submitted and p.travel_style
    } | {s.strip().casefold() for s in brief.soft_preferences.travel_styles if s.strip()})

    public_avoid_tags = sorted({
        _redact_text(str(tag).strip().casefold())
        for hc in brief.hard_constraints
        if hc.kind == "avoid_tag" and hc.visibility == "everyone"
        for tag in hc.params.get("tags", ())
        if str(tag).strip() and "[private]" not in _redact_text(str(tag).strip())
    })

    return {
        "destination": brief.destination,
        "planned_dates": [d.isoformat() for d in brief.planned_dates],
        "currency": brief.currency,
        "participant_count": brief.participant_count,
        "authorized_interests": authorized_interests,
        "pace": pace_styles or ["balanced"],
        "avoid_tags": public_avoid_tags,
        "required_anchors": anchors_out,
        "protected_commitments": commitments_out,
        "optional_shortlist": shortlist_out,
        "shortlist_count": len(shortlist_out),
    }


def register_discovery_shortlist_in_workspace(
    *,
    workspace: Any,
    discovery: DiscoveryResult,
    required_anchors: Sequence[PlaceEvidence] = (),
) -> tuple[str, ...]:
    """Register eligible shortlisted places in workspace as soft 'shortlisted' candidates.

    Never promotes optional candidates to 'selected', never adds them to
    ``workspace.entity_matches``, and never reactivates previously 'discarded' places.
    """
    required_ids = {a.place_id for a in required_anchors}
    approved_ids: list[str] = []
    for cand in discovery.shortlist:
        pid = cand.place_id
        if pid in required_ids:
            continue
        if workspace.candidate_decisions.get(pid) == "discarded":
            continue
        if not workspace.evidence_store.is_place_eligible(pid):
            continue
        place = discovery.eligible_places.get(pid)
        if place is None or not place.provenance.verified:
            continue
        workspace.evidence_by_place_id[pid] = place
        workspace.evidence_store.register_place_source(place)
        if workspace.candidate_decisions.get(pid) != "selected":
            workspace.candidate_decisions[pid] = "shortlisted"
        approved_ids.append(pid)
    workspace.discovery_shortlist_ids = frozenset(approved_ids)
    return tuple(approved_ids)


def discover_and_shortlist(
    *,
    brief: TripPlanningBrief,
    retriever: CandidateRetriever,
    required_anchors: Sequence[PlaceEvidence] = (),
    evidence_store: Any = None,
    protected_registry: ProtectedDataRegistry | None = None,
    strategy: str = "R0",
    mmr_lambda: float = DEFAULT_MMR_LAMBDA,
    anchor_radius_m: int = 3500,
    max_radius_km: float = 8.0,
    max_visible: int = 12,
    weights: Mapping[str, float] | None = None,
    preferred_places: Sequence[PlaceEvidence] = (),
    discarded_ids: Sequence[str] = (),
) -> DiscoveryResult:
    """End-to-end deterministic candidate discovery and preference-aware shortlisting."""
    provider_errors: list[dict[str, str]] = []
    retrieval_stats: dict[str, int] = {}
    raw_candidates, retrieval_calls = retrieve_candidates(
        brief=brief,
        retriever=retriever,
        required_anchors=required_anchors,
        anchor_radius_m=anchor_radius_m,
        errors_out=provider_errors,
        stats_out=retrieval_stats,
    )
    # Explicit preferred places enter the same verification and hard-filter path.
    by_id = {p.place_id: p for p in raw_candidates}
    for p in preferred_places:
        existing = by_id.get(p.place_id)
        # Prefer richer compatible facts over a sparse exact-geocode record.
        # Never merge across incompatible identities/coordinates.
        if (existing is None or not existing.provenance.verified
                or not _is_alias_duplicate(existing, p)
                or _metadata_richness(p) < _metadata_richness(existing)):
            by_id[p.place_id] = p
    raw_candidates = tuple(by_id.values())
    eligible, traces = filter_and_deduplicate_candidates(
        brief=brief,
        raw_candidates=raw_candidates,
        required_anchors=required_anchors,
        evidence_store=evidence_store,
        max_radius_km=max_radius_km,
        discarded_ids=discarded_ids,
    )
    geo_groups = assign_geographic_groups(eligible, required_anchors)
    scores = score_candidates(
        brief=brief,
        eligible_places=eligible,
        required_anchors=required_anchors,
        geo_groups=geo_groups,
        max_radius_km=max_radius_km,
        weights=weights,
    )
    selections = _brief_interest_selections(brief)
    ranked_ids, low_rel = rank_candidates(
        eligible_places=eligible,
        scores=scores,
        strategy=strategy,
        mmr_lambda=mmr_lambda,
        has_user_interests=bool(selections),
    )
    strict_shortlist_count = min(len(ranked_ids), max(0, max_visible))
    # Optional, explicitly identified preferred places rank ahead of generic
    # matches but still must pass every eligibility filter and remain optional.
    preferred_ids = {p.place_id for p in preferred_places}
    preferred_eligible = tuple(sorted(pid for pid, place in eligible.items() if not scores[pid].soft_negative_conflict
                                      and (pid in preferred_ids or any(
                                          p.provenance.verified and _is_alias_duplicate(place, p) for p in preferred_places))))
    ranked_ids = tuple(dict.fromkeys((*preferred_eligible, *ranked_ids)))
    # When useful matching cannot populate even a basic itinerary, keep a small
    # pool of geographically appropriate alternatives. An already-covered
    # anchored trip does not acquire unrelated optional activities solely to
    # fill an arbitrary quota. Unknown fixed duration is not schedulable.
    def usable(pid: str) -> bool:
        p = eligible[pid]
        return editable_visit(p) or (type(p.duration_min) is int and p.duration_min > 0)
    uncovered = max(0, len(brief.planned_dates) - len(required_anchors) - len(brief.protected_commitments))
    target = min(max(0, max_visible), 2 * uncovered, 6)
    usable_matches = sum(usable(pid) for pid in ranked_ids[:max_visible])
    shortage = max(0, target - usable_matches)
    if selections and shortage:
        alternatives = sorted(
            (pid for pid, _ in low_rel if pid not in ranked_ids and usable(pid)
             and not scores[pid].soft_negative_conflict),
            key=lambda pid: (
                not scores[pid].potential_interest_match,
                -scores[pid].feasibility, not bool(eligible[pid].opening_hours_text),
                -scores[pid].geography, pid,
            ),
        )
        # Reserve space for the fallback if an unusable verified candidate
        # already occupies the visible cap, but never discard usable matches.
        keep = list(ranked_ids[:max_visible])
        for pid in alternatives[:shortage]:
            if len(keep) >= max_visible:
                index = next((i for i in range(len(keep)-1, -1, -1) if not usable(keep[i])), None)
                if index is None:
                    break
                keep.pop(index)
            keep.append(pid)
        ranked_ids = tuple(dict.fromkeys((*keep, *ranked_ids)))
    low_rel_map = {pid: reason for pid, reason in low_rel if pid not in ranked_ids}
    shortlist = project_compact_shortlist(
        ranked_ids=ranked_ids,
        eligible_places=eligible,
        scores=scores,
        geo_groups=geo_groups,
        protected_registry=protected_registry,
        max_visible=max_visible,
        has_user_interests=bool(selections),
        preferred_place_ids=preferred_eligible,
    )
    visible_set = {c.place_id for c in shortlist}

    updated_traces: list[CandidateTrace] = []
    for tr in traces:
        if tr.stage == "rejected":
            updated_traces.append(tr)
        elif tr.place_id in low_rel_map:
            updated_traces.append(CandidateTrace(
                tr.place_id, tr.name, "rejected", low_rel_map[tr.place_id],
                geo_group=geo_groups.get(tr.place_id), score=scores.get(tr.place_id),
            ))
        elif tr.place_id in visible_set:
            updated_traces.append(CandidateTrace(
                tr.place_id, tr.name, "visible",
                geo_group=geo_groups.get(tr.place_id), score=scores.get(tr.place_id),
            ))
        else:
            updated_traces.append(CandidateTrace(
                tr.place_id, tr.name, "eligible", "outside_top_k_shortlist",
                geo_group=geo_groups.get(tr.place_id), score=scores.get(tr.place_id),
            ))

    return DiscoveryResult(
        destination=brief.destination,
        ranking_strategy=strategy.upper(),
        required_anchor_ids=tuple(a.place_id for a in required_anchors),
        retrieved_ids=tuple(p.place_id for p in raw_candidates),
        eligible_places=eligible,
        geo_groups=geo_groups,
        ranked_ids=ranked_ids,
        scores=scores,
        shortlist=shortlist,
        traces=tuple(updated_traces),
        retrieval_calls=retrieval_calls,
        raw_candidate_count=retrieval_stats.get("raw_received", len(raw_candidates)),
        provider_errors=tuple(provider_errors),
        weights=dict(DEFAULT_WEIGHTS if weights is None else weights),
        mmr_lambda=mmr_lambda if strategy.upper() == "R1" else None,
        strict_shortlist_count=strict_shortlist_count,
    )


def max_primary_activities_per_day(brief: TripPlanningBrief) -> int:
    """Infer daily primary activity cap from submitted pace preference (default 3)."""
    styles = [
        (p.travel_style or "").strip().casefold()
        for p in brief.member_preferences
        if p.submitted and p.travel_style
    ]
    if not styles:
        styles = [s.strip().casefold() for s in brief.soft_preferences.travel_styles if s.strip()]
    if "relaxed" in styles:
        return 2
    if styles and all(s == "full schedule" for s in styles):
        return 4
    return 3


def deterministic_select_optional_candidates(
    *,
    brief: TripPlanningBrief,
    discovery: DiscoveryResult,
    required_anchors: Sequence[PlaceEvidence] = (),
    existing_draft: Any = None,
    max_per_day_override: int | None = None,
    default_self_paced_min: int = 90,
) -> tuple[dict[date, list[tuple[str, ActivityIntent]]], tuple[str, ...]]:
    """Deterministic baseline selector (Arm B) respecting pace caps and duration safety.

    - Preserves existing anchor dates and durations from ``existing_draft`` when supplied.
    - Otherwise assigns required anchors across planned dates.
    - Fills remaining daily capacity (capped by pace or ``max_per_day_override``)
      from ``discovery.shortlist`` in ranked order, skipping fixed-duration-unknown
      places for scheduling (while still allowing them to be logged).
    - Returns ``(day_intents, selected_optional_ids)``.
    """
    dates = brief.planned_dates
    if not dates:
        return {}, ()

    cap = max_per_day_override if max_per_day_override is not None else max_primary_activities_per_day(brief)
    day_counts: dict[date, int] = {
        d: sum(1 for c in brief.protected_commitments if c.day_date == d)
        for d in dates
    }
    day_intents: dict[date, list[tuple[str, ActivityIntent]]] = {d: [] for d in dates}

    existing_anchor_info: dict[str, tuple[date, int | None, str | None]] = {}
    if existing_draft is not None:
        for d_obj in existing_draft.days:
            for act in d_obj.activities:
                existing_anchor_info[act.place_id] = (
                    d_obj.day_date, act.duration_min, act.duration_uncertainty
                )

    # 1. Place required anchors across days (preserving existing draft day & duration if present)
    for idx, anchor in enumerate(required_anchors):
        prior = existing_anchor_info.get(anchor.place_id)
        d = prior[0] if (prior is not None and prior[0] in day_intents) else dates[idx % len(dates)]
        if anchor.duration_min is not None:
            est = None
        elif getattr(anchor, "duration_type", "unknown") == "fixed":
            est = None
        elif prior is not None and prior[1] is not None:
            est = prior[1]
        else:
            est = default_self_paced_min
        unc = (prior[2] if (prior is not None and prior[2] in {"low", "medium", "high"}) else "medium")
        day_intents[d].append((
            anchor.place_id,
            ActivityIntent(
                place_id=anchor.place_id,
                purpose="Required trip anchor",
                priority=3,
                estimated_duration_min=est,
                uncertainty=unc,
            ),
        ))
        day_counts[d] += 1

    # 2. Select optional candidates from shortlist up to daily pace cap
    selected_optional: list[str] = []
    for cand in discovery.shortlist:
        place = discovery.eligible_places[cand.place_id]
        # Prefer day with fewest activities (and matching anchor geo_group if anchored)
        eligible_days = [d for d in dates if day_counts[d] < cap]
        if not eligible_days:
            break
        # Group-aware day choice: if candidate is near an anchor already placed on day d, prefer d
        preferred_day = None
        if cand.geo_group.startswith("near:"):
            anchor_id = cand.geo_group.removeprefix("near:")
            for d in eligible_days:
                if any(pid == anchor_id for pid, _ in day_intents[d]):
                    preferred_day = d
                    break
        target_day = preferred_day or min(eligible_days, key=lambda d: (day_counts[d], d))

        if place.duration_min is not None:
            est = None
        elif getattr(place, "duration_type", "unknown") == "fixed":
            # Never fabricate duration for unknown fixed-duration activity
            est = None
        else:
            est = default_self_paced_min

        day_intents[target_day].append((
            cand.place_id,
            ActivityIntent(
                place_id=cand.place_id,
                purpose=f"Optional {place.category or 'experience'} recommendation",
                priority=1,
                estimated_duration_min=est,
                uncertainty="medium",
            ),
        ))
        day_counts[target_day] += 1
        selected_optional.append(cand.place_id)

    return day_intents, tuple(selected_optional)


@dataclass(frozen=True)
class ScheduledDiscoveryResult:
    """Result of the PA-05G.2.1 offline scheduling adapter."""

    draft: Any  # DraftItinerary | None
    validation: Any  # ValidationReport
    optimization_status: str
    candidate_quality_decision: tuple[bool, str] | None
    selected_optional_ids: tuple[str, ...]
    scheduled_optional_ids: tuple[str, ...]
    retained_optional_ids: tuple[str, ...]
    dropped_optional_reasons: dict[str, str]
    rejected_unapproved_ids: tuple[str, ...]
    before_validation_errors: tuple[str, ...] = ()
    after_validation_errors: tuple[str, ...] = ()


def schedule_discovered_selection(
    *,
    workspace: Any,
    brief: TripPlanningBrief,
    discovery: DiscoveryResult,
    required_anchors: Sequence[PlaceEvidence],
    day_intents: Mapping[date, Sequence[tuple[str, ActivityIntent]]],
    selected_optional_ids: Sequence[str],
    existing_draft: Any = None,
) -> ScheduledDiscoveryResult:
    """Offline evaluation adapter integrating discovered optional candidates with existing optimizer & validator.

    Scope boundary: this helper is intentionally scoped to offline evaluation and
    controlled regression verification (PA-05G.2.1). It does NOT replace
    ``DraftProgression``; future production semantic-selection integration
    (PA-05G.2.2+) must execute through the established ``DraftProgression``
    lifecycle and commit fence.

    Invariants:
    - Enforces shortlist allowlist: unapproved IDs are rejected before touching workspace.
    - Limits optimizer place inputs to the authorized allowlist for this operation
      (required anchors, approved optional candidates, and applicable existing draft
      activities), excluding unrelated, discarded, or invalidated workspace places.
    - Required anchors are marked 'selected'; optional candidates are marked 'shortlisted'
      (NEVER 'selected', NEVER added to ``workspace.entity_matches``).
    - When optional selection is empty and ``existing_draft`` remains valid under the
      current authorized state, preserves ``existing_draft`` without rebuilding it.
    - A rejected unsafe candidate is NEVER installed or returned as a usable draft.
    """
    from dataclasses import replace as dc_replace
    from . import candidate_quality
    from .optimization import OptimizationProblem, optimize_itinerary
    from .validator import validate_draft_itinerary

    raw_approved_optional, unapproved = validate_selected_candidate_ids(
        selected_optional_ids, discovery.shortlist
    )
    # Exclude previously discarded optional candidates BEFORE registration or decision mutation.
    discarded_optional = tuple(
        pid for pid in raw_approved_optional
        if workspace.candidate_decisions.get(pid) == "discarded"
    )
    approved_optional = tuple(
        pid for pid in raw_approved_optional
        if workspace.candidate_decisions.get(pid) != "discarded"
    )
    unapproved = tuple(dict.fromkeys((*unapproved, *discarded_optional)))
    approved_set = set(approved_optional)
    required_ids = {a.place_id for a in required_anchors}
    existing_ids = (
        {a.place_id for d in existing_draft.days for a in d.activities}
        if existing_draft is not None else set()
    )
    prior_skeleton = workspace.planning_skeleton
    prior_decisions = dict(workspace.candidate_decisions)
    prior_places_snapshot = dict(workspace.evidence_by_place_id)

    # Register required anchors and approved optional places in workspace evidence
    for place in required_anchors:
        workspace.evidence_by_place_id[place.place_id] = place
        workspace.evidence_store.register_place_source(place)
        workspace.candidate_decisions[place.place_id] = "selected"

    for pid in approved_optional:
        place = discovery.eligible_places[pid]
        workspace.evidence_by_place_id[pid] = place
        workspace.evidence_store.register_place_source(place)
        # Optional candidates use soft 'shortlisted' status — never mandatory 'selected'.
        if workspace.candidate_decisions.get(pid) != "selected":
            workspace.candidate_decisions[pid] = "shortlisted"

    # Strict scheduling allowlist: only required anchors, approved optionals, and
    # applicable existing draft activities (excluding discarded/invalidated places).
    allowed_ids = {
        pid for pid in (required_ids | approved_set | existing_ids)
        if pid in workspace.evidence_by_place_id
        and workspace.candidate_decisions.get(pid) != "discarded"
        and workspace.evidence_store.is_place_eligible(pid)
    }
    allowed_places = {pid: workspace.evidence_by_place_id[pid] for pid in allowed_ids}
    allowed_decisions = {
        pid: workspace.candidate_decisions[pid]
        for pid in allowed_ids if pid in workspace.candidate_decisions
    }
    allowed_routes = {
        rid: r for rid, r in workspace.route_evidence_by_id.items()
        if r.origin_place_id in allowed_ids and r.destination_place_id in allowed_ids
    }

    def _validate_restored_existing(d_obj: Any):
        restored_ids = {
            pid for pid in (required_ids | existing_ids)
            if pid in prior_places_snapshot
            and prior_decisions.get(pid) != "discarded"
            and workspace.evidence_store.is_place_eligible(pid)
        }
        restored_places = {pid: prior_places_snapshot[pid] for pid in restored_ids}
        restored_decisions = {
            pid: prior_decisions[pid]
            for pid in restored_ids if pid in prior_decisions
        }
        restored_routes = {
            rid: r for rid, r in workspace.route_evidence_by_id.items()
            if r.origin_place_id in restored_ids and r.destination_place_id in restored_ids
        }
        restored_problem = OptimizationProblem(
            brief=brief,
            places=restored_places,
            routes=restored_routes,
            skeleton=prior_skeleton,
            decisions=restored_decisions,
            evidence_store=workspace.evidence_store,
        )
        return validate_draft_itinerary(
            brief=brief,
            draft=d_obj,
            verified_places=restored_places,
            evidence_store=workspace.evidence_store,
            route_evidence_by_id=restored_routes,
            planning_skeleton=prior_skeleton,
            candidate_decisions=restored_decisions,
            current_optimization_fingerprint=restored_problem.fingerprint,
            current_brief=brief,
            require_current_brief=True,
        )

    # Fast-path preservation when no optional additions are requested and existing_draft
    # remains valid (including genuine optimization fingerprint freshness) under current state.
    existing_prior_val = _validate_restored_existing(existing_draft) if existing_draft is not None else None
    existing_was_stale = bool(
        existing_prior_val is not None
        and any(f.code == "STALE_OPTIMIZATION_RESULT" for f in existing_prior_val.errors)
    )
    if not approved_optional and existing_draft is not None and existing_prior_val is not None:
        severe_existing = [f.code for f in existing_prior_val.errors if f.code not in candidate_quality._MISSING]
        if not severe_existing:
            workspace.draft_itinerary = existing_draft
            workspace.last_validation = existing_prior_val
            return ScheduledDiscoveryResult(
                draft=existing_draft,
                validation=existing_prior_val,
                optimization_status="preserved_existing_no_optional_selection",
                candidate_quality_decision=(False, "no_optional_selection_preserved_existing"),
                selected_optional_ids=(),
                scheduled_optional_ids=(),
                retained_optional_ids=(),
                dropped_optional_reasons={},
                rejected_unapproved_ids=unapproved,
                before_validation_errors=tuple(f.code for f in existing_prior_val.errors),
                after_validation_errors=tuple(f.code for f in existing_prior_val.errors),
            )

    # Build dated PlanningSkeleton with ActivityIntents (filtering out any unapproved IDs)
    skeleton_days: list[PlanningDayIntent] = []
    for d in brief.planned_dates:
        raw_items = day_intents.get(d, ())
        cand_ids: list[str] = []
        intents: list[ActivityIntent] = []
        for pid, intent in raw_items:
            if pid not in allowed_ids:
                continue
            place = allowed_places.get(pid)
            if place is None:
                continue
            # Enforce fixed-duration protection: strip model_estimate on unknown fixed-duration
            est = intent.estimated_duration_min
            if (
                est is not None
                and place.duration_min is None
                and getattr(place, "duration_type", "unknown") == "fixed"
            ):
                est = None
            cand_ids.append(pid)
            intents.append(
                ActivityIntent(
                    place_id=pid,
                    purpose=intent.purpose,
                    priority=intent.priority,
                    preferred_start_hour=intent.preferred_start_hour,
                    preferred_end_hour=intent.preferred_end_hour,
                    estimated_duration_min=est,
                    uncertainty=intent.uncertainty,
                )
            )
        skeleton_days.append(
            PlanningDayIntent(
                day_date=d,
                theme="",
                candidate_place_ids=tuple(dict.fromkeys(cand_ids)),
                activity_intents=tuple(intents),
            )
        )

    skeleton = PlanningSkeleton(
        objectives=("Build an editable preference-aware draft itinerary.",),
        days=tuple(skeleton_days),
        fixed_commitments=brief.protected_commitments,
        revision=(prior_skeleton.revision + 1) if prior_skeleton else 1,
    )
    workspace.planning_skeleton = skeleton

    problem = OptimizationProblem(
        brief=brief,
        places=allowed_places,
        routes=allowed_routes,
        skeleton=skeleton,
        decisions=allowed_decisions,
        evidence_store=workspace.evidence_store,
    )
    opt_res = optimize_itinerary(problem, use_solver=False)
    candidate_draft = opt_res.draft

    def _validate(d_obj: Any, *, rebind_for_comparison: bool = False):
        target = (
            dc_replace(d_obj, optimization_source_fingerprint=problem.fingerprint)
            if (rebind_for_comparison and d_obj is not None and d_obj.optimization_source_fingerprint is not None)
            else d_obj
        )
        return validate_draft_itinerary(
            brief=brief,
            draft=target,
            verified_places=allowed_places,
            evidence_store=workspace.evidence_store,
            route_evidence_by_id=allowed_routes,
            planning_skeleton=skeleton,
            candidate_decisions=allowed_decisions,
            current_optimization_fingerprint=problem.fingerprint,
            current_brief=brief,
            require_current_brief=True,
        )

    before_errors: tuple[str, ...] = ()
    after_errors: tuple[str, ...] = ()

    if candidate_draft is None:
        final_draft = existing_draft
        if existing_draft is not None:
            workspace.planning_skeleton = prior_skeleton
            workspace.candidate_decisions = prior_decisions
            final_val = _validate_restored_existing(existing_draft)
        else:
            final_val = _validate(None)
        cq_decision = (False, "optimizer_no_candidate_preserved_existing") if existing_draft is not None else (False, "optimizer_no_candidate")
    else:
        # Compare before vs after under the same comparable fingerprint context used by
        # DraftProgression._validate(..., rebind_fingerprint=True), ONLY when existing_draft
        # was genuinely fresh against its prior context (never masking a stale draft).
        allow_rebind = existing_draft is not None and not existing_was_stale
        if existing_draft is not None:
            before_rep = _validate(existing_draft, rebind_for_comparison=allow_rebind)
            before_errors = tuple(f.code for f in before_rep.errors)
        after_rep = _validate(candidate_draft)
        after_errors = tuple(f.code for f in after_rep.errors)

        cq_decision = candidate_quality.assess(
            workspace,
            problem,
            existing_draft,
            candidate_draft,
            lambda d_obj: _validate(d_obj, rebind_for_comparison=(allow_rebind and d_obj is existing_draft)),
        )
        if cq_decision[0]:
            final_draft = candidate_draft
            final_val = after_rep
        elif existing_draft is not None:
            final_draft = existing_draft
            workspace.planning_skeleton = prior_skeleton
            workspace.candidate_decisions = prior_decisions
            final_val = _validate_restored_existing(existing_draft)
        else:
            # P0: Never install or return a rejected unsafe candidate when no prior draft exists.
            final_draft = None
            final_val = after_rep

    workspace.draft_itinerary = final_draft
    workspace.last_validation = final_val

    scheduled_ids_raw = (
        tuple(a.place_id for d in candidate_draft.days for a in d.activities if a.place_id in approved_set)
        if candidate_draft is not None else ()
    )
    retained_ids = (
        tuple(a.place_id for d in final_draft.days for a in d.activities if a.place_id in approved_set)
        if final_draft is not None else ()
    )
    retained_set = set(retained_ids)
    scheduled_set = set(scheduled_ids_raw)

    dropped: dict[str, str] = {}
    for pid in approved_optional:
        if pid in retained_set:
            continue
        place = discovery.eligible_places[pid]
        if place.duration_min is None and getattr(place, "duration_type", "unknown") == "fixed":
            dropped[pid] = "fixed_duration_unknown"
        elif pid not in scheduled_set:
            dropped[pid] = "unscheduled_by_optimizer_constraints_or_window"
        elif cq_decision is not None and not cq_decision[0]:
            dropped[pid] = f"rejected_by_candidate_quality:{cq_decision[1]}"
        else:
            dropped[pid] = "not_retained"

    return ScheduledDiscoveryResult(
        draft=final_draft,
        validation=final_val,
        optimization_status=opt_res.status.value,
        candidate_quality_decision=cq_decision,
        selected_optional_ids=approved_optional,
        scheduled_optional_ids=scheduled_ids_raw,
        retained_optional_ids=retained_ids,
        dropped_optional_reasons=dropped,
        rejected_unapproved_ids=unapproved,
        before_validation_errors=before_errors,
        after_validation_errors=after_errors,
    )

