# Final Plan Finalization Contract

Collaborative Workspace finalization keeps approval, objective validation, export authority, and invitation lifecycle as separate decisions.

## Current Plan identity

`backend/app/domain/plans/current_plan.py` is the shared selector used by Workspace, Trip summary, Final Plan Approval, validation, and export. Planner publication continues to use its established first-created Plan row; ties use the Plan ID for deterministic selection. A caller-supplied Plan ID is checked against that selection before any finalization write or export.

## Approval and invitation lifecycle

An approval is valid only for the tuple `(trip_id, membership_id, bound_plan_id, bound_itinerary_revision)`. Current participants are recalculated through `is_current_participant()`. Historical approvals whose Plan identity was not recorded remain unbound and do not count. A changed Plan, itinerary revision, or eligible roster therefore requires current approvals again.

`Trip.final_plan_approved_at` remains the terminal invitation-close timestamp. It is never cleared when a later itinerary revision needs approval. `approval_complete` is derived from the current eligible roster and current version-bound approvals; invitation closure is exposed separately as `invite_closed`.

## Validation and export

Members may approve a persisted current version even when it contains conflicts. Once every current participant approves that same Plan and revision, the backend runs deterministic validation against persisted PlanItems, TimeCards, the independent workspace projection, current trusted trip facts, and Required constraints. It never reads optimistic overlays, local drafts, drag previews, or Planner candidate state. Unknown values are not treated as zero; required evidence gaps block validation, while optional missing place, price, or duration facts are warnings.

For Planner-published plans the existing approval evidence gate remains in force except for a schedule overlap accompanied only by route, total-cost, or opening-hours evidence gaps. This permits the collaborative conflict repair journey. Export always requires a fresh passing validation.

Known time overlap, duplicate or decreasing time order, unpaired cards, invalid bounds, stale planning facts, and proven Required-constraint violations block export. Ordinary edits remain available after a blocked validation. A changed card version invalidates the old approval through `itinerary_revision`.

`GET /api/trips/{trip_id}/final-plan/export` requires a current participant, complete approvals for the selected Plan and revision, and a fresh passing validation. It locks the Trip, eligible roster, and current Plan while it rechecks authority and captures the projection. Exported HTML is generated from that captured projection with user text escaped. No saved validation result acts as an authorization token.

Preference and constraint writers take a Trip key-share lock before changing facts. Finalization takes the Trip update lock first, then Membership and Plan locks, matching the existing Trip-before-resource ordering used by card writes and membership changes.

## Schema compatibility

Migration `d31f07b4c82a` adds nullable `final_plan_approval.bound_plan_id` and a same-Trip composite foreign key. It intentionally does not backfill historical rows. Older application versions ignore the nullable column; the new application requires explicit approval for rows where it is null. The migration is forward-only for release planning; application rollback does not imply schema downgrade.

See [release schema readiness](release-schema-readiness.md) for gated migration and recovery steps.

For a Planner-published plan, the HTML export also displays current public cost evidence. Reliable ranges retain both bounds, estimates are labeled, and stale or unknown costs remain unverified. Private budget thresholds are never included.
