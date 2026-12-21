# PA-05H.3.2 — Preferences V2 frontend/backend contract

**Early integration contract** for the Frontend Lead; backend implementation and offline verification follow in the same dependent Draft PR. The reviewed PA-05H.3.1 baseline is `48bcce075ebd8f63c8ae3b79ef6d60aa8692f594` (#187). Preserve all existing authenticated member-scoped endpoints, confirmation, budget, dates, trip revision and concurrency behavior. No new storage table, booking system, or public progress enum.

## Walking distance (D-H31)

Create with `POST /api/trips/{trip_id}/constraints`; edit with `PATCH /api/constraints/{constraint_id}`. Request:

```json
{
  "kind": "walk_limit",
  "params": {"max_km_per_day": 3.0, "scope": "planned_transfers"},
  "importance": "required",
  "visibility": "planning_only",
  "original_text": "Maximum 3 km of walking between planned activities per day"
}
```

The unit is kilometres per itinerary day; compare actual meters converted to km before displaying/rounding. `planned_transfers` covers explicitly planned activity-to-activity transfers, including identifiable walking segments within mixed transport. It excludes walking within venues, incidental/unscheduled movement and unlisted accommodation transfers. Suggested label: **Maximum walking between planned activities per day (km)**. Help text: **Does not include walking inside attractions or unplanned walking.** Do not promise actual daily walking mileage.

`scope` may be `planned_transfers` or `whole_day`; missing means historical/unspecified, not planned transfers. Whole-day constraints cannot establish fulfillment from planned transfer evidence; legacy and whole-day records must display an explicit unresolved/needs-confirmation state and remain unverified until the member explicitly chooses the new scope. Do not auto-migrate or preselect planned transfers on edit of ambiguous data. Send complete params when explicitly changing scope; preserve other fields. New frontend sends explicit scope. Invalid distance/scope yields 422; retain existing constraint error handling and never parse display prose for decisions.

Create/edit response remains `{"id":"...","conflicts":[]}` (illustrative). Read the member's constraints back via GET preferences/me. No transfers with one activity means no applicable planned-transfer distance, not zero real daily walking. With known distance above limit the constraint is violated even if another segment is missing; missing walking portions below/equal to the limit mean insufficient evidence; complete below/equal means satisfied.

## Interests and places (D-H32–D-H33)

Reuse `PUT /api/trips/{trip_id}/preferences/me` and `GET /api/trips/{trip_id}/preferences/me`. Interests remain soft: existing general catalog, destination experiences and custom text (max 3; custom ≤60 chars). A custom interest such as a museum name is not a required entity. Existing general catalog values are unchanged; e.g. Culture or Food. Architecture may be a custom or available destination experience.

Each interest selection adds `model_disclosure` (boolean, defaults false). Application-local planning is implied by saving preferences, but sending an interest summary to the external model requires explicit permission. Never imply that sharing a summary authorizes a provider query or sharing with fellow members. Private constraints still apply independently; `avoid_tag` remains the existing explicit negative-preference mechanism and its visibility rules remain unchanged. The server may withhold/redact sensitive overlapping text even if an interest was permitted.

Add a separate optional `place_requests` array alongside `interest_selections` ("Must visit" / "Prefer to visit"). Each entry includes the requested name and intent, not an invented provider ID. At most 6 distinct names/member; trimmed/collapsed nonblank names ≤160 characters. Values are `must_visit` and `prefer_to_visit`. Booleans `model_disclosure` and `provider_lookup` are independently explicit, default false. For this implementation, external place resolution requires both permissions; without both, only safe local resolution can be attempted, and unresolved mandatory requests cannot silently disappear. A preferred place is optional, not an anchor. Existing protected commitments are NOT a third entry intent: for existing scheduled items continue to use `PATCH /api/plans/items/{item_id}/booking` with `{"booked":true}`, preserving authorization and protected commitment behavior.

Example valid preference request (after creating the walking constraint above; existing omitted nonrequired preference fields remain supported):

```json
{
  "interest_selections": [
    {"kind":"general","label":"Culture","model_disclosure":true},
    {"kind":"custom","label":"Historic streets and architecture","model_disclosure":false}
  ],
  "place_requests": [
    {"name":"Art Institute of Chicago","intent":"must_visit","model_disclosure":true,"provider_lookup":true},
    {"name":"Chicago Cultural Center","intent":"prefer_to_visit","model_disclosure":false,"provider_lookup":false}
  ],
  "hard_constraints_confirmation":"specific"
}
```

Illustrative GET/PUT read-back excerpt (other existing fields, e.g. budget conversion, timestamps, dates and currency omitted for clarity):

```json
{
  "submitted":true,
  "preference":{
    "top_interests":["Culture","Historic streets and architecture"],
    "interest_selections":[
      {"kind":"general","experience_id":null,"semantic_key":"general_culture","label":"Culture","parent_categories":["culture"],"destination_key":null,"model_disclosure":true},
      {"kind":"custom","experience_id":null,"semantic_key":null,"label":"Historic streets and architecture","parent_categories":[],"destination_key":null,"model_disclosure":false}
    ],
    "place_requests":[
      {"name":"Art Institute of Chicago","intent":"must_visit","model_disclosure":true,"provider_lookup":true},
      {"name":"Chicago Cultural Center","intent":"prefer_to_visit","model_disclosure":false,"provider_lookup":false}
    ],
    "hard_constraints_confirmation":"specific"
  },
  "constraints":[
    {"id":"...","kind":"walk_limit","params":{"max_km_per_day":3.0,"scope":"planned_transfers"},"importance":"required","visibility":"planning_only","original_text":"Maximum 3 km of walking between planned activities per day"}
  ]
}
```

Read only self-scoped data; do not render raw member text in other members' views. `preference:null` means no saved preference. Existing data without any disclosure authorization reads as false; no retroactive consent. Preserve read-back permissions when editing. An omitted/null `place_requests` preserves saved requests for older clients; an explicit empty array clears them. Repeated normalized names deduplicate; strongest intent wins with conservative intersection of permission flags. `top_interests` remains the compatibility projection of interests only, never place requests. Do not use the legacy interest label list as the place data source. Saving old-style interests cannot grant disclosure authorization. `hard_constraints_confirmation` continues to describe the six ordinary MemberConstraint kinds; Must Visit has independent required semantics and does not itself satisfy that confirmation.

Validation: existing 422 structured `detail.code/message` and request-model validation shape remain supported. For places, domain codes include `invalid_place_request`, `invalid_place_request_name`, `invalid_place_request_intent`, `invalid_place_request_authorization`, `too_many_place_requests`; validation may also report field paths for malformed request models. Keep the form editable and point to the invalid field. Existing date/budget/confirmation errors unchanged. If a required location cannot be safely identified, the generation result must indicate a required place needs clarification without exposing private venue text to other members; the owner can edit their request or consent and retry. An unresolved optional location may be omitted with a privacy-safe disclosure. No fake matched place or generated successful final result for an unsatisfied required request. Legacy generation reports REQUIRED_PLACE_UNVERIFIED when it cannot support mandatory identity resolution; the Next runtime is the target of this contract. Final validation may report required_place_unverified for missing/stale identity. Safe generation diagnostics are `REQUIRED_PLACE_UNRESOLVED` (confirm/authorize the requested place), `REQUIRED_PLACE_NOT_SCHEDULED` (a required identified place could not be included), and `OPTIONAL_PLACE_UNRESOLVED` (optional request not safely identified); frontend must not associate them with a different member or display their private place names. The member can revisit their own preferences to clarify.

## Generation progress

No new public enum. Existing `planning` represents semantic selection/itinerary construction; `optimizing` represents deterministic scheduling if emitted; `checking` represents validation/readiness; `researching` and `refining` retain their meanings. **Finalizing** is reserved for the actual authoritative publication/persistence step; asking the model outcome tool to finish is not finalizing. Do not infer success from the phase; render actual terminal state and Workspace ID. Cancellation, clarification and failures keep their existing semantics. No fake percentages.

## Scope

Frontend may implement against these payloads now, offline/mock where backend code is not yet deployed. D-H34 automatic route recovery, D-H35 risk-based final approval and D-H36 execution profiles/production activation are future work; do not change approval gates or trigger extra background research in this contract. Final backend review will verify read-back/errors and amend this contract if necessary before merge.
