"""Server-owned fractional ordering primitives for Collaborative Workspace cards.

The package generates ASCII Base62 keys.  PostgreSQL stores those keys using
the bytewise ``C`` collation and browser clients must compare them with native
string comparison, never locale-aware collation.
"""

from __future__ import annotations

from fractional_indexing import FIError, generate_key_between, generate_n_keys_between, validate_order_key


MAX_POSITION_KEY_LENGTH = 128


class PositionKeyError(ValueError):
    """Raised when a persisted or requested ordering key is unsafe."""


def validate_position_key(key: str) -> str:
    if not isinstance(key, str) or len(key) > MAX_POSITION_KEY_LENGTH:
        raise PositionKeyError("Invalid fractional position key length")
    try:
        validate_order_key(key)
    except (FIError, TypeError, ValueError) as exc:
        raise PositionKeyError("Invalid fractional position key") from exc
    return key


def key_between(before: str | None, after: str | None) -> str:
    """Generate one bounded key strictly between validated ordered anchors."""

    if before is not None:
        validate_position_key(before)
    if after is not None:
        validate_position_key(after)
    if before is not None and after is not None and before >= after:
        raise PositionKeyError("Ordering anchors must be strictly increasing")
    try:
        key = generate_key_between(before, after)
    except (FIError, TypeError, ValueError) as exc:
        raise PositionKeyError("Could not generate a fractional position key") from exc
    return validate_position_key(key)


def evenly_spaced_keys(count: int) -> tuple[str, ...]:
    """Generate deterministic keys for initialization or explicit rebalance."""

    if count < 0:
        raise PositionKeyError("Card count cannot be negative")
    try:
        keys = generate_n_keys_between(None, None, count)
    except (FIError, TypeError, ValueError) as exc:
        raise PositionKeyError("Could not generate fractional position keys") from exc
    return tuple(validate_position_key(key) for key in keys)
