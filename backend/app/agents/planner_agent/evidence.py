"""Fact-level evidence store, grounding verification, and conflict resolution (PA-02A).

Design invariants:
- Server-minted evidence IDs and UTC retrieval timestamps: the LLM cannot forge
  a ``source_evidence_id``, original URL, or provider attribution.
- Candidate facts submitted by the model are checked against the actual stored
  source text: if ``supporting_excerpt`` is not actually grounded in the stored
  artifact, the fact cannot be recorded as ``SUPPORTED``.
- Conflict resolution is NOT naive last-write-wins: independent sources with
  conflicting values are compared by source authority for the fact type and
  publication recency; unresolved conflicts are preserved as ``CONFLICTING``
  and exposed to both the Agent and the independent Validator.
- No uncalibrated numeric confidence scores.
"""

from __future__ import annotations

import uuid
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from .contracts import (
    EvidenceStatus,
    ExtractedPage,
    FactEvidence,
    PlaceEvidence,
    SourceConflict,
    VerificationLevel,
    WebSearchHit,
)
from .security import canonicalize_url
from .semantic_verification import verify_candidate_fact_semantics

_OFFICIAL_FACT_TYPES = frozenset(
    {"price", "opening_hours", "reservation", "accessibility", "policy"}
)
_REVIEW_HOST_MARKERS = (
    "tripadvisor.",
    "yelp.",
    "reddit.com",
    "quora.com",
    "blogspot.",
    "medium.com",
    "wordpress.",
)


def normalize_price_value(
    value: Any, *, currency: str | None = None, unit: str | None = None,
    audience: str | None = None, applicable_date: str | None = None,
    applicable_days: str | None = None, is_free: bool | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Validate exact/range price shape before provenance or duplicate matching."""
    metadata = dict(currency=currency, unit=unit, audience=audience,
                    applicable_date=applicable_date, applicable_days=applicable_days,
                    is_free=is_free)
    if isinstance(value, dict):
        allowed = {"amount", "min", "max", *metadata}
        if set(value) - allowed:
            raise ValueError("invalid_fact_value: unsupported price fields")
        if "amount" in value and ("min" in value or "max" in value):
            raise ValueError("invalid_fact_value: exact price conflicts with range")
        for key in metadata:
            inner = value.get(key)
            outer = metadata[key]
            if inner is not None and outer is not None and inner != outer:
                raise ValueError(f"conflicting_fact_metadata: {key}")
            if inner is not None:
                metadata[key] = inner
        if "amount" in value:
            value = value["amount"]
        elif "min" in value and "max" in value:
            value = {"min": value["min"], "max": value["max"]}
        else:
            raise ValueError("invalid_fact_value: price amount or complete range required")
    numbers = (value.values() if isinstance(value, dict) else (value,))
    for number in numbers:
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or number < 0:
            raise ValueError("invalid_fact_value: price must be finite and non-negative")
    if isinstance(value, dict) and value["min"] > value["max"]:
        raise ValueError("invalid_fact_value: price range minimum exceeds maximum")
    return value, metadata


@dataclass
class _StoredRawSource:
    evidence_id: str
    source_provider: str
    original_url: str
    canonical_url: str
    retrieval_timestamp: str
    searchable_text: str
    published_at: str | None = None
    authority: int | None = None


@dataclass
class EvidenceStore:
    """Run-scoped fact-level evidence & research artifact store."""

    def invalidate_places(self, place_ids):
        self.invalidated_place_ids = self.invalidated_place_ids.union(place_ids)

    def is_place_eligible(self, place_id: str | None) -> bool:
        return bool(place_id) and place_id not in self.invalidated_place_ids

    web_hits_by_id: dict[str, WebSearchHit] = field(default_factory=dict)
    pages_by_id: dict[str, ExtractedPage] = field(default_factory=dict)
    facts_by_id: dict[str, FactEvidence] = field(default_factory=dict)
    conflicts_by_id: dict[str, SourceConflict] = field(default_factory=dict)
    unresolved_gaps: list[str] = field(default_factory=list)
    _raw_sources: dict[str, _StoredRawSource] = field(default_factory=dict)
    # Historical verification remains intact when identity evidence conflicts.
    # Replaced atomically by the router under its exact-resolution lock.
    invalidated_place_ids: frozenset[str] = field(default_factory=frozenset)

    def register_web_hit(
        self,
        *,
        title: str,
        url: str,
        snippet: str,
        source_provider: str,
        summary: str = "",
        published_at: str | None = None,
        authority: int | None = None,
        also_returned_by: tuple[str, ...] = (),
    ) -> WebSearchHit:
        now_iso = datetime.now(timezone.utc).isoformat()
        ev_id = f"ev-web-{uuid.uuid4().hex[:10]}"
        canon = canonicalize_url(url)
        hit = WebSearchHit(
            evidence_id=ev_id,
            title=title,
            url=url,
            canonical_url=canon,
            snippet=snippet,
            summary=summary,
            source_provider=source_provider,
            retrieval_timestamp=now_iso,
            published_at=published_at,
            authority=authority,
            also_returned_by=also_returned_by,
        )
        self.web_hits_by_id[ev_id] = hit
        self._raw_sources[ev_id] = _StoredRawSource(
            evidence_id=ev_id,
            source_provider=source_provider,
            original_url=url,
            canonical_url=canon,
            retrieval_timestamp=now_iso,
            searchable_text=f"{title}\n{snippet}\n{summary}",
            published_at=published_at,
            authority=authority,
        )
        return hit

    def register_extracted_page(
        self,
        *,
        url: str,
        title: str,
        content_excerpt: str,
        source_provider: str,
        truncated: bool = False,
    ) -> ExtractedPage:
        now_iso = datetime.now(timezone.utc).isoformat()
        ev_id = f"ev-page-{uuid.uuid4().hex[:10]}"
        canon = canonicalize_url(url)
        page = ExtractedPage(
            evidence_id=ev_id,
            url=url,
            canonical_url=canon,
            title=title,
            content_excerpt=content_excerpt,
            source_provider=source_provider,
            retrieval_timestamp=now_iso,
            truncated=truncated,
        )
        self.pages_by_id[ev_id] = page
        self._raw_sources[ev_id] = _StoredRawSource(
            evidence_id=ev_id,
            source_provider=source_provider,
            original_url=url,
            canonical_url=canon,
            retrieval_timestamp=now_iso,
            searchable_text=f"{title}\n{content_excerpt}",
        )
        return page

    def register_place_source(self, place: PlaceEvidence) -> str:
        """Register a verified PlaceEvidence record so facts can cite it."""
        ev_id = f"ev-place-{place.place_id}"
        if ev_id not in self._raw_sources:
            now_iso = place.provenance.retrieved_at_iso or datetime.now(timezone.utc).isoformat()
            text_parts = [
                place.name,
                place.address or "",
                place.opening_hours_text or "",
                f"price:{place.price_per_person}" if place.price_per_person is not None else "",
                " ".join(place.tags),
                " ".join(place.dietary_tags),
            ]
            self._raw_sources[ev_id] = _StoredRawSource(
                evidence_id=ev_id,
                source_provider=place.provenance.source.value,
                original_url=place.provenance.source_ref,
                canonical_url=place.provenance.source_ref,
                retrieval_timestamp=now_iso,
                searchable_text="\n".join(p for p in text_parts if p),
                authority=3,
            )
        return ev_id

    def record_candidate_fact(
        self,
        *,
        subject_place_id: str,
        fact_type: str,
        value: Any,
        source_evidence_id: str | None,
        supporting_excerpt: str,
        is_estimate: bool = False,
        applicable_date: str | None = None,
        currency: str | None = None,
        unit: str | None = None,
        audience: str | None = None,
        applicable_days: str | None = None,
        is_free: bool | None = None,
        subject_entity_name: str | None = None,
        verified_entity_names: tuple[str, ...] = (),
        entity_identity_verified: bool = True,
    ) -> tuple[FactEvidence, str]:
        """Programmatically verify a model-submitted fact through 3 layers (PA-02B B02).

        Layer 1 (Provenance): ``source_evidence_id`` must exist in this run's store.
        Layer 2 (Citation): ``supporting_excerpt`` must exist in the stored raw text.
        Layer 3 (Semantic & Applicability): numeric, currency, audience, unit,
            free-vs-unknown, polarity, and entity checks determine
            ``VerificationLevel``.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        fact_id = f"ev-fact-{uuid.uuid4().hex[:10]}"
        norm_type = fact_type.strip().casefold()
        if norm_type == "price":
            value, metadata = normalize_price_value(
                value, currency=currency, unit=unit, audience=audience,
                applicable_date=applicable_date, applicable_days=applicable_days,
                is_free=is_free,
            )
            currency, unit, audience = metadata["currency"], metadata["unit"], metadata["audience"]
            applicable_date, applicable_days, is_free = (
                metadata["applicable_date"], metadata["applicable_days"], metadata["is_free"]
            )

        if is_estimate:
            fact = FactEvidence(
                evidence_id=fact_id,
                subject_place_id=subject_place_id,
                fact_type=norm_type,
                value=value,
                source_provider="planner_estimate",
                original_source_url="estimate://planner",
                retrieval_timestamp=now_iso,
                supporting_excerpt=supporting_excerpt.strip(),
                status=EvidenceStatus.ESTIMATED,
                applicable_date=applicable_date,
                currency=currency,
                unit=unit,
                source_evidence_id=source_evidence_id,
                verification_level=VerificationLevel.UNVERIFIED,
                verification_notes=("Explicit planning estimate; not eligible for strict constraint pass.",),
                audience=audience,
                applicable_days=applicable_days,
                subject_entity_name=subject_entity_name,
                is_free=is_free,
            )
            self.facts_by_id[fact_id] = fact
            return fact, "Recorded as estimated assumption (not verified evidence)."

        raw = self._raw_sources.get(source_evidence_id or "")
        if raw is None:
            fact = FactEvidence(
                evidence_id=fact_id,
                subject_place_id=subject_place_id,
                fact_type=norm_type,
                value=value,
                source_provider="unverified",
                original_source_url="unverified://missing_source",
                retrieval_timestamp=now_iso,
                supporting_excerpt=supporting_excerpt.strip(),
                status=EvidenceStatus.UNKNOWN,
                applicable_date=applicable_date,
                currency=currency,
                unit=unit,
                source_evidence_id=source_evidence_id,
                verification_level=VerificationLevel.UNVERIFIED,
                verification_notes=("Cited source_evidence_id does not exist in workspace.",),
                audience=audience,
                applicable_days=applicable_days,
                subject_entity_name=subject_entity_name,
                is_free=is_free,
            )
            self.facts_by_id[fact_id] = fact
            return (
                fact,
                "Rejected as supported: cited source_evidence_id does not exist in this run's workspace; downgraded to unknown.",
            )

        excerpt_clean = supporting_excerpt.strip()
        if not excerpt_clean or not _excerpt_grounded_in_source(excerpt_clean, raw.searchable_text):
            fact = FactEvidence(
                evidence_id=fact_id,
                subject_place_id=subject_place_id,
                fact_type=norm_type,
                value=value,
                source_provider=raw.source_provider,
                original_source_url=raw.original_url,
                retrieval_timestamp=raw.retrieval_timestamp,
                source_published_at=raw.published_at,
                supporting_excerpt=excerpt_clean,
                status=EvidenceStatus.UNKNOWN,
                applicable_date=applicable_date,
                currency=currency,
                unit=unit,
                source_evidence_id=raw.evidence_id,
                verification_level=VerificationLevel.UNVERIFIED,
                verification_notes=("Supporting excerpt not found in retrieved raw text.",),
                audience=audience,
                applicable_days=applicable_days,
                subject_entity_name=subject_entity_name,
                is_free=is_free,
            )
            self.facts_by_id[fact_id] = fact
            return (
                fact,
                "Rejected as supported: supporting_excerpt was not found in the retrieved source text; downgraded to unknown.",
            )

        # Layer 3: Deterministic semantic & applicability verification (B02 + FIX-01)
        ver_level, ver_notes = verify_candidate_fact_semantics(
            fact_type=norm_type,
            value=value,
            supporting_excerpt=excerpt_clean,
            full_source_text=raw.searchable_text,
            currency=currency,
            unit=unit,
            audience=audience,
            applicable_date=applicable_date,
            applicable_days=applicable_days,
            is_free=is_free,
            subject_entity_name=subject_entity_name,
            verified_entity_names=verified_entity_names,
            entity_identity_verified=entity_identity_verified,
        )

        candidate = FactEvidence(
            evidence_id=fact_id,
            subject_place_id=subject_place_id,
            fact_type=norm_type,
            value=value,
            source_provider=raw.source_provider,
            original_source_url=raw.original_url,
            retrieval_timestamp=raw.retrieval_timestamp,
            source_published_at=raw.published_at,
            supporting_excerpt=excerpt_clean,
            status=EvidenceStatus.SUPPORTED,
            applicable_date=applicable_date,
            currency=currency,
            unit=unit,
            source_evidence_id=raw.evidence_id,
            verification_level=ver_level,
            verification_notes=ver_notes,
            audience=audience,
            applicable_days=applicable_days,
            subject_entity_name=subject_entity_name,
            is_free=is_free,
        )
        return self._store_with_conflict_check(candidate, raw)

    def _store_with_conflict_check(
        self, candidate: FactEvidence, candidate_raw: _StoredRawSource
    ) -> tuple[FactEvidence, str]:
        peers = [
            f
            for f in self.facts_by_id.values()
            if f.subject_place_id == candidate.subject_place_id
            and f.fact_type == candidate.fact_type
            and _applicability_overlaps(f, candidate)
            and f.status in {EvidenceStatus.SUPPORTED, EvidenceStatus.CONFLICTING}
        ]
        disagreeing = [
            f for f in peers if _normalize_value(f.value) != _normalize_value(candidate.value)
        ]
        if not disagreeing:
            self.facts_by_id[candidate.evidence_id] = candidate
            return candidate, (
                f"Recorded as supported fact (verification_level={candidate.verification_level.value})."
            )

        # Context-aware resolution:
        # 1. Higher verification level (e.g. CONSTRAINT_ELIGIBLE vs SOURCE_CITED)
        # 2. Higher source authority for this fact type (never blindly trusting .org/.edu)
        # 3. Same authority with strictly newer publication timestamp
        cand_rank = _source_authority_rank(
            fact_type=candidate.fact_type,
            url=candidate.original_source_url,
            authority=candidate_raw.authority,
            verification_level=candidate.verification_level,
        )
        unresolved: list[FactEvidence] = []
        superseded: list[FactEvidence] = []
        for peer in disagreeing:
            peer_raw = self._raw_sources.get(peer.source_evidence_id or "")
            peer_rank = _source_authority_rank(
                fact_type=peer.fact_type,
                url=peer.original_source_url,
                authority=peer_raw.authority if peer_raw else None,
                verification_level=peer.verification_level,
            )
            if cand_rank > peer_rank:
                superseded.append(peer)
                continue
            if (
                cand_rank == peer_rank
                and candidate.source_published_at
                and peer.source_published_at
                and candidate.source_published_at > peer.source_published_at
            ):
                superseded.append(peer)
                continue
            unresolved.append(peer)

        if not unresolved:
            self.facts_by_id[candidate.evidence_id] = candidate
            # Resolve any prior active conflicts that involved only superseded peers!
            superseded_ids = {p.evidence_id for p in superseded}
            for peer in superseded:
                if peer.status is EvidenceStatus.CONFLICTING:
                    self.facts_by_id[peer.evidence_id] = FactEvidence(
                        **{**peer.__dict__, "status": EvidenceStatus.UNKNOWN}
                    )
            for cid, conflict in list(self.conflicts_by_id.items()):
                if (
                    not conflict.resolved
                    and conflict.subject_place_id == candidate.subject_place_id
                    and conflict.fact_type == candidate.fact_type
                    and set(conflict.evidence_ids) <= superseded_ids
                ):
                    self.conflicts_by_id[cid] = SourceConflict(
                        **{
                            **conflict.__dict__,
                            "resolved": True,
                            "resolved_by_evidence_id": candidate.evidence_id,
                            "resolution_reason": (
                                "Resolved by higher-authority or newer verified evidence."
                            ),
                        }
                    )
            return (
                candidate,
                "Recorded as supported fact; superseded lower-authority/older conflicting evidence.",
            )

        # Preserve unresolved conflict honestly!
        conflicting_candidate = FactEvidence(
            **{**candidate.__dict__, "status": EvidenceStatus.CONFLICTING}
        )
        self.facts_by_id[conflicting_candidate.evidence_id] = conflicting_candidate
        involved_ids = [conflicting_candidate.evidence_id]
        for peer in unresolved:
            updated_peer = FactEvidence(
                **{**peer.__dict__, "status": EvidenceStatus.CONFLICTING}
            )
            self.facts_by_id[peer.evidence_id] = updated_peer
            involved_ids.append(peer.evidence_id)

        conflict_id = f"conflict-{uuid.uuid4().hex[:8]}"
        self.conflicts_by_id[conflict_id] = SourceConflict(
            conflict_id=conflict_id,
            subject_place_id=candidate.subject_place_id,
            fact_type=candidate.fact_type,
            applicable_date=candidate.applicable_date,
            evidence_ids=tuple(involved_ids),
            summary=(
                f"Unresolved conflict on {candidate.subject_place_id}.{candidate.fact_type}: "
                f"conflicting values across {len(involved_ids)} sources."
            ),
            resolved=False,
        )
        return (
            conflicting_candidate,
            f"Unresolved source conflict detected ({conflict_id}); marked conflicting.",
        )

    def query(
        self,
        *,
        subject_place_id: str | None = None,
        fact_type: str | None = None,
        evidence_id: str | None = None,
        source_provider: str | None = None,
        applicable_date: str | None = None,
        unresolved_only: bool = False,
        limit: int = 10,
        cursor: int = 0,
    ) -> dict[str, Any]:
        """Selective, bounded, paginated retrieval over run-scoped evidence (PA-02C C02)."""
        if evidence_id:
            if evidence_id in self.facts_by_id:
                return {"facts": [_serialize_fact(self.facts_by_id[evidence_id])], "has_more": False}
            if evidence_id in self.web_hits_by_id:
                hit = self.web_hits_by_id[evidence_id]
                return {"web_hits": [_serialize_hit(hit)], "has_more": False}
            if evidence_id in self.pages_by_id:
                page = self.pages_by_id[evidence_id]
                return {"pages": [_serialize_page(page)], "has_more": False}
            return {"status": "not_found", "evidence_id": evidence_id, "has_more": False}

        facts = list(self.facts_by_id.values())
        if subject_place_id:
            facts = [f for f in facts if f.subject_place_id == subject_place_id]
        if fact_type:
            ft = fact_type.strip().casefold()
            facts = [f for f in facts if f.fact_type == ft]
        if source_provider:
            sp = source_provider.strip().casefold()
            facts = [f for f in facts if f.source_provider.casefold() == sp]
        if applicable_date:
            ad = applicable_date.strip()
            facts = [
                f for f in facts if not f.applicable_date or f.applicable_date == ad
            ]
        if unresolved_only:
            facts = [
                f
                for f in facts
                if f.status in {EvidenceStatus.UNKNOWN, EvidenceStatus.CONFLICTING}
            ]

        total_facts = len(facts)
        bounded_limit = max(1, min(limit, 30))
        start = max(0, cursor)
        page_facts = facts[start : start + bounded_limit]
        has_more = (start + bounded_limit) < total_facts
        next_cursor = (start + bounded_limit) if has_more else None

        conflicts = list(self.conflicts_by_id.values())
        if subject_place_id:
            conflicts = [c for c in conflicts if c.subject_place_id == subject_place_id]
        if fact_type:
            ft = fact_type.strip().casefold()
            conflicts = [c for c in conflicts if c.fact_type == ft]
        if unresolved_only:
            conflicts = [c for c in conflicts if not c.resolved]

        return {
            "total_fact_count": total_facts,
            "fact_count": len(page_facts),
            "cursor": start,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "facts": [_serialize_fact(f) for f in page_facts],
            "conflict_count": len(conflicts),
            "conflicts": [
                {
                    "conflict_id": c.conflict_id,
                    "subject_place_id": c.subject_place_id,
                    "fact_type": c.fact_type,
                    "applicable_date": c.applicable_date,
                    "evidence_ids": list(c.evidence_ids),
                    "resolved": c.resolved,
                    "resolved_by_evidence_id": c.resolved_by_evidence_id,
                    "summary": c.summary,
                }
                for c in conflicts[:bounded_limit]
            ],
            "unresolved_gaps": list(self.unresolved_gaps[:bounded_limit]),
        }

    def conflicting_facts_for(
        self, *, subject_place_id: str, fact_type: str
    ) -> tuple[FactEvidence, ...]:
        ft = fact_type.strip().casefold()
        return tuple(
            f
            for f in self.facts_by_id.values()
            if f.subject_place_id == subject_place_id
            and f.fact_type == ft
            and f.status is EvidenceStatus.CONFLICTING
        )


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.casefold().split())


def _excerpt_grounded_in_source(excerpt: str, source_text: str) -> bool:
    return _normalize_whitespace(excerpt) in _normalize_whitespace(source_text)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip().casefold()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), 4)
    return value


def _applicability_overlaps(a: FactEvidence, b: FactEvidence) -> bool:
    """Return True only when two facts apply to overlapping conditions."""
    if a.applicable_date and b.applicable_date and a.applicable_date != b.applicable_date:
        return False
    if a.applicable_days and b.applicable_days:
        ad, bd = a.applicable_days.strip().casefold(), b.applicable_days.strip().casefold()
        if ad != bd and "daily" not in {ad, bd}:
            return False
    if a.audience and b.audience:
        aa, ba = a.audience.strip().casefold(), b.audience.strip().casefold()
        if aa != ba and "general" not in {aa, ba}:
            return False
    if a.unit and b.unit and a.unit.strip().casefold() != b.unit.strip().casefold():
        return False
    return True


def _source_authority_rank(
    *,
    fact_type: str,
    url: str,
    authority: int | None,
    verification_level: VerificationLevel = VerificationLevel.SOURCE_CITED,
) -> tuple[int, int]:
    """Rank (verification_tier, source_tier) without blindly trusting .org/.edu suffixes."""
    ver_tier = {
        VerificationLevel.UNVERIFIED: 0,
        VerificationLevel.SOURCE_CITED: 1,
        VerificationLevel.SEMANTICALLY_VERIFIED: 2,
        VerificationLevel.CONSTRAINT_ELIGIBLE: 3,
    }[verification_level]
    host = (urlparse(url).hostname or "").lower()
    if fact_type in _OFFICIAL_FACT_TYPES:
        if any(marker in host for marker in _REVIEW_HOST_MARKERS):
            source_tier = 1
        elif authority is not None and authority >= 4:
            # Auxiliary search-provider signal only, never .org/.edu suffix alone
            source_tier = 3
        else:
            source_tier = 2
    else:
        source_tier = 2 if (authority is not None and authority >= 4) else 1
    return (ver_tier, source_tier)


def _serialize_fact(f: FactEvidence) -> dict[str, Any]:
    return {
        "evidence_id": f.evidence_id,
        "subject_place_id": f.subject_place_id,
        "fact_type": f.fact_type,
        "value": f.value,
        "status": f.status.value,
        "verification_level": f.verification_level.value,
        "verification_notes": list(f.verification_notes),
        "source_provider": f.source_provider,
        "original_source_url": f.original_source_url,
        "retrieval_timestamp": f.retrieval_timestamp,
        "source_published_at": f.source_published_at,
        "supporting_excerpt": f.supporting_excerpt,
        "applicable_date": f.applicable_date,
        "applicable_days": f.applicable_days,
        "audience": f.audience,
        "currency": f.currency,
        "unit": f.unit,
        "source_evidence_id": f.source_evidence_id,
    }


def _serialize_hit(h: WebSearchHit) -> dict[str, Any]:
    return {
        "evidence_id": h.evidence_id,
        "title": h.title,
        "url": h.url,
        "canonical_url": h.canonical_url,
        "snippet": h.snippet,
        "source_provider": h.source_provider,
        "retrieval_timestamp": h.retrieval_timestamp,
        "published_at": h.published_at,
        "also_returned_by": list(h.also_returned_by),
    }


def _serialize_page(p: ExtractedPage) -> dict[str, Any]:
    return {
        "evidence_id": p.evidence_id,
        "url": p.url,
        "canonical_url": p.canonical_url,
        "title": p.title,
        "content_excerpt": p.content_excerpt,
        "source_provider": p.source_provider,
        "retrieval_timestamp": p.retrieval_timestamp,
        "truncated": p.truncated,
    }
