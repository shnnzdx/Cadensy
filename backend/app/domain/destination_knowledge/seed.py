"""Idempotent seeders for public DestinationKnowledge and FxRate tables."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import DestinationKnowledge, FxRate
from .catalog_data import SEEDED_DESTINATIONS, build_ecb_cross_rates


def seed_destination_knowledge(db: Session) -> int:
    """Idempotently upsert the six seeded public city catalogs."""
    upserted = 0
    for entry in SEEDED_DESTINATIONS:
        existing = db.scalar(
            select(DestinationKnowledge).where(
                DestinationKnowledge.destination_key == entry["destination_key"]
            )
        )
        if existing is None:
            db.add(
                DestinationKnowledge(
                    destination_key=entry["destination_key"],
                    canonical_name=entry["canonical_name"],
                    country_code=entry["country_code"],
                    catalog_version=entry["catalog_version"],
                    experience_catalog=entry["experience_catalog"],
                    budget_guide=entry["budget_guide"],
                    as_of_date=entry["as_of_date"],
                    expires_at=entry["expires_at"],
                )
            )
        else:
            existing.canonical_name = entry["canonical_name"]
            existing.country_code = entry["country_code"]
            existing.catalog_version = entry["catalog_version"]
            existing.experience_catalog = entry["experience_catalog"]
            existing.budget_guide = entry["budget_guide"]
            existing.as_of_date = entry["as_of_date"]
            existing.expires_at = entry["expires_at"]
        upserted += 1
    db.flush()
    return upserted


def seed_fx_rates(db: Session) -> int:
    """Idempotently upsert the ECB reference FX cross-rate matrix."""
    upserted = 0
    for entry in build_ecb_cross_rates():
        existing = db.scalar(
            select(FxRate).where(
                FxRate.base_currency == entry["base_currency"],
                FxRate.quote_currency == entry["quote_currency"],
            )
        )
        if existing is None:
            db.add(
                FxRate(
                    base_currency=entry["base_currency"],
                    quote_currency=entry["quote_currency"],
                    rate=entry["rate"],
                    source_name=entry["source_name"],
                    source_url=entry["source_url"],
                    as_of_date=entry["as_of_date"],
                    expires_at=entry["expires_at"],
                )
            )
        else:
            existing.rate = entry["rate"]
            existing.source_name = entry["source_name"]
            existing.source_url = entry["source_url"]
            existing.as_of_date = entry["as_of_date"]
            existing.expires_at = entry["expires_at"]
        upserted += 1
    db.flush()
    return upserted


def ensure_public_destination_knowledge_seeded(db: Session) -> None:
    """Ensure the public reference tables are populated when completely empty.

    Only seeds when the table has zero rows so tests or operators that
    intentionally remove or modify specific rows (e.g. staleness/missing FX
    tests) are never overwritten.
    """
    has_dk = db.scalar(select(DestinationKnowledge.id).limit(1))
    if has_dk is None:
        seed_destination_knowledge(db)
    has_fx = db.scalar(select(FxRate.id).limit(1))
    if has_fx is None:
        seed_fx_rates(db)
