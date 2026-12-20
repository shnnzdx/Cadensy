"""Application-level Run Snapshot & Recovery-ready State (PA-02C C08).

Why Application-level Snapshot instead of LangGraph Checkpoint alone:
Cadensy's authoritative domain working state (``EvidenceStore``,
``PlaceEvidence``, ``RouteEvidence``, ``DraftItinerary``, consumed research
budget, and authorization scope) lives in ``PlanningWorkspace``, NOT inside
LangGraph graph messages.

Security & Integrity invariants:
- Strictly excludes API keys, auth tokens, DB sessions, HTTP clients, raw
  private member texts, and unlicensed full webpage bodies.
- Recovery requires re-authorization via ``TripFactsReader`` for the exact
  ``(trip_id, actor_membership_id)``; cross-trip or unauthorized recovery
  fails closed with ``PlannerAuthorizationError``.
- Facts whose backing raw excerpt/source is absent from the snapshot are
  downgraded to ``EvidenceStatus.UNKNOWN`` / ``VerificationLevel.UNVERIFIED``
  rather than automatically trusted by historical ``evidence_id``.
- Consumed usage counts are preserved so recovery never resets budgets.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timezone
import json
from typing import Any

from .capabilities import PlannerAuthorizationError, TripFactsReader
from .contracts import (
    CostEstimate,
    CostKind,
    CostScope,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    EvidenceStatus,
    FactEvidence,
    FactProvenance,
    FactSourceKind,
    PlaceEvidence,
    PlanningDayIntent,
    PlanningSkeleton,
    pace_planning_considerations,
    PlannedLeg,
    PricingUnit,
    RouteEvidence,
    RunSnapshot,
    SourceConflict,
    TaskPlanItem,
    TransportMode,
    VerificationLevel,
)
from .effective_facts import reproject_draft_with_effective_facts
from .evidence import _StoredRawSource
from .security import truncate_text
from .semantic_verification import verify_candidate_fact_semantics
from .tools import PlanningWorkspace
from .validator import validate_draft_itinerary
from .optimization import OptimizationProblem

SNAPSHOT_SCHEMA_VERSION = "1.1"


def export_run_snapshot(
    *,
    workspace: PlanningWorkspace,
    goal: str,
    task_plan: tuple[TaskPlanItem, ...] = (),
    consumed_usage: dict[str, int] | None = None,
) -> RunSnapshot:
    """Capture a consistent, sanitized, versioned snapshot of ``PlanningWorkspace``."""
    brief = workspace.brief
    trip_rev = brief.authoritative_plan.revision if brief else 0
    # Recovery re-reads authorized constraints. Snapshots never need their values.
    hard_constraints = ()
    places = tuple(
        {
            "place_id": p.place_id,
            "name": p.name,
            "local_name": p.local_name,
            "destination": p.destination,
            "category": p.category,
            "address": p.address,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "price_per_person": p.price_per_person,
            "duration_min": p.duration_min,
            "opens_hour": p.opens_hour,
            "closes_hour": p.closes_hour,
            "opening_hours_text": p.opening_hours_text,
            "is_meal_venue": p.is_meal_venue,
            "tags": list(p.tags),
            "dietary_tags": list(p.dietary_tags),
            "provenance": {
                "source": p.provenance.source.value,
                "source_ref": p.provenance.source_ref,
                "retrieved_at_iso": p.provenance.retrieved_at_iso,
                "verified": p.provenance.verified,
            },
        }
        for p in workspace.evidence_by_place_id.values()
    )
    facts = tuple(
        {
            "evidence_id": f.evidence_id,
            "subject_place_id": f.subject_place_id,
            "fact_type": f.fact_type,
            "value": f.value,
            "source_provider": f.source_provider,
            "original_source_url": f.original_source_url,
            "retrieval_timestamp": f.retrieval_timestamp,
            "supporting_excerpt": f.supporting_excerpt,
            "status": f.status.value,
            "source_published_at": f.source_published_at,
            "applicable_date": f.applicable_date,
            "applicable_days": f.applicable_days,
            "audience": f.audience,
            "currency": f.currency,
            "unit": f.unit,
            "source_evidence_id": f.source_evidence_id,
            "verification_level": f.verification_level.value,
            "verification_notes": list(f.verification_notes),
            "has_supporting_excerpt": bool(f.supporting_excerpt and f.supporting_excerpt.strip()),
        }
        for f in workspace.evidence_store.facts_by_id.values()
    )
    routes = tuple(
        {
            "route_evidence_id": r.route_evidence_id,
            "origin_place_id": r.origin_place_id,
            "destination_place_id": r.destination_place_id,
            "origin_lat": r.origin_lat,
            "origin_lon": r.origin_lon,
            "destination_lat": r.destination_lat,
            "destination_lon": r.destination_lon,
            "direction_key": r.direction_key,
            "mode": r.mode.value,
            "route_distance_m": r.route_distance_m,
            "walking_distance_m": r.walking_distance_m,
            "walking_distance_complete": r.walking_distance_complete,
            "estimated_duration_sec": r.estimated_duration_sec,
            "provider": r.provider,
            "retrieval_timestamp": r.retrieval_timestamp,
            "departure_time_iso": r.departure_time_iso,
            "status": r.status.value,
            "limitations": list(r.limitations),
        }
        for r in workspace.route_evidence_by_id.values()
    )
    conflicts = tuple(
        {
            "conflict_id": c.conflict_id,
            "subject_place_id": c.subject_place_id,
            "fact_type": c.fact_type,
            "applicable_date": c.applicable_date,
            "evidence_ids": list(c.evidence_ids),
            "summary": c.summary,
            "resolved": c.resolved,
            "resolved_by_evidence_id": c.resolved_by_evidence_id,
            "resolution_reason": c.resolution_reason,
        }
        for c in workspace.evidence_store.conflicts_by_id.values()
    )
    draft_dict = _serialize_draft(workspace.draft_itinerary) if workspace.draft_itinerary else None
    if draft_dict and brief and brief.member_preferences:
        draft_dict["assumptions"] = []
        draft_dict["tradeoffs"] = []
        for day in draft_dict["days"]:
            day["theme"] = ""
            for activity in day["activities"]:
                activity["rationale"] = ""
                activity["place_name"] = workspace.protected_registry.redact(activity["place_name"])
    todos_tuple = tuple(
        {"content": workspace.protected_registry.redact(t.content), "status": t.status} for t in task_plan
    )
    # FIX-06: Export bounded raw source provenance records (capped excerpts, never
    # unlicensed full webpage bodies) so recovery can re-verify source_evidence_id + citation.
    raw_sources_map = getattr(workspace.evidence_store, "_raw_sources", {})
    raw_sources = tuple(
        {
            "evidence_id": src.evidence_id,
            "source_provider": src.source_provider,
            "original_url": src.original_url,
            "canonical_url": src.canonical_url,
            "retrieval_timestamp": src.retrieval_timestamp,
            "searchable_text": truncate_text(src.searchable_text, 600)[0],
            "published_at": src.published_at,
            "authority": src.authority,
        }
        for src in raw_sources_map.values()
    )

    # Evidence excerpts can contain echoed private text. Keep source references
    # intact and redact free text before persisting the recovery artifact.
    redact = workspace.protected_registry.redact
    def safe_rows(rows, fields):
        return tuple({k: redact(v) if k in fields and isinstance(v, str) else v
                      for k, v in row.items()} for row in rows)
    places = safe_rows(places, {"name", "local_name", "address", "opening_hours_text"})
    facts = safe_rows(facts, {"supporting_excerpt"})
    raw_sources = safe_rows(raw_sources, {"searchable_text"})
    conflicts = safe_rows(conflicts, {"summary", "resolution_reason"})
    if brief and brief.member_preferences:
        todos_tuple = tuple({"content": "Planning task", "status": t.status} for t in task_plan)

    from .completion import requirements_from_goal
    requirements = (workspace.completion_requirements if workspace.completion_requirements is not None
                    else requirements_from_goal(goal))
    return RunSnapshot(
        schema_version=SNAPSHOT_SCHEMA_VERSION,
        run_id=workspace.run_id,
        trip_id=workspace.trip_id,
        actor_membership_id=workspace.actor_membership_id,
        trip_revision=trip_rev,
        goal=workspace.protected_registry.redact(goal),
        destination=brief.destination if brief else "",
        currency=brief.currency if brief else "USD",
        start_date_iso=brief.start_date.isoformat() if brief and brief.start_date else None,
        end_date_iso=brief.end_date.isoformat() if brief and brief.end_date else None,
        hard_constraints=hard_constraints,
        places=places,
        facts=facts,
        routes=routes,
        draft=draft_dict,
        task_plan=todos_tuple,
        conflicts=conflicts,
        consumed_usage=dict(consumed_usage or {}),
        created_at_iso=datetime.now(timezone.utc).isoformat(),
        raw_sources=raw_sources,
        snapshot_trust_origin="application_run_snapshot",
        planning_state={
            "itinerary_revision": brief.authoritative_plan.itinerary_revision if brief else 0,
            "plan_id": brief.authoritative_plan.plan_id if brief else None,
            "completion_requirements": [
                {"kind": r.kind, "subject": r.subject, "fact_type": r.fact_type,
                 "min_independent_sources": r.min_independent_sources, "audience": r.audience}
                if redact(r.subject) == r.subject else
                {"kind": "unsupported", "subject": "", "fact_type": None,
                 "min_independent_sources": 1, "audience": None}
                for r in requirements
            ],
            "skeleton": (
                {
                    "objectives": [workspace.protected_registry.redact(x) for x in workspace.planning_skeleton.objectives],
                    "days": [
                        {"day_date": d.day_date.isoformat(), "theme": workspace.protected_registry.redact(d.theme),
                         "unfilled_slots": [workspace.protected_registry.redact(x) for x in d.unfilled_slots],
                         "candidate_place_ids": list(d.candidate_place_ids)}
                        for d in workspace.planning_skeleton.days
                    ],
                    "required_experiences": [workspace.protected_registry.redact(x) for x in workspace.planning_skeleton.required_experiences],
                    "outstanding_blockers": [workspace.protected_registry.redact(x) for x in workspace.planning_skeleton.outstanding_blockers],
                    "revision": workspace.planning_skeleton.revision,
                }
                if workspace.planning_skeleton else None
            ),
            "invalidated_place_ids": sorted(workspace.evidence_store.invalidated_place_ids),
            "candidate_decisions": dict(workspace.candidate_decisions),
            "planning_events": list(workspace.planning_events),
            "repeated_empty_search_count": workspace.repeated_empty_search_count,
            "first_skeleton_turn": workspace.first_skeleton_turn,
            "first_draft_turn": workspace.first_draft_turn,
            "last_progress_turn": workspace.last_progress_turn,
            "repair_active": workspace.repair_active,
            "repair_history": list(workspace.repair_history),
        },
    )


def serialize_run_snapshot(snapshot: RunSnapshot) -> str:
    """Serialize a ``RunSnapshot`` to JSON (contains zero credentials or sessions)."""
    return json.dumps(asdict(snapshot), ensure_ascii=False, sort_keys=True)


def deserialize_run_snapshot(raw_json: str) -> RunSnapshot:
    """Deserialize and validate schema version of a JSON ``RunSnapshot``."""
    data = json.loads(raw_json)
    if data.get("schema_version") not in {"1.0", SNAPSHOT_SCHEMA_VERSION}:
        raise ValueError(f"Unsupported snapshot schema_version: {data.get('schema_version')}")
    return RunSnapshot(
        schema_version=str(data["schema_version"]),
        run_id=str(data["run_id"]),
        trip_id=str(data["trip_id"]),
        actor_membership_id=str(data["actor_membership_id"]),
        trip_revision=int(data.get("trip_revision", 0)),
        goal=str(data.get("goal", "")),
        destination=str(data.get("destination", "")),
        currency=str(data.get("currency", "USD")),
        start_date_iso=data.get("start_date_iso"),
        end_date_iso=data.get("end_date_iso"),
        hard_constraints=tuple(data.get("hard_constraints") or ()),
        places=tuple(data.get("places") or ()),
        facts=tuple(data.get("facts") or ()),
        routes=tuple(data.get("routes") or ()),
        draft=data.get("draft"),
        task_plan=tuple(data.get("task_plan") or ()),
        conflicts=tuple(data.get("conflicts") or ()),
        consumed_usage=dict(data.get("consumed_usage") or {}),
        created_at_iso=str(data.get("created_at_iso", "")),
        raw_sources=tuple(data.get("raw_sources") or ()),
        snapshot_trust_origin=str(
            data.get("snapshot_trust_origin", "application_run_snapshot")
        ),
        planning_state=data.get("planning_state"),
    )


def restore_workspace_from_snapshot(
    snapshot: RunSnapshot,
    *,
    expected_trip_id: str,
    expected_actor_membership_id: str,
    trip_reader: TripFactsReader,
) -> tuple[PlanningWorkspace, dict[str, int]]:
    """Re-authorize and reconstruct a domain ``PlanningWorkspace`` from a snapshot.

    Returns ``(restored_workspace, prior_consumed_usage)``.
    - Fails closed if ``expected_trip_id`` or ``expected_actor_membership_id``
      does not match the snapshot scope or fails ``trip_reader`` authorization.
    - Facts lacking a non-empty supporting excerpt or source URL are downgraded
      to ``UNKNOWN`` / ``UNVERIFIED`` (never auto-trusted by historical ID).
    - Re-projects any restored ``DraftItinerary`` against the freshly loaded
      ``TripPlanningBrief`` and restored ``EvidenceStore``.
    """
    if (
        snapshot.trip_id != expected_trip_id
        or snapshot.actor_membership_id != expected_actor_membership_id
    ):
        raise PlannerAuthorizationError(
            "Snapshot scope does not match requested trip_id or actor_membership_id."
        )

    # Re-authorize against authoritative TripFactsReader
    brief = trip_reader.read_trip_brief(
        trip_id=expected_trip_id,
        actor_membership_id=expected_actor_membership_id,
    )

    ws = PlanningWorkspace(
        run_id=snapshot.run_id,
        trip_id=expected_trip_id,
        actor_membership_id=expected_actor_membership_id,
        brief=brief,
        goal=snapshot.goal,
    )
    ws.protected_registry.register_group(brief)

    # FIX-06: Check trip_revision staleness against authoritative trip state
    current_rev = brief.authoritative_plan.revision
    saved_state = snapshot.planning_state or {}
    is_stale = (snapshot.trip_revision != current_rev
                or saved_state.get("itinerary_revision", 0) != brief.authoritative_plan.itinerary_revision
                or ("plan_id" in saved_state and saved_state["plan_id"] != brief.authoritative_plan.plan_id))
    ws.snapshot_stale = is_stale
    if is_stale:
        ws.snapshot_stale_reason = (
            f"Snapshot trip_revision ({snapshot.trip_revision}) does not match "
            f"current authoritative revision ({current_rev}); strict verification downgraded."
        )

    # Restore bounded raw source records before facts so citation & source_evidence_id can be re-verified
    for raw in snapshot.raw_sources:
        ev_id = str(raw.get("evidence_id") or "").strip()
        if not ev_id:
            continue
        ws.evidence_store._raw_sources[ev_id] = _StoredRawSource(
            evidence_id=ev_id,
            source_provider=str(raw.get("source_provider", "unknown")),
            original_url=str(raw.get("original_url", "")),
            canonical_url=str(raw.get("canonical_url", "")),
            retrieval_timestamp=str(raw.get("retrieval_timestamp", "")),
            searchable_text=str(raw.get("searchable_text", "")),
            published_at=raw.get("published_at"),
            authority=int(raw.get("authority") or 1),
        )

    for p in snapshot.places:
        prov_d = p.get("provenance") or {}
        place = PlaceEvidence(
            place_id=str(p["place_id"]),
            name=str(p["name"]),
            local_name=p.get("local_name"),
            destination=str(p.get("destination", brief.destination)),
            category=p.get("category"),
            address=p.get("address"),
            latitude=p.get("latitude"),
            longitude=p.get("longitude"),
            price_per_person=p.get("price_per_person"),
            duration_min=p.get("duration_min"),
            opens_hour=p.get("opens_hour"),
            closes_hour=p.get("closes_hour"),
            opening_hours_text=p.get("opening_hours_text"),
            is_meal_venue=bool(p.get("is_meal_venue", False)),
            tags=tuple(p.get("tags") or ()),
            dietary_tags=tuple(p.get("dietary_tags") or ()),
            provenance=FactProvenance(
                source=FactSourceKind(prov_d.get("source", "unknown")),
                source_ref=str(prov_d.get("source_ref", "")),
                retrieved_at_iso=prov_d.get("retrieved_at_iso"),
                verified=bool(prov_d.get("verified", False)),
            ),
        )
        ws.evidence_by_place_id[place.place_id] = place
        ws.evidence_store.register_place_source(place)

    state = snapshot.planning_state or {}
    ws.evidence_store.invalidate_places(
        pid for pid in state.get("invalidated_place_ids", ()) if isinstance(pid, str)
    )
    from .contracts import GoalRequirement
    from .completion import requirements_from_goal
    def _restore_requirement(row):
        try:
            return GoalRequirement(**row) if isinstance(row, dict) else GoalRequirement("unsupported", "")
        except (TypeError, ValueError):
            return GoalRequirement("unsupported", "")
    raw_requirements = state.get("completion_requirements")
    ws.completion_requirements = (
        tuple(_restore_requirement(r) for r in raw_requirements)
        if raw_requirements is not None else requirements_from_goal(snapshot.goal)
    )
    valid_statuses = {"relevant", "shortlisted", "selected", "discarded"}
    ws.candidate_decisions = {
        str(pid): str(status)
        for pid, status in (state.get("candidate_decisions") or {}).items()
        if pid in ws.evidence_by_place_id and status in valid_statuses
    }
    raw_skeleton = state.get("skeleton")
    if raw_skeleton:
        allowed_dates = set(brief.planned_dates)
        days: list[PlanningDayIntent] = []
        for raw_day in raw_skeleton.get("days") or ():
            day_date = date.fromisoformat(raw_day["day_date"])
            if allowed_dates and day_date not in allowed_dates:
                continue
            days.append(PlanningDayIntent(
                day_date=day_date,
                theme=str(raw_day.get("theme") or ""),
                unfilled_slots=tuple(raw_day.get("unfilled_slots") or ()),
                candidate_place_ids=tuple(
                    pid for pid in raw_day.get("candidate_place_ids") or ()
                    if pid in ws.evidence_by_place_id and ws.candidate_decisions.get(pid) != "discarded"
                ),
            ))
        ws.planning_skeleton = PlanningSkeleton(
            objectives=tuple(raw_skeleton.get("objectives") or ()),
            days=tuple(days),
            required_experiences=tuple(raw_skeleton.get("required_experiences") or ()),
            outstanding_blockers=tuple(raw_skeleton.get("outstanding_blockers") or ()),
            pace_considerations=pace_planning_considerations(brief.member_preferences),
            fixed_commitments=brief.protected_commitments,
            revision=max(1, int(raw_skeleton.get("revision") or 1)),
        )
    ws.planning_events = list(state.get("planning_events") or ())
    ws.repeated_empty_search_count = max(0, int(state.get("repeated_empty_search_count") or 0))
    ws.first_skeleton_turn = state.get("first_skeleton_turn")
    ws.first_draft_turn = state.get("first_draft_turn")
    ws.last_progress_turn = state.get("last_progress_turn")
    ws.repair_active = bool(state.get("repair_active", False))
    ws.repair_history = [dict(h) for h in (state.get("repair_history") or [])[:4]]
    for attempt in ws.repair_history:
        if attempt.get("status") == "running":
            attempt["status"] = "interrupted"

    def _norm_ws(text: str) -> str:
        return " ".join(text.casefold().split())

    for f in snapshot.facts:
        f = dict(f)
        invalid_price_value = False
        if str(f.get("fact_type", "")).casefold() == "price":
            from .evidence import normalize_price_value
            try:
                canonical_value, price_metadata = normalize_price_value(
                    f.get("value"), currency=f.get("currency"), unit=f.get("unit"),
                    audience=f.get("audience"), applicable_date=f.get("applicable_date"),
                    applicable_days=f.get("applicable_days"), is_free=f.get("is_free"),
                )
                f["value"] = canonical_value
                f.update(price_metadata)
            except ValueError:
                invalid_price_value = True
        excerpt = str(f.get("supporting_excerpt") or "").strip()
        src_url = str(f.get("original_source_url") or "").strip()
        src_ev_id = f.get("source_evidence_id")
        raw_src = (
            ws.evidence_store._raw_sources.get(str(src_ev_id))
            if src_ev_id
            else None
        )
        # FIX-06: Require BOTH a recoverable raw source record matching source_evidence_id
        # AND verbatim excerpt match inside that raw source — non-empty strings alone
        # cannot prove evidence integrity or self-declare CONSTRAINT_ELIGIBLE!
        has_verified_source = (
            raw_src is not None
            and bool(excerpt)
            and bool(src_url)
            and not src_url.startswith("unverified://")
            and _norm_ws(excerpt) in _norm_ws(raw_src.searchable_text)
        )

        notes = list(f.get("verification_notes") or ())
        if not has_verified_source or invalid_price_value:
            status = EvidenceStatus.UNKNOWN
            ver_level = VerificationLevel.UNVERIFIED
            notes.append(
                "Downgraded on snapshot restore: invalid price shape or backing source mismatch."
            )
        else:
            # Re-verify semantics deterministically instead of trusting snapshot's declared level
            place_obj = ws.evidence_by_place_id.get(str(f["subject_place_id"]))
            entity_ok = place_obj is not None and place_obj.provenance.verified
            entity_names = (
                tuple(n for n in (place_obj.name, place_obj.local_name) if n)
                if place_obj is not None
                else ()
            )
            re_level, re_notes = verify_candidate_fact_semantics(
                fact_type=str(f["fact_type"]),
                value=f.get("value"),
                supporting_excerpt=excerpt,
                full_source_text=raw_src.searchable_text,
                currency=f.get("currency"),
                unit=f.get("unit"),
                audience=f.get("audience"),
                applicable_date=f.get("applicable_date"),
                applicable_days=f.get("applicable_days"),
                is_free=f.get("is_free"),
                verified_entity_names=entity_names,
                entity_identity_verified=entity_ok,
            )
            notes.extend(re_notes)
            if is_stale:
                # Stale snapshot cannot silently pass strict hard constraints
                status = EvidenceStatus.UNKNOWN
                ver_level = VerificationLevel.SOURCE_CITED
                notes.append("Downgraded from constraint_eligible because snapshot is stale.")
            else:
                status = EvidenceStatus(f["status"])
                ver_level = re_level

        fact = FactEvidence(
            evidence_id=str(f["evidence_id"]),
            subject_place_id=str(f["subject_place_id"]),
            fact_type=str(f["fact_type"]),
            value=f.get("value"),
            source_provider=str(f.get("source_provider", "unknown")),
            original_source_url=src_url,
            retrieval_timestamp=str(f.get("retrieval_timestamp", "")),
            supporting_excerpt=excerpt,
            status=status,
            source_published_at=f.get("source_published_at"),
            applicable_date=f.get("applicable_date"),
            applicable_days=f.get("applicable_days"),
            audience=f.get("audience"),
            currency=f.get("currency"),
            unit=f.get("unit"),
            source_evidence_id=src_ev_id,
            verification_level=ver_level,
            verification_notes=tuple(notes),
        )
        ws.evidence_store.facts_by_id[fact.evidence_id] = fact

    for c in snapshot.conflicts:
        conflict = SourceConflict(
            conflict_id=str(c["conflict_id"]),
            subject_place_id=str(c["subject_place_id"]),
            fact_type=str(c["fact_type"]),
            applicable_date=c.get("applicable_date"),
            evidence_ids=tuple(c.get("evidence_ids") or ()),
            summary=str(c.get("summary", "")),
            resolved=bool(c.get("resolved", False)),
            resolved_by_evidence_id=c.get("resolved_by_evidence_id"),
            resolution_reason=str(c.get("resolution_reason", "")),
        )
        ws.evidence_store.conflicts_by_id[conflict.conflict_id] = conflict

    for r in snapshot.routes:
        origin_id = str(r["origin_place_id"])
        dest_id = str(r["destination_place_id"])
        # FIX-06: Re-check route applicability against restored places
        endpoints_valid = (
            origin_id in ws.evidence_by_place_id
            and dest_id in ws.evidence_by_place_id
        )
        route_status = (
            EvidenceStatus(r.get("status", "supported"))
            if (endpoints_valid and not is_stale)
            else EvidenceStatus.UNKNOWN
        )
        route = RouteEvidence(
            route_evidence_id=str(r["route_evidence_id"]),
            origin_place_id=origin_id,
            destination_place_id=dest_id,
            origin_lat=float(r["origin_lat"]),
            origin_lon=float(r["origin_lon"]),
            destination_lat=float(r["destination_lat"]),
            destination_lon=float(r["destination_lon"]),
            direction_key=str(r["direction_key"]),
            mode=TransportMode(r["mode"]),
            route_distance_m=float(r["route_distance_m"]),
            walking_distance_m=r.get("walking_distance_m"),
            walking_distance_complete=r.get("walking_distance_complete"),
            estimated_duration_sec=float(r["estimated_duration_sec"]),
            provider=str(r["provider"]),
            retrieval_timestamp=str(r["retrieval_timestamp"]),
            departure_time_iso=r.get("departure_time_iso"),
            status=route_status,
            limitations=tuple(r.get("limitations") or ()),
        )
        ws.route_evidence_by_id[route.route_evidence_id] = route

    if snapshot.draft is not None:
        raw_draft = _deserialize_draft(snapshot.draft)
        ws.draft_itinerary = reproject_draft_with_effective_facts(
            draft=raw_draft,
            brief=brief,
            verified_places=ws.evidence_by_place_id,
            evidence_store=ws.evidence_store,
        )

    # FIX-06: Always re-run independent Validator upon snapshot recovery
    ws.last_validation = validate_draft_itinerary(
        brief=brief,
        draft=ws.draft_itinerary,
        verified_places=ws.evidence_by_place_id,
        evidence_store=ws.evidence_store,
        route_evidence_by_id=ws.route_evidence_by_id,
        planning_skeleton=ws.planning_skeleton,
        candidate_decisions=ws.candidate_decisions,
        current_optimization_fingerprint=OptimizationProblem(
            brief, ws.evidence_by_place_id, ws.route_evidence_by_id,
            ws.planning_skeleton, ws.candidate_decisions, ws.evidence_store,
        ).fingerprint,
        current_brief=brief,
        require_current_brief=True,
    )

    return ws, dict(snapshot.consumed_usage)


def _serialize_draft(draft: DraftItinerary) -> dict[str, Any]:
    return {
        "destination": draft.destination,
        "currency": draft.currency,
        "assumptions": list(draft.assumptions),
        "tradeoffs": list(draft.tradeoffs),
        "cost_scope_note": draft.cost_scope_note,
        "optimization_source_fingerprint": draft.optimization_source_fingerprint,
        "optimization_required_validation": draft.optimization_required_validation,
        "days": [
            {
                "day_index": d.day_index,
                "day_date": d.day_date.isoformat(),
                "theme": d.theme,
                "activities": [
                    {
                        "place_id": a.place_id,
                        "place_name": a.place_name,
                        "start_hour": a.start_hour,
                        "duration_min": a.duration_min,
                        "is_meal": a.is_meal,
                        "rationale": a.rationale,
                        "price_per_person": a.price_per_person,
                        "source": a.source,
                        "unknown_fields": list(a.unknown_fields),
                        "cost_kind": a.cost_kind.value,
                        "cost_lower_bound": a.cost_lower_bound,
                        "cost_upper_bound": a.cost_upper_bound,
                        "cost_upper_reliable": a.cost_upper_reliable,
                        "cost_currency": a.cost_currency,
                    }
                    for a in d.activities
                ],
                "planned_legs": [
                    {
                        "origin_place_id": leg.origin_place_id,
                        "destination_place_id": leg.destination_place_id,
                        "mode": leg.mode.value,
                        "route_evidence_id": leg.route_evidence_id,
                        "buffer_min": leg.buffer_min,
                    }
                    for leg in d.planned_legs
                ],
            }
            for d in draft.days
        ],
    }


def _deserialize_draft(data: dict[str, Any]) -> DraftItinerary:
    days: list[DraftDay] = []
    for d in data.get("days") or ():
        acts = tuple(
            DraftActivity(
                place_id=str(a["place_id"]),
                place_name=str(a["place_name"]),
                start_hour=float(a["start_hour"]),
                duration_min=a.get("duration_min"),
                is_meal=bool(a.get("is_meal", False)),
                rationale=str(a.get("rationale", "")),
                price_per_person=a.get("price_per_person"),
                source=a.get("source"),
                unknown_fields=tuple(a.get("unknown_fields") or ()),
                cost_kind=CostKind(a.get("cost_kind", "unknown")),
                cost_lower_bound=a.get("cost_lower_bound"),
                cost_upper_bound=a.get("cost_upper_bound"),
                cost_upper_reliable=bool(a.get("cost_upper_reliable", False)), cost_currency=a.get("cost_currency"),
            )
            for a in d.get("activities") or ()
        )
        legs = tuple(
            PlannedLeg(
                origin_place_id=str(leg["origin_place_id"]),
                destination_place_id=str(leg["destination_place_id"]),
                mode=TransportMode(leg["mode"]),
                route_evidence_id=leg.get("route_evidence_id"),
                buffer_min=leg.get("buffer_min"),
            )
            for leg in d.get("planned_legs") or ()
        )
        days.append(
            DraftDay(
                day_index=int(d["day_index"]),
                day_date=date.fromisoformat(str(d["day_date"])),
                theme=str(d.get("theme", "")),
                activities=acts,
                planned_legs=legs,
            )
        )
    return DraftItinerary(
        destination=str(data.get("destination", "")),
        currency=str(data.get("currency", "USD")),
        days=tuple(days),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
        assumptions=tuple(data.get("assumptions") or ()),
        tradeoffs=tuple(data.get("tradeoffs") or ()),
        cost_scope_note=str(
            data.get(
                "cost_scope_note",
                "Covers activities, meals, and ground transport only; excludes lodging and flights.",
            )
        ),
        optimization_source_fingerprint=data.get("optimization_source_fingerprint"),
        optimization_required_validation=bool(data.get("optimization_required_validation", False)),
    )
