"""Deterministic specific-experience semantics for Planner retrieval and matching (PE-11).

Core invariants:
- Specific destination experiences (`kind == "destination_experience"`) are certified
  (`VERIFIED_SPECIFIC`) ONLY when `place.provenance.verified` is True AND the place
  carries explicit, specific evidence matching that experience's semantics.
- Broad parent categories (`parent_categories`, e.g. `culture`, `food`, `nature`)
  may assist candidate search/recall (`recall_categories`), but MUST NEVER certify
  coverage of a specific experience (`BROAD_RECALL_ONLY`, score = 0).
- General interests (`kind == "general"` or legacy bare strings) preserve existing
  verified tag & synonym-family matching (`VERIFIED_GENERAL`, score 100 or 50).
- Custom interests (`kind == "custom"`) preserve verbatim semantics: certified
  (`VERIFIED_SPECIFIC`, score 100) only on explicit verified place evidence,
  otherwise explicitly classified as `UNVERIFIED` (score = 0).
- Zero paid API calls, zero embeddings, zero LLM calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .contracts import (
    AnonymousMemberPreference,
    CandidateSearchHint,
    InterestMatchClassification,
    InterestMatchResult,
    PlaceEvidence,
    ProtectedCommitment,
    TripPlanningBrief,
)
from .place_query import normalize_text, tokenize_normalized

GENERAL_FAMILIES: tuple[frozenset[str], ...] = (
    frozenset(("culture", "museum", "museums", "art", "art museum", "gallery", "heritage")),
    frozenset(("architecture", "historic", "history", "heritage")),
    frozenset(("nature", "park", "parks", "garden", "gardens", "hiking")),
    frozenset(("photography", "urban photography", "viewpoint", "scenic")),
    frozenset(("neighborhood", "neighborhoods", "local neighborhoods", "historic neighborhoods")),
    frozenset(("food", "local food", "cuisine", "restaurant", "dining", "cafe", "market", "food market")),
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "of",
        "in",
        "at",
        "a",
        "an",
        "and",
        "or",
        "for",
        "to",
        "by",
        "with",
        "on",
        "from",
    }
)

# Generic umbrella words that must NEVER by themselves certify a specific experience.
_BROAD_UMBRELLA_TERMS: frozenset[str] = frozenset(
    {
        "culture",
        "cultural",
        "food",
        "dining",
        "cuisine",
        "restaurant",
        "restaurants",
        "eats",
        "nature",
        "park",
        "parks",
        "active",
        "relaxed",
        "local",
        "experience",
        "experiences",
        "sightseeing",
        "attraction",
        "attractions",
        "tourism",
        "city",
        "scene",
        "traditional",
        "historic",
        "world",
        "class",
        "classic",
        "global",
        "special",
        "specialty",
        "slow",
        "afternoon",
        "afternoons",
        "evening",
        "stroll",
        "strolls",
        "walk",
        "walks",
        "exploration",
    }
)

_DESTINATION_TOKENS: frozenset[str] = frozenset(
    {
        "tokyo",
        "kyoto",
        "paris",
        "london",
        "chicago",
        "new",
        "york",
        "nyc",
        "japan",
        "japanese",
        "french",
        "british",
        "american",
    }
)

# Parent category -> canonical PlaceQuery search category for secondary recall only.
_PARENT_TO_RECALL_CATEGORY: dict[str, str] = {
    "culture": "museum",
    "food": "restaurant",
    "nature": "park",
    "active": "tour",
    "relaxed": "park",
}

# Specific evidence keywords per seeded semantic_key / experience_id / canonical slug.
# Terms are intentionally specific so generic parent-category venues cannot falsely match.
_SPECIFIC_EXPERIENCE_KEYWORDS: dict[str, tuple[str, ...]] = {
    # --- Tokyo ---
    "tokyo_ramen_izakaya_culture": (
        "ramen",
        "izakaya",
        "yakitori",
        "tsukemen",
        "tonkotsu",
        "noodle",
        "noodles",
        "yokocho",
        "ramen shop",
        "ramen alley",
    ),
    "tokyo_shrines_and_gardens": (
        "shrine",
        "shrines",
        "japanese garden",
        "zen garden",
        "landscape garden",
        "garden",
        "gardens",
        "temple",
        "temples",
        "torii",
        "jingu",
        "jinja",
    ),
    "tokyo_anime_manga_subculture": (
        "anime",
        "manga",
        "arcade",
        "arcades",
        "otaku",
        "akihabara",
        "gachapon",
        "retro game",
        "cosplay",
        "character shop",
        "figurine",
    ),
    "tokyo_local_neighborhoods": (
        "shotengai",
        "vintage",
        "backstreet",
        "kissaten",
        "coffee roaster",
        "neighborhood",
        "yanaka",
        "shimokitazawa",
        "koenji",
        "boutique",
    ),
    "tokyo_contemporary_art_design": (
        "contemporary art",
        "modern art",
        "design museum",
        "art gallery",
        "craft gallery",
        "digital art",
        "architecture",
        "design",
    ),
    "tokyo_tea_and_wagashi": (
        "tea",
        "tea house",
        "teahouse",
        "tea ceremony",
        "matcha",
        "wagashi",
        "kissaten",
        "tea room",
        "tea salon",
        "chanoyu",
        "chashitsu",
    ),
    # --- Kyoto ---
    "kyoto_temples_zen_gardens": (
        "temple",
        "temples",
        "zen garden",
        "rock garden",
        "karesansui",
        "japanese garden",
        "garden",
        "gardens",
        "shrine",
        "pagoda",
        "dera",
    ),
    "kyoto_uji_tea_culture": (
        "tea",
        "tea house",
        "teahouse",
        "tea ceremony",
        "matcha",
        "uji tea",
        "chanoyu",
        "chashitsu",
        "tea room",
        "wagashi",
    ),
    "kyoto_machiya_and_gion_walks": (
        "machiya",
        "gion",
        "pontocho",
        "hanamikoji",
        "townhouse",
        "historic lane",
        "geisha",
        "alley",
    ),
    "kyoto_obanzai_and_markets": (
        "obanzai",
        "nishiki market",
        "food market",
        "market",
        "market stall",
        "street food",
    ),
    "kyoto_arashiyama_nature_trails": (
        "bamboo",
        "bamboo grove",
        "arashiyama",
        "riverside trail",
        "trail",
        "katsura river",
        "philosopher path",
        "grove",
    ),
    "kyoto_traditional_crafts": (
        "pottery",
        "ceramics",
        "ceramic",
        "artisan",
        "craft",
        "crafts",
        "workshop",
        "kimono",
        "textile",
        "lacquerware",
        "woodblock",
    ),
    # --- Paris ---
    "paris_art_museums_galleries": (
        "art museum",
        "art gallery",
        "impressionist",
        "sculpture",
        "louvre",
        "orsay",
        "orangerie",
        "museum",
        "gallery",
    ),
    "paris_boulangeries_and_bistros": (
        "boulangerie",
        "patisserie",
        "bakery",
        "pastry",
        "bistro",
        "croissant",
        "food market",
    ),
    "paris_seine_and_formal_gardens": (
        "seine",
        "riverbank",
        "bookstall",
        "bouquinistes",
        "luxembourg",
        "tuileries",
        "formal garden",
        "garden",
        "gardens",
        "promenade",
    ),
    "paris_cafe_terrace_culture": (
        "cafe",
        "cafes",
        "terrace",
        "espresso",
        "coffee",
        "sidewalk cafe",
        "brasserie",
    ),
    "paris_historic_arrondissements": (
        "covered passage",
        "passage",
        "arcade",
        "marais",
        "montmartre",
        "latin quarter",
        "bookshop",
        "cobblestone",
    ),
    "paris_jazz_and_evening_culture": (
        "jazz",
        "jazz club",
        "jazz cellar",
        "live music",
        "wine bar",
        "nightlife",
        "cabaret",
    ),
    # --- London ---
    "london_museums_and_galleries": (
        "art museum",
        "art gallery",
        "museum",
        "gallery",
        "exhibition",
        "tate",
        "british museum",
        "national gallery",
    ),
    "london_food_markets_and_pubs": (
        "food market",
        "borough market",
        "street food",
        "food hall",
        "pub",
        "pubs",
        "gastropub",
    ),
    "london_royal_parks_and_canals": (
        "royal park",
        "hyde park",
        "regent canal",
        "canal",
        "towpath",
        "kensington gardens",
        "thames",
    ),
    "london_theatre_and_live_stage": (
        "theatre",
        "theater",
        "west end",
        "musical",
        "stage",
        "playhouse",
        "globe",
        "opera",
    ),
    "london_neighborhood_villages": (
        "vintage market",
        "bookshop",
        "high street",
        "portobello",
        "notting hill",
        "shoreditch",
        "village",
        "market",
    ),
    "london_cafes_and_afternoon_tea": (
        "afternoon tea",
        "tea room",
        "tea salon",
        "tea",
        "roastery",
        "coffee",
        "cafe",
        "bakery",
    ),
    # --- Chicago ---
    "chicago_architecture_and_riverwalk": (
        "architecture",
        "architectural",
        "riverwalk",
        "river cruise",
        "skyscraper",
        "frank lloyd wright",
    ),
    "chicago_neighborhood_food_scene": (
        "deep dish",
        "pizza",
        "pizzeria",
        "hot dog",
        "italian beef",
        "taqueria",
        "food hall",
    ),
    "chicago_lakefront_trail_and_parks": (
        "lakefront",
        "lakefront trail",
        "lake michigan",
        "millennium park",
        "lincoln park",
        "trail",
    ),
    "chicago_art_and_science_museums": (
        "art museum",
        "science museum",
        "art institute",
        "field museum",
        "museum",
        "planetarium",
        "aquarium",
    ),
    "chicago_blues_jazz_and_comedy": (
        "blues",
        "jazz",
        "comedy",
        "improv",
        "second city",
        "live music",
        "blues club",
    ),
    "chicago_local_neighborhood_walks": (
        "cafe",
        "coffee",
        "roastery",
        "wicker park",
        "logan square",
        "pilsen",
        "boutique",
        "neighborhood",
    ),
    # --- New York ---
    "nyc_art_museums_and_galleries": (
        "art museum",
        "art gallery",
        "moma",
        "metropolitan museum",
        "guggenheim",
        "whitney",
        "museum",
        "gallery",
    ),
    "nyc_global_neighborhood_food": (
        "dim sum",
        "chinatown",
        "deli",
        "bagel",
        "pizza",
        "food hall",
        "tacos",
        "street food",
        "ramen",
    ),
    "nyc_parks_and_waterfront_walks": (
        "central park",
        "high line",
        "brooklyn bridge",
        "waterfront",
        "hudson river",
        "promenade",
        "botanical garden",
    ),
    "nyc_broadway_and_live_music": (
        "broadway",
        "theatre",
        "theater",
        "musical",
        "jazz",
        "jazz club",
        "live music",
        "concert",
    ),
    "nyc_neighborhood_exploration": (
        "soho",
        "greenwich village",
        "williamsburg",
        "brooklyn",
        "dumbo",
        "lower east side",
        "borough",
        "vintage",
    ),
    "nyc_cafes_and_bakeries": (
        "bakery",
        "bakeries",
        "pastry",
        "bagel",
        "coffee",
        "espresso",
        "cafe",
        "roastery",
    ),
    # --- Common canonical specific experience aliases (cross-destination / design docs) ---
    "tea_culture": (
        "tea",
        "tea house",
        "teahouse",
        "tea ceremony",
        "matcha",
        "wagashi",
        "tea room",
        "tea salon",
        "chanoyu",
        "chashitsu",
    ),
    "ramen_culture": (
        "ramen",
        "ramen shop",
        "ramen house",
        "ramen bar",
        "tsukemen",
        "tonkotsu",
        "shoyu ramen",
        "miso ramen",
    ),
    "japanese_gardens": (
        "japanese garden",
        "zen garden",
        "karesansui",
        "dry landscape garden",
        "stroll garden",
        "tea garden",
        "shinjuku gyoen",
        "rikugien",
        "koishikawa korakuen",
    ),
    "anime_manga": (
        "anime",
        "manga",
        "arcade",
        "otaku",
        "akihabara",
        "cosplay",
        "gachapon",
        "character shop",
    ),
    "vintage_fashion": (
        "vintage",
        "vintage shop",
        "thrift",
        "secondhand",
        "retro fashion",
        "boutique",
        "shimokitazawa",
    ),
}

# Token-level specific alias expansions for dynamic unseeded destination_experience labels.
_SPECIFIC_TOKEN_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "tea": ("tea", "tea house", "teahouse", "tea ceremony", "matcha", "tea room", "wagashi"),
    "matcha": ("matcha", "tea", "tea house", "teahouse", "tea ceremony"),
    "ramen": ("ramen", "ramen shop", "tsukemen", "tonkotsu", "noodle", "noodles"),
    "garden": ("garden", "gardens", "japanese garden", "zen garden", "botanical garden"),
    "gardens": ("garden", "gardens", "japanese garden", "zen garden", "botanical garden"),
    "anime": ("anime", "manga", "arcade", "otaku"),
    "manga": ("manga", "anime", "arcade", "otaku"),
    "vintage": ("vintage", "thrift", "secondhand", "boutique"),
    "jazz": ("jazz", "jazz club", "live music"),
    "bakery": ("bakery", "boulangerie", "patisserie", "pastry"),
    "bakeries": ("bakery", "boulangerie", "patisserie", "pastry"),
    "boulangeries": ("boulangerie", "bakery", "patisserie", "pastry"),
    "coffee": ("coffee", "espresso", "roastery", "cafe", "kissaten"),
    "pottery": ("pottery", "ceramics", "ceramic", "artisan"),
    "ceramics": ("ceramics", "ceramic", "pottery", "artisan"),
    "theatre": ("theatre", "theater", "stage", "musical", "broadway"),
    "theater": ("theater", "theatre", "stage", "musical", "broadway"),
    "shrines": ("shrine", "shrines", "torii", "jingu", "jinja"),
    "shrine": ("shrine", "shrines", "torii", "jingu", "jinja"),
    "temples": ("temple", "temples", "pagoda", "dera"),
    "temple": ("temple", "temples", "pagoda", "dera"),
    "bamboo": ("bamboo", "bamboo grove", "arashiyama"),
}


def normalize_selection(raw: Mapping[str, Any] | str) -> dict[str, Any]:
    """Normalize a structured interest selection or legacy string into a canonical dict."""
    if isinstance(raw, str):
        label = raw.strip()
        return {
            "kind": "general",
            "experience_id": None,
            "semantic_key": None,
            "label": label,
            "parent_categories": (),
            "destination_key": None,
        }
    kind = str(raw.get("kind") or "general").strip().casefold()
    if kind not in {"destination_experience", "general", "custom"}:
        kind = "general"
    label = str(raw.get("label") or "").strip()
    experience_id = str(raw.get("experience_id")).strip() if raw.get("experience_id") else None
    semantic_key = str(raw.get("semantic_key")).strip() if raw.get("semantic_key") else None
    destination_key = str(raw.get("destination_key")).strip() if raw.get("destination_key") else None
    parents = tuple(
        str(cat).strip().casefold()
        for cat in (raw.get("parent_categories") or ())
        if str(cat).strip()
    )
    return {
        "kind": kind,
        "experience_id": experience_id,
        "semantic_key": semantic_key,
        "label": label,
        "parent_categories": parents,
        "destination_key": destination_key,
    }


def selection_identity_key(selection: Mapping[str, Any] | str) -> tuple[str, str]:
    """Stable identity key distinguishing specific experiences from broad general tags."""
    sel = normalize_selection(selection)
    ident = (sel.get("semantic_key") or sel.get("experience_id") or sel["label"]).casefold()
    return (sel["kind"], ident)


def member_interest_selections(
    profile: AnonymousMemberPreference,
) -> tuple[dict[str, Any], ...]:
    """Return authoritative normalized interest selections for one member profile.

    Falls back to legacy string ``profile.interests`` as ``kind == "general"``
    only when ``profile.interest_selections`` is empty.
    """
    raw = getattr(profile, "interest_selections", ()) or ()
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    if raw:
        for item in raw:
            sel = normalize_selection(item)
            if not sel["label"]:
                continue
            key = selection_identity_key(sel)
            if key not in seen:
                seen.add(key)
                result.append(sel)
        return tuple(result)
    for term in profile.interests:
        cleaned = str(term).strip()
        if not cleaned:
            continue
        sel = normalize_selection(cleaned)
        key = selection_identity_key(sel)
        if key not in seen:
            seen.add(key)
            result.append(sel)
    return tuple(result)


def _slug(text: str | None) -> str:
    if not text:
        return ""
    return "_".join(tokenize_normalized(normalize_text(text)))


def _specific_terms_for_experience(sel: Mapping[str, Any]) -> tuple[str, ...]:
    """Return specific evidence keywords for a destination_experience selection."""
    terms: list[str] = []
    seen: set[str] = set()

    def _add(term: str) -> None:
        norm = normalize_text(term)
        if norm and norm not in seen:
            seen.add(norm)
            terms.append(norm)

    sem_key = _slug(sel.get("semantic_key"))
    exp_id = str(sel.get("experience_id") or "").strip().casefold()
    label_slug = _slug(sel.get("label"))

    # Exact semantic_key or experience_id tags always count as explicit evidence.
    if sel.get("semantic_key"):
        _add(str(sel["semantic_key"]))
    if exp_id:
        _add(exp_id)

    matched_registry = False
    for lookup in (sem_key, label_slug):
        if lookup and lookup in _SPECIFIC_EXPERIENCE_KEYWORDS:
            matched_registry = True
            for kw in _SPECIFIC_EXPERIENCE_KEYWORDS[lookup]:
                _add(kw)

    if not matched_registry:
        # Dynamic extraction: strip stopwords, destination tokens, and broad parent umbrella words.
        parent_set = {normalize_text(p) for p in (sel.get("parent_categories") or ())}
        dest_tokens = set(_DESTINATION_TOKENS)
        if sel.get("destination_key"):
            dest_tokens.update(tokenize_normalized(normalize_text(str(sel["destination_key"]))))
        raw_sources = (str(sel.get("label") or ""), str(sel.get("semantic_key") or "").replace("_", " "))
        for src in raw_sources:
            for tok in tokenize_normalized(normalize_text(src)):
                if (
                    len(tok) < 2
                    or tok in _STOPWORDS
                    or tok in _BROAD_UMBRELLA_TERMS
                    or tok in parent_set
                    or tok in dest_tokens
                ):
                    continue
                _add(tok)
                for expanded in _SPECIFIC_TOKEN_EXPANSIONS.get(tok, ()):
                    _add(expanded)

    return tuple(terms)


def _place_evidence_surfaces(place: PlaceEvidence) -> tuple[set[str], set[str], str]:
    """Return (exact_tags, normalized_tokens, normalized_full_text) for a verified place."""
    raw_tags = [str(x).strip() for x in (*place.tags, place.category or "") if str(x).strip()]
    exact_tags = {t.casefold() for t in raw_tags} | {normalize_text(t) for t in raw_tags if normalize_text(t)}
    full_text = normalize_text(
        " ".join(
            part
            for part in (
                place.name,
                place.local_name or "",
                " ".join(place.tags),
                place.category or "",
            )
            if part
        )
    )
    tokens = set(tokenize_normalized(full_text))
    return exact_tags, tokens, full_text


def _commitment_evidence_surfaces(commitment: ProtectedCommitment) -> tuple[set[str], set[str], str]:
    raw_tags = [str(x).strip() for x in commitment.tags if str(x).strip()]
    exact_tags = {t.casefold() for t in raw_tags} | {normalize_text(t) for t in raw_tags if normalize_text(t)}
    full_text = normalize_text(
        " ".join(
            part
            for part in (
                commitment.title,
                commitment.place,
                " ".join(commitment.tags),
            )
            if part
        )
    )
    tokens = set(tokenize_normalized(full_text))
    return exact_tags, tokens, full_text


def _term_matches_surfaces(
    term: str, exact_tags: set[str], tokens: set[str], full_text: str
) -> bool:
    if not term:
        return False
    if term in exact_tags:
        return True
    if " " in term:
        return f" {term} " in f" {full_text} "
    return term in tokens


def _matches_parent_categories(
    parent_categories: Sequence[str], exact_tags: set[str]
) -> tuple[str, ...]:
    """Check whether a place matches any broad parent category (recall only, NEVER proof)."""
    matched: list[str] = []
    for parent in parent_categories:
        p = parent.strip().casefold()
        if not p:
            continue
        if p in exact_tags or any(p in family and bool(exact_tags & family) for family in GENERAL_FAMILIES):
            if p not in matched:
                matched.append(p)
    return tuple(matched)


def _evaluate_against_surfaces(
    sel: dict[str, Any],
    *,
    verified: bool,
    exact_tags: set[str],
    tokens: set[str],
    full_text: str,
) -> InterestMatchResult:
    kind = sel["kind"]
    label = sel["label"]
    sem_key = sel.get("semantic_key")
    exp_id = sel.get("experience_id")
    parents = tuple(sel.get("parent_categories") or ())

    if not label or not verified:
        return InterestMatchResult(
            classification=InterestMatchClassification.UNVERIFIED,
            score=0,
            selection_kind=kind,
            selection_label=label,
            semantic_key=sem_key,
            experience_id=exp_id,
        )

    if kind == "general":
        term = label.casefold()
        norm_term = normalize_text(label)
        if term in exact_tags or (norm_term and norm_term in exact_tags):
            return InterestMatchResult(
                classification=InterestMatchClassification.VERIFIED_GENERAL,
                score=100,
                selection_kind=kind,
                selection_label=label,
                matched_terms=(term,),
            )
        if any(term in family and bool(exact_tags & family) for family in GENERAL_FAMILIES):
            return InterestMatchResult(
                classification=InterestMatchClassification.VERIFIED_GENERAL,
                score=50,
                selection_kind=kind,
                selection_label=label,
                matched_terms=(term,),
            )
        return InterestMatchResult(
            classification=InterestMatchClassification.UNVERIFIED,
            score=0,
            selection_kind=kind,
            selection_label=label,
        )

    if kind == "destination_experience":
        # 1. Explicit exact id / semantic_key tag match
        raw_id_hits = [
            key
            for key in (exp_id, sem_key)
            if key and key.casefold() in exact_tags
        ]
        specific_terms = _specific_terms_for_experience(sel)
        matched_specific = [
            kw
            for kw in specific_terms
            if _term_matches_surfaces(kw, exact_tags, tokens, full_text)
        ]
        if raw_id_hits or matched_specific:
            return InterestMatchResult(
                classification=InterestMatchClassification.VERIFIED_SPECIFIC,
                score=100,
                selection_kind=kind,
                selection_label=label,
                semantic_key=sem_key,
                experience_id=exp_id,
                matched_terms=tuple(dict.fromkeys([*raw_id_hits, *matched_specific])),
            )

        # 2. Broad parent category check -> BROAD_RECALL_ONLY (score MUST be 0, never certified!)
        matched_parents = _matches_parent_categories(parents, exact_tags)
        if matched_parents:
            return InterestMatchResult(
                classification=InterestMatchClassification.BROAD_RECALL_ONLY,
                score=0,
                selection_kind=kind,
                selection_label=label,
                semantic_key=sem_key,
                experience_id=exp_id,
                broad_recall_categories=matched_parents,
            )

        return InterestMatchResult(
            classification=InterestMatchClassification.UNVERIFIED,
            score=0,
            selection_kind=kind,
            selection_label=label,
            semantic_key=sem_key,
            experience_id=exp_id,
        )

    # kind == "custom": preserve verbatim semantics, NEVER certify via broad families.
    norm_label = normalize_text(label)
    if norm_label and _term_matches_surfaces(norm_label, exact_tags, tokens, full_text):
        return InterestMatchResult(
            classification=InterestMatchClassification.VERIFIED_SPECIFIC,
            score=100,
            selection_kind=kind,
            selection_label=label,
            matched_terms=(norm_label,),
        )
    sig_tokens = [
        tok
        for tok in tokenize_normalized(norm_label)
        if len(tok) >= 2 and tok not in _STOPWORDS
    ]
    if sig_tokens and all(tok in tokens or tok in exact_tags for tok in sig_tokens):
        return InterestMatchResult(
            classification=InterestMatchClassification.VERIFIED_SPECIFIC,
            score=100,
            selection_kind=kind,
            selection_label=label,
            matched_terms=tuple(sig_tokens),
        )
    return InterestMatchResult(
        classification=InterestMatchClassification.UNVERIFIED,
        score=0,
        selection_kind=kind,
        selection_label=label,
    )


def evaluate_selection_match(
    selection: Mapping[str, Any] | str, place: PlaceEvidence
) -> InterestMatchResult:
    """Strictly evaluate one interest selection against a PlaceEvidence."""
    sel = normalize_selection(selection)
    exact_tags, tokens, full_text = _place_evidence_surfaces(place)
    return _evaluate_against_surfaces(
        sel,
        verified=bool(place.provenance.verified),
        exact_tags=exact_tags,
        tokens=tokens,
        full_text=full_text,
    )


def evaluate_commitment_selection_match(
    selection: Mapping[str, Any] | str, commitment: ProtectedCommitment
) -> InterestMatchResult:
    """Evaluate one interest selection against an existing ProtectedCommitment."""
    sel = normalize_selection(selection)
    exact_tags, tokens, full_text = _commitment_evidence_surfaces(commitment)
    return _evaluate_against_surfaces(
        sel,
        verified=True,
        exact_tags=exact_tags,
        tokens=tokens,
        full_text=full_text,
    )


def build_candidate_search_hints(
    brief: TripPlanningBrief,
) -> tuple[CandidateSearchHint, ...]:
    """Derive deterministic candidate search hints from submitted member preferences.

    - Unsubmitted members and empty soft preferences contribute zero hints.
    - Specific destination experiences produce specific query terms derived from
      catalog semantics/aliases AND keep ``parent_categories`` strictly separated
      as secondary ``recall_categories`` (``certifies_coverage_from_recall_categories=False``).
    - Custom interests preserve verbatim query text without inventing broad categories.
    - Legacy trips with only string ``interests`` degrade cleanly to general hints.
    """
    hints: list[CandidateSearchHint] = []
    seen_keys: set[tuple[str, str]] = set()

    for profile in brief.member_preferences:
        if not profile.submitted:
            continue
        for sel in member_interest_selections(profile):
            key = selection_identity_key(sel)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            kind = sel["kind"]
            label = sel["label"]
            parents = tuple(sel.get("parent_categories") or ())
            recall_cats = tuple(
                dict.fromkeys(
                    _PARENT_TO_RECALL_CATEGORY[p]
                    for p in parents
                    if p in _PARENT_TO_RECALL_CATEGORY
                )
            )

            if kind == "destination_experience":
                specific_terms = _specific_terms_for_experience(sel)
                queries: list[str] = [label]
                for kw in specific_terms:
                    # Prefer human-readable search terms over internal IDs/slugs
                    if "." in kw or "_" in kw:
                        continue
                    if kw.casefold() != label.casefold() and kw not in queries:
                        queries.append(kw)
                    if len(queries) >= 5:
                        break
                hints.append(
                    CandidateSearchHint(
                        selection_kind=kind,
                        label=label,
                        semantic_key=sel.get("semantic_key"),
                        experience_id=sel.get("experience_id"),
                        destination_key=sel.get("destination_key"),
                        specific_queries=tuple(queries),
                        recall_categories=recall_cats,
                        certifies_coverage_from_recall_categories=False,
                    )
                )
            elif kind == "custom":
                hints.append(
                    CandidateSearchHint(
                        selection_kind=kind,
                        label=label,
                        specific_queries=(label,),
                        recall_categories=(),
                        certifies_coverage_from_recall_categories=False,
                    )
                )
            else:
                gen_cat = _PARENT_TO_RECALL_CATEGORY.get(label.casefold())
                hints.append(
                    CandidateSearchHint(
                        selection_kind="general",
                        label=label,
                        specific_queries=(label,),
                        recall_categories=(gen_cat,) if gen_cat else (),
                        certifies_coverage_from_recall_categories=False,
                    )
                )

    return tuple(hints)


@dataclass(frozen=True)
class BriefCandidateSearchResult:
    """Deterministic candidate retrieval result separating specific hits from broad recall."""

    hints: tuple[CandidateSearchHint, ...]
    specific_queries_used: tuple[str, ...]
    recall_categories_used: tuple[str, ...]
    candidates: tuple[PlaceEvidence, ...]
    specific_candidate_ids: tuple[str, ...]
    broad_recall_only_candidate_ids: tuple[str, ...]
    candidate_classifications: dict[str, tuple[InterestMatchResult, ...]]


def search_candidates_for_brief(
    place_reader: Any,
    brief: TripPlanningBrief,
    *,
    limit: int = 12,
    include_broad_recall: bool = True,
) -> BriefCandidateSearchResult:
    """Query a PlaceEvidenceReader deterministically using structured experience hints.

    Zero paid calls: operates strictly on the supplied ``place_reader`` (local cache
    or deterministic in-memory fixture). Broad recall candidates are returned in
    ``candidates`` for optional exploration, but are explicitly tracked in
    ``broad_recall_only_candidate_ids`` and NEVER certified as covering a specific
    experience.
    """
    hints = build_candidate_search_hints(brief)
    specific_queries_used: list[str] = []
    recall_categories_used: list[str] = []
    by_id: dict[str, PlaceEvidence] = {}
    specific_ids: list[str] = []

    for hint in hints:
        for query in hint.specific_queries:
            if query not in specific_queries_used:
                specific_queries_used.append(query)
            found = place_reader.search_places(
                destination=brief.destination, query=query, limit=limit
            )
            for place in found:
                by_id.setdefault(place.place_id, place)
                if place.place_id not in specific_ids:
                    specific_ids.append(place.place_id)

    if include_broad_recall:
        for hint in hints:
            for category in hint.recall_categories:
                if category not in recall_categories_used:
                    recall_categories_used.append(category)
                found = place_reader.search_places(
                    destination=brief.destination, category=category, limit=limit
                )
                for place in found:
                    by_id.setdefault(place.place_id, place)

    all_selections: list[dict[str, Any]] = []
    seen_sel: set[tuple[str, str]] = set()
    for profile in brief.member_preferences:
        if not profile.submitted:
            continue
        for sel in member_interest_selections(profile):
            key = selection_identity_key(sel)
            if key not in seen_sel:
                seen_sel.add(key)
                all_selections.append(sel)

    classifications: dict[str, tuple[InterestMatchResult, ...]] = {}
    verified_specific_ids: list[str] = []
    broad_recall_only_ids: list[str] = []

    for pid, place in by_id.items():
        results = tuple(evaluate_selection_match(sel, place) for sel in all_selections)
        classifications[pid] = results
        if any(r.certified for r in results):
            verified_specific_ids.append(pid)
        elif any(
            r.classification is InterestMatchClassification.BROAD_RECALL_ONLY
            for r in results
        ):
            broad_recall_only_ids.append(pid)

    # Order certified matches first, then other specific hits, then broad recall candidates.
    def _rank(place: PlaceEvidence) -> tuple[int, str]:
        results = classifications.get(place.place_id, ())
        best_score = max((r.score for r in results), default=0)
        is_broad = any(
            r.classification is InterestMatchClassification.BROAD_RECALL_ONLY
            for r in results
        )
        return (-best_score, 0 if place.place_id in specific_ids else (1 if is_broad else 2), place.place_id)

    ordered = tuple(sorted(by_id.values(), key=_rank))[: max(1, limit)]
    ordered_ids = {p.place_id for p in ordered}
    return BriefCandidateSearchResult(
        hints=hints,
        specific_queries_used=tuple(specific_queries_used),
        recall_categories_used=tuple(recall_categories_used),
        candidates=ordered,
        specific_candidate_ids=tuple(pid for pid in verified_specific_ids if pid in ordered_ids),
        broad_recall_only_candidate_ids=tuple(
            pid for pid in broad_recall_only_ids if pid in ordered_ids
        ),
        candidate_classifications={
            pid: classifications[pid] for pid in ordered_ids if pid in classifications
        },
    )
