"""PE-10 Inference Protection: P1 public explanation granularity & P2 probing defense.

Design invariants:
- Never weaken hard-constraint enforcement to conceal a conflict.
- Never expose private numeric thresholds, member identities/slots, raw
  original_text, or private-member counts on public surfaces or in logs.
- Key rolling-window probing detection by (trip_id, actor_membership_id, category):
  normal edits behave normally; once >= 4 checks hit the same category within 120s
  (with at least one conflict), stop returning granular directional pass/fail cues,
  shift to proposing a feasible alternative (`probing_mitigated: True`), and emit
  an anonymized internal telemetry log (zero thresholds, raw values, or victim IDs).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import threading
import time
from typing import Callable, Mapping

from ..constraints.types import ConstraintKind

PROBING_LOGGER = logging.getLogger("cadensy.privacy.probing")

CATEGORY_BUDGET = "group_budget_range"
CATEGORY_DIETARY = "dietary_restriction"
CATEGORY_TIME_WINDOW = "time_window"
CATEGORY_WALKING = "walking_limit"
CATEGORY_AVAILABILITY = "availability"
CATEGORY_AVOID_TAG = "avoid_tag"

CATEGORY_LABELS: dict[str, str] = {
    CATEGORY_BUDGET: "group budget range",
    CATEGORY_DIETARY: "dietary restriction",
    CATEGORY_TIME_WINDOW: "time window",
    CATEGORY_WALKING: "walking limit",
    CATEGORY_AVAILABILITY: "availability window",
    CATEGORY_AVOID_TAG: "activity preference",
}

CODE_TO_CATEGORY: dict[str, str] = {
    ConstraintKind.BUDGET_CEILING.value: CATEGORY_BUDGET,
    ConstraintKind.BUDGET_CEILING.value.upper(): CATEGORY_BUDGET,
    "required_budget_exceeded": CATEGORY_BUDGET,
    "required_budget_currency_unverified": CATEGORY_BUDGET,
    "trip_total_unknown": CATEGORY_BUDGET,
    "BUDGET_UNVERIFIED": CATEGORY_BUDGET,
    "BUDGET_EXCEEDED": CATEGORY_BUDGET,
    "CURRENCY_CONVERSION_MISSING": CATEGORY_BUDGET,
    ConstraintKind.DIETARY.value: CATEGORY_DIETARY,
    ConstraintKind.DIETARY.value.upper(): CATEGORY_DIETARY,
    "dietary_evidence_missing": CATEGORY_DIETARY,
    ConstraintKind.TIME_WINDOW.value: CATEGORY_TIME_WINDOW,
    ConstraintKind.TIME_WINDOW.value.upper(): CATEGORY_TIME_WINDOW,
    ConstraintKind.WALK_LIMIT.value: CATEGORY_WALKING,
    ConstraintKind.WALK_LIMIT.value.upper(): CATEGORY_WALKING,
    "walking_distance_unknown": CATEGORY_WALKING,
    ConstraintKind.DATE_RANGE.value: CATEGORY_AVAILABILITY,
    ConstraintKind.DATE_RANGE.value.upper(): CATEGORY_AVAILABILITY,
    "AVAILABILITY_BLOCKED": CATEGORY_AVAILABILITY,
    ConstraintKind.AVOID_TAG.value: CATEGORY_AVOID_TAG,
    ConstraintKind.AVOID_TAG.value.upper(): CATEGORY_AVOID_TAG,
    "avoid_tag_evidence_missing": CATEGORY_AVOID_TAG,
}

FEASIBLE_ALTERNATIVES: dict[str, str] = {
    CATEGORY_BUDGET: (
        "Choose a lower-cost venue or adjust paid activities so the itinerary fits "
        "within the group budget range."
    ),
    CATEGORY_DIETARY: (
        "Select a dining option with verified compatible dietary choices for the group."
    ),
    CATEGORY_TIME_WINDOW: (
        "Move this activity to a mid-day or alternative time slot that fits the "
        "group's schedule window."
    ),
    CATEGORY_WALKING: (
        "Pick a nearby venue or reduce walking distance between stops on this day."
    ),
    CATEGORY_AVAILABILITY: (
        "Move this activity to a day within the group's shared availability window."
    ),
    CATEGORY_AVOID_TAG: (
        "Swap this stop for an alternative activity category that works for the whole group."
    ),
}

DEFAULT_FEASIBLE_ALTERNATIVE = (
    "Choose an alternative option that satisfies all confirmed group requirements."
)

# Non-directional message used once probing mitigation activates (P2).
# Deliberately omits directional pass/fail cues ("over budget", "under cap",
# "exceeds", "too high", "higher", "lower").
PROBING_MITIGATED_MESSAGE = (
    "Multiple rapid adjustments were made in this category. "
    "Try a feasible alternative that fits all group requirements."
)


def public_category_for_code(code: str | None) -> str | None:
    """Map an internal constraint or validation code to its public category."""
    if not code:
        return None
    direct = CODE_TO_CATEGORY.get(code)
    if direct is not None:
        return direct
    upper = code.upper()
    if upper in CODE_TO_CATEGORY:
        return CODE_TO_CATEGORY[upper]
    if "BUDGET" in upper or "CURRENCY" in upper:
        return CATEGORY_BUDGET
    if "DIETARY" in upper:
        return CATEGORY_DIETARY
    if "TIME_WINDOW" in upper:
        return CATEGORY_TIME_WINDOW
    if "WALK" in upper:
        return CATEGORY_WALKING
    if "DATE_RANGE" in upper or "AVAILABILITY" in upper:
        return CATEGORY_AVAILABILITY
    if "AVOID" in upper:
        return CATEGORY_AVOID_TAG
    return None


def feasible_alternative_for_category(category: str | None) -> str:
    """Return an actionable, privacy-safe feasible alternative for a category."""
    if category and category in FEASIBLE_ALTERNATIVES:
        return FEASIBLE_ALTERNATIVES[category]
    return DEFAULT_FEASIBLE_ALTERNATIVE


def public_finding_payload(
    code: str,
    safe_text: str,
    *,
    probing_mitigated: bool = False,
) -> dict[str, object]:
    """Return a public-safe finding dict with category + feasible alternative.

    Strictly omits affected_count, affected_member_count, member IDs, and thresholds.
    """
    category = public_category_for_code(code)
    alternative = feasible_alternative_for_category(category)
    payload: dict[str, object] = {
        "code": code,
        "text": PROBING_MITIGATED_MESSAGE if probing_mitigated else safe_text,
        "suggested_alternative": alternative,
    }
    if category is not None:
        payload["category"] = category
    if probing_mitigated:
        payload["probing_mitigated"] = True
    return payload


def probing_categories_for_patch(patch: Mapping[str, object] | None) -> tuple[str, ...]:
    """Identify threshold-bearing constraint categories touched by an edit patch."""
    if not patch:
        return ()
    categories: list[str] = []
    if "price_per_person" in patch:
        categories.append(CATEGORY_BUDGET)
    if "start_hour" in patch or "duration_min" in patch:
        categories.append(CATEGORY_TIME_WINDOW)
    if "day_date" in patch:
        categories.append(CATEGORY_AVAILABILITY)
    if "dietary_tags" in patch or "is_meal" in patch:
        categories.append(CATEGORY_DIETARY)
    if "tags" in patch:
        categories.append(CATEGORY_AVOID_TAG)
    return tuple(categories)


def _anonymized_hash(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class ProbingTelemetryEvent:
    """Anonymized internal probing telemetry (never exposed to group members)."""

    event: str
    trip_id_hash: str
    actor_hash: str
    category: str
    window_probe_count: int
    mitigation: str
    recorded_at: str

    def as_dict(self) -> dict[str, object]:
        return {
            "event": self.event,
            "trip_id_hash": self.trip_id_hash,
            "actor_hash": self.actor_hash,
            "category": self.category,
            "window_probe_count": self.window_probe_count,
            "mitigation": self.mitigation,
            "recorded_at": self.recorded_at,
        }


@dataclass(frozen=True)
class ProbingResult:
    """Result of evaluating a category edit/validation against the probing detector."""

    probing_mitigated: bool
    category: str
    window_probe_count: int
    message: str | None = None
    suggested_alternative: str | None = None


class ProbingDefenseTracker:
    """Lean, thread-safe rolling-window probing detector keyed by (trip_id, actor_id, category)."""

    def __init__(
        self,
        *,
        window_seconds: float = 120.0,
        probe_threshold: int = 4,
        clock: Callable[[], float] | None = None,
        max_telemetry: int = 256,
    ) -> None:
        self._window_seconds = window_seconds
        self._probe_threshold = probe_threshold
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str, str], deque[tuple[float, bool]]] = {}
        self._telemetry: deque[ProbingTelemetryEvent] = deque(maxlen=max_telemetry)

    def set_clock(self, clock: Callable[[], float] | None) -> None:
        """Inject a deterministic clock for tests (pass None to restore time.monotonic)."""
        with self._lock:
            self._clock = clock or time.monotonic

    def active_categories(self, *, trip_id: str, actor_membership_id: str) -> frozenset[str]:
        """Observe active mitigation without recording a probe or emitting telemetry."""
        with self._lock:
            cutoff = self._clock() - self._window_seconds
            active = set()
            for (trip, actor, category), bucket in self._events.items():
                if trip != str(trip_id) or actor != str(actor_membership_id):
                    continue
                recent = [blocked for when, blocked in bucket if when >= cutoff]
                if len(recent) >= self._probe_threshold and any(recent):
                    active.add(category)
            return frozenset(active)

    def record_check(
        self,
        *,
        trip_id: str,
        actor_membership_id: str,
        category: str,
        blocked: bool,
        has_category_constraint: bool = True,
    ) -> ProbingResult:
        """Record a category-scoped check/edit and return whether mitigation activates."""
        if not has_category_constraint:
            return ProbingResult(
                probing_mitigated=False,
                category=category,
                window_probe_count=0,
            )

        now = self._clock()
        cutoff = now - self._window_seconds
        key = (str(trip_id), str(actor_membership_id), str(category))

        with self._lock:
            bucket = self._events.setdefault(key, deque())
            while bucket and bucket[0][0] < cutoff:
                bucket.popleft()
            bucket.append((now, bool(blocked)))
            probe_count = len(bucket)
            has_conflict = any(hit for _, hit in bucket)
            mitigated = probe_count >= self._probe_threshold and has_conflict

            if mitigated:
                signal = ProbingTelemetryEvent(
                    event="privacy.probing_mitigated",
                    trip_id_hash=_anonymized_hash(trip_id),
                    actor_hash=_anonymized_hash(actor_membership_id),
                    category=category,
                    window_probe_count=probe_count,
                    mitigation="shift_to_feasible_alternative",
                    recorded_at=datetime.now(timezone.utc).isoformat(),
                )
                self._telemetry.append(signal)
                PROBING_LOGGER.info(
                    json.dumps(signal.as_dict(), ensure_ascii=False, separators=(",", ":"))
                )
                return ProbingResult(
                    probing_mitigated=True,
                    category=category,
                    window_probe_count=probe_count,
                    message=PROBING_MITIGATED_MESSAGE,
                    suggested_alternative=feasible_alternative_for_category(category),
                )

        return ProbingResult(
            probing_mitigated=False,
            category=category,
            window_probe_count=probe_count,
        )

    def recent_telemetry(self, *, trip_id: str | None = None) -> tuple[ProbingTelemetryEvent, ...]:
        """Return anonymized internal telemetry events (internal/test observability only)."""
        target = _anonymized_hash(trip_id) if trip_id is not None else None
        with self._lock:
            if target is None:
                return tuple(self._telemetry)
            return tuple(ev for ev in self._telemetry if ev.trip_id_hash == target)

    def reset(self) -> None:
        """Reset rolling-window state and telemetry buffer (for test isolation)."""
        with self._lock:
            self._events.clear()
            self._telemetry.clear()
            self._clock = time.monotonic


DEFAULT_PROBING_TRACKER = ProbingDefenseTracker()
