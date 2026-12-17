"""Small invalidation vocabulary shared by PostgreSQL and the SSE runtime."""

from __future__ import annotations

REALTIME_SCOPES = (
    "generation",
    "workspace",
    "members",
    "approvals",
    "comments",
    "changes",
    "change_requests",
    "updates",
    "presence",
)


def normalize_scopes(scopes: object) -> tuple[str, ...]:
    """Canonicalize a notification scope set, failing closed to Trip-wide."""
    if isinstance(scopes, str) or not isinstance(scopes, (list, tuple, set, frozenset)):
        return ("trip",)
    values = tuple(scopes)
    if not values or any(not isinstance(scope, str) for scope in values):
        return ("trip",)
    if "trip" in values:
        return ("trip",)
    if any(scope not in REALTIME_SCOPES for scope in values):
        return ("trip",)
    return tuple(scope for scope in REALTIME_SCOPES if scope in values)
