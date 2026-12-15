"""Semantic Place Query & Category Normalization (PA-02D P02).

Provides lightweight, deterministic normalization between natural-language model
queries/categories and structured Place Cache / Geoapify Places v2 taxonomies:
- Natural category -> Cadensy canonical category -> Geoapify provider categories
- Unicode / case / punctuation / whitespace / safe destination-token normalization
- Secondary semantic confirmation for broad provider categories (e.g. tourism.sights)
- Actionable empty-result diagnostics (never returning unrelated places)

Design boundaries:
- Zero embeddings, zero vector DBs, zero extra LLM calls, zero new external providers.
- Never silently relaxes destination, meal_only, required tags/dietary filters,
  explicit geographic bounds, or authorization scope.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Sequence

from .contracts import PlaceEvidence

_PUNCT_RE = re.compile(r"[^\w\s'-]+", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")
_STOPWORDS: frozenset[str] = frozenset(
    {"the", "of", "in", "at", "a", "an", "and", "for", "to", "near", "by"}
)

# Canonical category -> (geoapify_categories, semantic_confirmation_keywords)
# Reference: https://apidocs.geoapify.com/docs/places/
_CANONICAL_CATEGORY_TAXONOMY: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "museum": (
        ("entertainment.museum", "tourism.sights", "tourism.attraction"),
        ("museum", "gallery", "art", "institute", "exhibit", "collection"),
    ),
    "zoo": (
        ("entertainment.zoo", "tourism.sights", "tourism.attraction"),
        ("zoo", "aquarium", "wildlife", "safari", "botanical"),
    ),
    "landmark": (
        ("tourism.sights", "tourism.attraction", "heritage"),
        (
            "landmark",
            "sight",
            "sights",
            "attraction",
            "monument",
            "historic",
            "tower",
            "castle",
            "palace",
            "park",
            "temple",
            "shrine",
            "museum",
            "zoo",
            "path",
            "bridge",
            "cruise",
        ),
    ),
    "temple": (
        ("religion.place_of_worship", "tourism.sights", "tourism.attraction"),
        ("temple", "shrine", "jingu", "dera", "ji", "pagoda", "sanctuary"),
    ),
    "park": (
        ("leisure.park", "tourism.sights", "natural"),
        ("park", "garden", "grove", "path", "trail", "botanical", "forest", "nature"),
    ),
    "restaurant": (
        ("catering.restaurant", "catering.cafe", "catering"),
        (
            "restaurant",
            "cafe",
            "coffee",
            "dining",
            "bistro",
            "ramen",
            "bakery",
            "tea",
            "teahouse",
            "food",
            "eatery",
            "lunch",
            "dinner",
        ),
    ),
    "tour": (
        ("tourism.attraction", "tourism.sights"),
        ("tour", "cruise", "walk", "walking", "boat", "river", "guide"),
    ),
}

_CATEGORY_SYNONYMS: dict[str, str] = {
    "museum": "museum",
    "museums": "museum",
    "art museum": "museum",
    "art": "museum",
    "gallery": "museum",
    "galleries": "museum",
    "zoo": "zoo",
    "zoos": "zoo",
    "aquarium": "zoo",
    "landmark": "landmark",
    "landmarks": "landmark",
    "sight": "landmark",
    "sights": "landmark",
    "sightseeing": "landmark",
    "attraction": "landmark",
    "attractions": "landmark",
    "monument": "landmark",
    "historic": "landmark",
    "temple": "temple",
    "temples": "temple",
    "shrine": "temple",
    "shrines": "temple",
    "park": "park",
    "parks": "park",
    "garden": "park",
    "gardens": "park",
    "nature": "park",
    "restaurant": "restaurant",
    "restaurants": "restaurant",
    "cafe": "restaurant",
    "cafes": "restaurant",
    "coffee": "restaurant",
    "dining": "restaurant",
    "food": "restaurant",
    "meal": "restaurant",
    "meals": "restaurant",
    "lunch": "restaurant",
    "dinner": "restaurant",
    "ramen": "restaurant",
    "bakery": "restaurant",
    "tea": "restaurant",
    "teahouse": "restaurant",
    "tour": "tour",
    "tours": "tour",
    "cruise": "tour",
}

_BROAD_PROVIDER_CATEGORIES: frozenset[str] = frozenset(
    {"tourism.sights", "tourism.attraction", "tourism", "entertainment", "leisure"}
)


@dataclass(frozen=True)
class NormalizedCategory:
    raw_category: str | None
    canonical_category: str | None
    provider_categories: tuple[str, ...]
    semantic_keywords: tuple[str, ...]
    supported: bool
    is_provider_taxonomy: bool = False


@dataclass(frozen=True)
class NormalizedPlaceQuery:
    raw_query: str | None
    normalized_query: str
    destination_stripped_query: str
    tokens: tuple[str, ...]
    destination_stripped_tokens: tuple[str, ...]


def normalize_text(text: str | None) -> str:
    """Unicode NFKC + casefold + punctuation/whitespace normalization."""
    if not text:
        return ""
    nfkc = unicodedata.normalize("NFKC", text)
    cleaned = _PUNCT_RE.sub(" ", nfkc.casefold())
    return _SPACE_RE.sub(" ", cleaned).strip()


def tokenize_normalized(text: str) -> tuple[str, ...]:
    if not text:
        return ()
    return tuple(tok for tok in text.split(" ") if tok)


def normalize_place_category(raw_category: str | None) -> NormalizedCategory:
    """Map natural-language or Geoapify category strings to canonical + provider taxonomy."""
    if not raw_category or not raw_category.strip():
        return NormalizedCategory(
            raw_category=None,
            canonical_category=None,
            provider_categories=(),
            semantic_keywords=(),
            supported=True,
        )

    raw_clean = raw_category.strip()
    low = raw_clean.casefold()

    # Direct Geoapify dotted taxonomy (e.g. 'tourism.sights', 'catering.restaurant')
    if "." in low and all(part.replace("_", "").isalnum() for part in low.split(".")):
        return NormalizedCategory(
            raw_category=raw_clean,
            canonical_category=low,
            provider_categories=(low,),
            semantic_keywords=tuple(part for part in low.split(".") if part),
            supported=True,
            is_provider_taxonomy=True,
        )

    norm = normalize_text(raw_clean)
    canonical = _CATEGORY_SYNONYMS.get(norm)
    if canonical is not None:
        prov_cats, keywords = _CANONICAL_CATEGORY_TAXONOMY[canonical]
        return NormalizedCategory(
            raw_category=raw_clean,
            canonical_category=canonical,
            provider_categories=prov_cats,
            semantic_keywords=keywords,
            supported=True,
            is_provider_taxonomy=False,
        )

    # Unsupported / unknown category: preserve explicitly, never silently treat as satisfied
    return NormalizedCategory(
        raw_category=raw_clean,
        canonical_category=None,
        provider_categories=(low,),
        semantic_keywords=(norm,) if norm else (),
        supported=False,
        is_provider_taxonomy=False,
    )


def normalize_place_query(
    raw_query: str | None, *, destination: str | None = None
) -> NormalizedPlaceQuery:
    """Normalize query text and safely strip trailing/redundant destination tokens."""
    if not raw_query or not raw_query.strip():
        return NormalizedPlaceQuery(
            raw_query=None,
            normalized_query="",
            destination_stripped_query="",
            tokens=(),
            destination_stripped_tokens=(),
        )

    norm = normalize_text(raw_query)
    tokens = tokenize_normalized(norm)
    dest_tokens = set(tokenize_normalized(normalize_text(destination)))

    # Strip destination tokens ONLY when meaningful non-destination tokens remain
    # (prevents turning "Chicago" into "" or collapsing destination-only queries).
    if dest_tokens:
        remaining = tuple(t for t in tokens if t not in dest_tokens)
        stripped_tokens = remaining if remaining else tokens
    else:
        stripped_tokens = tokens

    return NormalizedPlaceQuery(
        raw_query=raw_query.strip(),
        normalized_query=norm,
        destination_stripped_query=" ".join(stripped_tokens),
        tokens=tokens,
        destination_stripped_tokens=stripped_tokens,
    )


def _place_haystack(place: PlaceEvidence) -> str:
    return normalize_text(
        " ".join(
            part
            for part in (
                place.name,
                place.local_name or "",
                place.category or "",
                place.address or "",
                " ".join(place.tags),
                " ".join(place.dietary_tags),
            )
            if part
        )
    )


def _place_name_and_tag_text(place: PlaceEvidence) -> str:
    return normalize_text(
        " ".join(
            part
            for part in (
                place.name,
                place.local_name or "",
                " ".join(place.tags),
                " ".join(place.dietary_tags),
            )
            if part
        )
    )


def place_matches_category(
    place: PlaceEvidence,
    norm_cat: NormalizedCategory,
) -> tuple[bool, str]:
    """Check whether a PlaceEvidence matches a normalized category.

    Returns ``(matched, confirmation_status)`` where confirmation_status is one of:
    - ``"not_filtered"``: no category filter supplied
    - ``"exact_or_semantic_confirmed"``: exact provider category or confirmed semantic keyword
    - ``"broad_candidate_unconfirmed"``: broad provider category (e.g. tourism.sights) without
      confirming specific sub-category signal — NOT matched for narrow categories like museum/zoo!
    - ``"mismatch"``: does not match
    """
    if norm_cat.raw_category is None:
        return True, "not_filtered"

    place_cat = (place.category or "").strip().casefold()
    tag_set = {normalize_text(t) for t in (*place.tags, *place.dietary_tags) if t}
    name_and_tags = _place_name_and_tag_text(place)

    if not norm_cat.supported:
        # Unknown category: only match if literally present in place.category or place.tags
        raw_low = norm_cat.raw_category.casefold()
        if raw_low in place_cat or normalize_text(raw_low) in tag_set:
            return True, "exact_or_semantic_confirmed"
        return False, "mismatch"

    if norm_cat.is_provider_taxonomy:
        target = norm_cat.provider_categories[0]
        if target in place_cat or any(target in t for t in tag_set):
            return True, "exact_or_semantic_confirmed"
        return False, "mismatch"

    # Canonical natural-language category:
    # 1. Exact non-broad provider category match (e.g. entertainment.museum, catering.restaurant)
    specific_prov_cats = [
        c for c in norm_cat.provider_categories if c not in _BROAD_PROVIDER_CATEGORIES
    ]
    if any(c in place_cat for c in specific_prov_cats):
        return True, "exact_or_semantic_confirmed"

    # 2. Direct tag or name semantic keyword confirmation (e.g. "Art Institute of Chicago" -> "art"/"institute",
    #    "Lincoln Park Zoo" -> "zoo", "Nanzen-ji Temple" -> "temple")
    name_tag_tokens = set(tokenize_normalized(name_and_tags))
    if any(
        (kw in name_tag_tokens) or (kw in tag_set)
        for kw in norm_cat.semantic_keywords
    ):
        return True, "exact_or_semantic_confirmed"

    # 3. For genuinely broad canonical categories ("landmark"), a broad provider category matches
    if norm_cat.canonical_category == "landmark" and any(
        c in place_cat for c in norm_cat.provider_categories
    ):
        return True, "exact_or_semantic_confirmed"

    # 4. Otherwise, even if place.category is broad (e.g. tourism.sights), do NOT falsely
    #    confirm it as a museum/zoo/temple!
    if any(c in place_cat for c in norm_cat.provider_categories):
        return False, "broad_candidate_unconfirmed"

    return False, "mismatch"


def place_matches_query(
    place: PlaceEvidence,
    norm_query: NormalizedPlaceQuery,
) -> bool:
    """Token-aware normalized query matching that preserves branch/entity specificity."""
    if not norm_query.normalized_query:
        return True

    haystack = _place_haystack(place)
    if not haystack:
        return False

    # Fast path: exact normalized substring or destination-stripped substring
    if norm_query.normalized_query in haystack:
        return True
    if (
        norm_query.destination_stripped_query
        and norm_query.destination_stripped_query in haystack
    ):
        return True

    # Token-based matching: every significant non-stopword token must appear in haystack
    # (prevents matching different branches like "Shibuya" vs "Shinjuku", while allowing
    # "Lincoln Park Zoo Chicago" or "Art Institute museum" -> wait: "museum" may not be in
    # "Art Institute of Chicago" haystack unless tagged, which bounded fallback handles!).
    sig_tokens = [
        t for t in norm_query.destination_stripped_tokens if t not in _STOPWORDS and len(t) >= 2
    ]
    if not sig_tokens:
        return False
    haystack_tokens = set(tokenize_normalized(haystack))
    return all(
        (tok in haystack_tokens) or (tok in haystack)
        for tok in sig_tokens
    )


def filter_places_normalized(
    pool: Sequence[PlaceEvidence],
    *,
    destination: str,
    query: str | None = None,
    category: str | None = None,
    meal_only: bool | None = None,
    tags: Sequence[str] = (),
    limit: int = 12,
) -> tuple[tuple[PlaceEvidence, ...], dict[str, Any]]:
    """Filter places with normalized category + query matching and diagnostic metadata."""
    norm_cat = normalize_place_category(category)
    norm_q = normalize_place_query(query, destination=destination)
    wanted_tags = {normalize_text(t) for t in tags if t and t.strip()}
    bounded_limit = max(1, min(limit, 30))

    matched: list[PlaceEvidence] = []
    broad_unconfirmed_count = 0
    category_mismatches = 0
    query_mismatches = 0

    for place in pool:
        if meal_only is True and not place.is_meal_venue:
            continue
        if meal_only is False and place.is_meal_venue:
            continue
        if wanted_tags:
            place_tags = {normalize_text(t) for t in (*place.tags, *place.dietary_tags) if t}
            if not wanted_tags.issubset(place_tags):
                continue

        cat_ok, cat_status = place_matches_category(place, norm_cat)
        if not cat_ok:
            if cat_status == "broad_candidate_unconfirmed":
                broad_unconfirmed_count += 1
            else:
                category_mismatches += 1
            continue

        if not place_matches_query(place, norm_q):
            query_mismatches += 1
            continue

        matched.append(place)
        if len(matched) >= bounded_limit:
            break

    meta: dict[str, Any] = {
        "original_query": norm_q.raw_query,
        "normalized_query": norm_q.normalized_query or None,
        "destination_stripped_query": (
            norm_q.destination_stripped_query
            if norm_q.destination_stripped_query != norm_q.normalized_query
            else None
        ),
        "raw_category": norm_cat.raw_category,
        "canonical_category": norm_cat.canonical_category,
        "mapped_provider_categories": list(norm_cat.provider_categories),
        "category_supported": norm_cat.supported,
        "broad_unconfirmed_count": broad_unconfirmed_count,
        "category_mismatches": category_mismatches,
        "query_mismatches": query_mismatches,
        "pool_size": len(pool),
    }
    return tuple(matched), meta


def build_empty_search_diagnostics(
    *,
    meta: dict[str, Any],
    meal_only: bool | None,
    tags: Sequence[str],
    fallback_used: bool,
) -> dict[str, Any]:
    """Produce bounded, actionable feedback when search_places returns 0 candidates."""
    if meta.get("raw_category") and not meta.get("category_supported", True):
        reason = "unsupported_category"
        suggestion = (
            f"Category '{meta['raw_category']}' is not in the supported taxonomy "
            "(museum, zoo, landmark, temple, park, restaurant, tour, or Geoapify dotted category). "
            "Retry without category or with a supported category."
        )
    elif meal_only is True:
        reason = "no_meal_venues_in_cache"
        suggestion = (
            "No verified meal venues matched in destination place evidence. "
            "Use search_web to discover dining options if meals are required."
        )
    elif meta.get("broad_unconfirmed_count", 0) > 0 or meta.get("category_mismatches", 0) > 0:
        reason = "candidate_category_mismatch"
        suggestion = (
            "Destination places exist but did not confirm the requested category. "
            "Retry with category omitted (e.g., search_places(limit=12)) to inspect available verified places."
        )
    elif meta.get("original_query") and meta.get("query_mismatches", 0) > 0:
        reason = "query_too_specific"
        suggestion = (
            "Query keywords were more specific than stored place names/tags. "
            "Retry with a shorter place name or omit query to list destination cache places."
        )
    else:
        reason = "no_matching_places"
        suggestion = (
            "No matching places found in verified destination cache. "
            "Try omitting filters to inspect available cached places, or pivot to search_web."
        )

    return {
        "empty_reason": reason,
        "suggested_query_relaxation": suggestion,
        "fallback_used": fallback_used,
        "hard_filters_preserved": {
            "meal_only": meal_only,
            "tags": list(tags),
        },
    }
