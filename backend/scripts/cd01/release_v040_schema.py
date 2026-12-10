"""Controlled production-schema decision for the V040 daily release entry point.

This deliberately has only three outcomes: an already-compatible V040 catalog
is verified without mutation, the recognized v0.3.5 head is migrated forward
only with the explicit disposal authorization, and every other catalog fails
closed.  It never stamps, downgrades, or guesses a recovery path.
"""

from __future__ import annotations

import argparse
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool


V035_HEAD = "d4e5f6a7b8c9"
V040_HEAD = "e5f6a7b8c9d0"
DISPOSAL_ENV = "CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL"


class ReleaseSchemaError(RuntimeError):
    """The live catalog is not safe for the requested V040 release action."""


def decide_action(current_revision: str | None, *, destructive_opt_in: bool) -> str:
    if current_revision == V040_HEAD:
        return "verify-only"
    if current_revision == V035_HEAD:
        if not destructive_opt_in:
            raise ReleaseSchemaError(
                f"{V035_HEAD} requires explicit {DISPOSAL_ENV}=1 for the one-way V040 migration"
            )
        return "migrate-v035-to-v040"
    raise ReleaseSchemaError(
        "unrecognized or ahead Alembic revision "
        f"{current_revision or 'none'}; refuse to stamp, downgrade, or deploy"
    )


def current_revision(database_url: str) -> str | None:
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--alembic-config", default="alembic.ini")
    parser.add_argument("--apply", action="store_true", help="perform the authorized forward migration")
    args = parser.parse_args()
    if not args.database_url:
        raise SystemExit("DATABASE_URL is required")

    allowed = os.getenv(DISPOSAL_ENV, "").strip().lower() in {"1", "true", "yes", "on"}
    before = current_revision(args.database_url)
    action = decide_action(before, destructive_opt_in=allowed)
    if action == "verify-only":
        print(f"V040 schema action: verify-only ({V040_HEAD})")
        return
    if not args.apply:
        raise SystemExit("migration required; rerun with --apply only in an approved maintenance window")

    config = Config(args.alembic_config)
    command.upgrade(config, V040_HEAD)
    after = current_revision(args.database_url)
    if after != V040_HEAD:
        raise SystemExit(f"V040 migration did not reach {V040_HEAD}; found {after or 'none'}")
    print(f"V040 schema action: migrated {V035_HEAD} -> {V040_HEAD}")


if __name__ == "__main__":
    main()
