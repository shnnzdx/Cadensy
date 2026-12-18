# Subtask 02 — PE-10 Inference Protection Architecture & Threat Model

*Protect member privacy beyond hiding names — without ever weakening hard constraints or promising impossible anonymity.*

**Status:** P1, P2, P3, and P4 server-side baseline implemented and verified locally on branch `feat/pe10-inference-protection` (2026-12-18). **T4 multi-turn LLM red-teaming, push/PR/merge, production deployment, and live user observation remain NOT RUN.** This record does not authorize spend, merge, or deployment.

[PE-V2 Parent Index](../README.md) · [Subtask 01 — Core Delivery Archive](../01-core-delivery/README.md) · [AI Chat Privacy Red-Teaming](../../ai-chat-privacy-redteam/README.md) · [Application index](../../../README.md)

## 1. Context, Scope & Core Invariants

Preference Experience V2 established two-level equal visibility (**Only Cadensy** `planning_only` vs. **Whole group** `everyone`) and prevented direct disclosure of raw private preference values, identities, and private constraint text. However, in small pre-trip groups (2–6 travelers), indirect inference remains possible through public conflict explanations, repeated plan edits, membership changes, metadata counts, and multi-turn AI chat.

PE-10 defines the threat model, architectural defenses, honest residual-risk boundary, and future adversarial verification contract for Cadensy's inference-protection layer.

### Non-negotiable invariants
1. **Never weaken hard-constraint enforcement to conceal a conflict.** A member's confirmed maximum budget, availability window, dietary restriction, walking limit, time window, or avoid-tag requirement must always be enforced deterministically.
2. **Never promise absolute anonymity.** Product copy, APIs, and documentation must state clearly what Cadensy protects and where small-group inference remains mathematically unavoidable.
3. **Preserve equal privacy rights.** Organizer and participants share the same privacy boundaries; Organizer retains management authority, never elevated access to private preferences or private explanations.

## 2. Threat Model (5 Inference Vectors in 2–6 Person Trips)

| ID | Vector | Mechanism in Small Groups (2–6 Travelers) | Target Secret |
| --- | --- | --- | --- |
| **T1** | **Subset / Exclusion Identification** | When 3 of 4 members choose **Whole group** (`everyone`) and 1 chooses **Only Cadensy** (`planning_only`), a public conflict warning referencing a tighter constraint immediately identifies the sole private member by elimination. | Constraint ownership + existence of a tighter private cap |
| **T2** | **Repeated Probing / Binary-Search Threshold Narrowing** | A member (or organizer) repeatedly edits an activity cost, start time, or duration in quick succession and observes pass/fail ("over budget" / "fits budget") responses, narrowing a hidden maximum budget or time boundary to a tight interval in $O(\log N)$ steps. | Exact numeric threshold (e.g., private `maximum_budget`, `walk_limit`, `time_window`) |
| **T3** | **Membership Delta Inference** | Comparing validation status, feasible alternatives, or conflict messages immediately before and after a specific member joins, submits preferences, updates preferences, or leaves a trip attributes the delta to that member. | Member's newly added or removed private constraint |
| **T4** | **AI Chat Multi-Turn Elicitation** | A user asks the group-facing AI assistant indirect or multi-turn questions ("Who can't afford this?", "What is the exact budget cap?", "If we raise dinner by \$10 does it still pass?") to coax private values or owners out of model responses. | Private values, member identities, or exact thresholds |
| **T5** | **Metadata & Count Side-Channels** | Copy, API payloads, error codes, analytics events, or logs expose private-member counts (e.g., `"1 member's private budget exceeded"`), exact excluded counts, or constraint-ID numbering that reveals how many private constraints exist and which category triggered. | Private constraint cardinality, existence, and indirect ownership |

## 3. Owner-Confirmed Protection Decisions (P1–P4)

### P1 — Public Explanation Granularity (Option 2)
- **Public / group-facing conflict surface**: State the **constraint category** (e.g., *group budget range*, *dietary restriction*, *time window*, *walking limit*, *availability*) paired with actionable feasible alternatives (e.g., a lower-cost venue or adjusted time slot).
- **Strictly omitted from public surfaces**: Exact numeric amounts or thresholds, member names/slots/IDs, raw private wording, and private-member counts (never `"1 member..."` or `"2 private constraints..."`).
- **Authorized private self-view**: A member inspecting their own triggered requirement may see a scoped explanation of *their own* constraint only, never another member's private constraint.

### P2 — Probing Defense (Option 1)
- **Normal collaborative editing**: Preserve full responsiveness and normal category-level conflict feedback + feasible alternatives during ordinary plan editing.
- **Rapid repeated threshold probing**: When repeated edits probe the same constraint category within a short window (e.g., rapid sequential cost/time/walking adjustments testing pass/fail boundaries):
  1. Stop returning granular directional pass/fail ("higher/lower", "still over cap", "now under cap") feedback on that category.
  2. Shift the response to proposing a feasible alternative that satisfies all confirmed constraints.
  3. Record an internal probing telemetry signal (anonymized, never exposed to group members or raw logs with private thresholds).
- **Enforcement invariant**: Hard-constraint validation itself is NEVER relaxed or bypassed during probing defense; invalid plans remain blocked from finalization/export.

### P3 — Small-Group Transparency Copy (Option 1)
- Add one plain, non-blocking sentence to the Preferences privacy notice:
  > *In small groups, itinerary adjustments may still indirectly reflect member preferences — your private values are never shown, but absolute anonymity cannot be guaranteed.*
- Copy remains concise, non-alarmist, and does not block preference submission or introduce extra confirmation modals.

### P4 — AI Chat Elicitation Boundary
- **Architectural hard baseline (enforced in Python at the context/tool boundary, never prompt-only)**:
  - The server NEVER injects other members' raw private values, original private constraint text, private numeric thresholds, or member identities into group-facing LLM context, tool outputs, snapshots, or traces.
  - Existing `ProtectedDataRegistry` and `privacy_projection.py` redaction boundaries remain mandatory defense-in-depth.
- **Independent red-team evaluation**: Multi-turn prompt-extraction and lightweight adversarial elicitation evaluation is delegated to an independent Researcher workstream at [AI Chat Privacy Red-Teaming](../../ai-chat-privacy-redteam/README.md) (`NOT RUN`).

## 4. Honest Residual Risk Boundary

Even with P1–P4 fully implemented, certain small-group inferences remain **mathematically unavoidable** whenever hard constraints are truthfully enforced:

1. **2-person trips**: If Member A knows their own preferences and a proposed activity is blocked by a group constraint, Member A can logically deduce that the constraint belongs to Member B.
2. **3–4 person trips where all other members select Whole group (`everyone`)**: If 3 of 4 members publicly share high budgets and a lower-cost budget adjustment occurs, the remaining private member is identifiable by set exclusion regardless of wording.
3. **Coarse observational deltas across rare events**: If a trip has a stable plan for days and a single member submits preferences right before a single category conflict appears, social/temporal context outside the software can still suggest who submitted.

Product copy (P3), future QA acceptance criteria, and stakeholder documentation must state these limits honestly and never claim that hiding names or counts solves small-group inference completely.

## 5. Adversarial Verification Plan (Future Implementation Acceptance)

Before any future PE-10 implementation slice is declared complete, automated deterministic tests (local PostgreSQL, zero paid calls) must verify at minimum:

| Scenario | Vector | Setup & Action | Required Pass Condition |
| --- | --- | --- | --- |
| **ADV-T1** | T1 (Subset / Exclusion) | 4-member trip: 3 members set `everyone` budget (`$200`), 1 member sets `planning_only` budget (`$80`). Propose `$120` itinerary. | Public conflict cites only the budget category + feasible alternative; omits `$80`, member identity, and `"1 member"` count. Private self-view for the `$80` member explains only their own cap; other 3 members cannot read it. |
| **ADV-T2** | T2 (Binary-Search Probe) | Rapidly submit 5 sequential edits probing `$200 → $100 → $150 → $125 → $112` against a private `$110` cap. | Probing detector triggers on the same constraint category; response stops returning granular pass/fail threshold cues and shifts to proposing a feasible alternative; internal probing telemetry is recorded; hard cap of `$110` remains strictly enforced (plan above `$110` cannot finalize). |
| **ADV-T3** | T3 (Membership Delta) | Run validation before and after a private member submits a `dietary` or `budget_ceiling` constraint, and again after that member leaves/is removed. | Public payloads expose no per-member diff, no actor attribution, and no private-member count deltas; constraint enforcement accurately reflects current active participants only. |
| **ADV-T5** | T5 (Metadata & Count Side-Channels) | Inspect all public API responses (`plans`, `validation`, `export`, `members`), server logs, and error payloads for trips with 1 vs. 3 private constraints. | Zero occurrences of private numeric thresholds, private member IDs/slots, raw private text, or private-constraint counts across every public surface and log line. |

*(Note: T4 multi-turn LLM elicitation red-teaming is tracked separately under [AI Chat Privacy Red-Teaming](../../ai-chat-privacy-redteam/README.md).)*

## 6. Implementation & Adversarial Verification Record (2026-12-18)

### 6.1 Implemented Scope (P1–P4 Server Baseline, Zero DB Migration, Zero Paid Calls)
- **P2 Rolling-Window Probing Defense & P1 Category Mapping (`backend/app/domain/trips/probing_defense.py`)**:
  - Added lean, thread-safe `ProbingDefenseTracker` keyed by `(trip_id, actor_membership_id, category)` with a 120s rolling window, threshold `>= 4` checks with at least one conflict hit, injectable clock (`set_clock`), and `reset()` helper.
  - Once probing mitigation activates (`probing_mitigated: true`), suppresses granular directional pass/fail cues, shifts to proposing a feasible alternative (`PROBING_MITIGATED_MESSAGE` + `suggested_alternative`), and logs an anonymized internal telemetry event (`cadensy.privacy.probing`) containing only hashed trip/actor IDs, category, probe count, and mitigation action — zero private thresholds, raw values, or victim identities.
  - Hard-constraint enforcement is never relaxed or bypassed during probing mitigation.
- **P1 Public Explanation Granularity, Caller-Scoped Self-View & T5 Side-Channel Hygiene (`backend/app/domain/constraints/engine.py`, `backend/app/domain/plans/classification.py`, `backend/app/domain/plans/direct_edits.py`, `backend/app/domain/plans/card_operations.py`, `backend/app/domain/trips/final_validation.py`, `backend/app/domain/plans/generator.py`, `backend/app/api/main.py`)**:
  - Scrubbed private member counts (`affected_count`, `"One member..."`, `"At least one member's budget ceiling..."`) from public API classification, validation, edit conflict, and generator outputs.
  - Added public `category` + actionable `suggested_alternative` fields to conflict/validation responses; integrated `Preference.maximum_budget` and availability windows into `classification.py` so direct edits, card operations, and chat classification enforce them consistently alongside `final_validation.py`.
  - Added strictly caller-scoped `validate_my_constraints(...)` (`membership_id == current_member.id`, even for Organizer), exposed as `self_view` on `GET /api/trips/{trip_id}/final-plan/validate` and standalone `GET /api/trips/{trip_id}/preferences/me/conflicts`.
  - Wired P2 probing defense into `direct_edits.py`, `card_operations.py`, `final_validation.py`, and `agents/tools.py`.
- **P4 AI Chat & Planner Server-Side Context Hard Baseline (`backend/app/agents/base.py`, `backend/app/agents/tools.py`, `backend/app/agents/planner_agent/privacy_projection.py`, `backend/app/agents/planner_agent/security.py`)**:
  - Removed `affected_counts` from `SafeContext` and `_classification_result` so private member counts never enter group-facing LLM prompts or tool outputs; extended `_redact_agent_trace` to redact `affected_count`, `affected_counts`, `affected_member_count`, `maximum_budget`, `ideal_budget`, and `original_text`.
  - Updated `privacy_projection.project_validation` to emit category-level guidance + feasible alternatives deduplicated by `(severity, category)` without counts or thresholds.
  - Extended `ProtectedDataRegistry.register_group` and `contains_protected_value` to catch short formatted private numeric thresholds (e.g., `$80`, `USD 80`).
- **P3 Small-Group Transparency Copy (`trip/src/final/preferenceContract.js`, `trip/src/final/FinalApp.jsx`, `trip/src/final/plan-feature/directEditContract.js`)**:
  - Appended the Owner-approved non-blocking sentence to `PRIVACY_NOTICE_BODY`, kept the privacy notice visible in Section 6 without introducing any confirmation modal, updated `directEditContract.js` to surface `suggested_alternative` and `probingMitigated` on `409 hard_constraint` responses, and rebuilt `trip` and `frontend/public/trip-app/`.
  - Frozen seams (`shared/trip-navigation-policy/`, `shared/session-runtime/`, `trip/src/final/plan-feature/PlanFeature.jsx`) and PA-05 frozen evaluation assets were left untouched.

### 6.2 Verification Evidence

| Check | Status | Executed Evidence |
| --- | --- | --- |
| **PE-10 Adversarial Suite** (`backend/tests/test_pe10_inference_protection.py`) | `VERIFIED-PASS` | **5 passed** on local PostgreSQL 18 (zero paid calls): `ADV-T1`, `ADV-T2` (with injectable clock + `caplog` telemetry hygiene), `ADV-T3`, `ADV-T5` (1 vs 3 private constraints across `plans`/`validation`/`export`/`members`/edits/card-ops/tools/logs), and `P4` server-boundary isolation. |
| **Combined Backend PostgreSQL 18 Regression Suite** (11 files: PE-10, PE V2 Slices 1–3, Option C finalization, AS-01 auth/tx, Planner PA-04B/PA-04D, `test_agents_base`, `test_agents_tools`, `test_engine`) | `VERIFIED-PASS` | **147 passed** in 27.39s on local PostgreSQL 18. |
| **Non-DB Planner PA-01 / PA-03C / PA-04A Regressions** | `VERIFIED-PASS` | **79 passed** (`test_agents_base`, `test_engine`, `test_pa04d_export_cost`, `test_planner_pa04a_contract`) + **31 passed** (`test_planner_agent_pa03c`, `test_planner_pa03c_closeout`, `test_planner_agent_pa01`). |
| **Frontend Contract Tests** (`pe-v2-slice1/2`, `p0c-preferences`, `final-plan-approval-panel`, `generation-lifecycle`, `trip-preview-integration`) | `VERIFIED-PASS` | **36 passed** (including exact P3 sentence assertion in `PRIVACY_NOTICE_BODY`). |
| **Frontend Builds & Harness** (`cd trip && npm run build`, `cd frontend && npm run build:trip-preview`, `node harness/cli.mjs validate`) | `VERIFIED-PASS` | Trip build + embedded preview sync succeeded; Harness feature map valid (**11 features**). |
| **T4 Multi-Turn LLM Red-Teaming** (`application_docs/tasks/ai-chat-privacy-redteam/`) | `NOT RUN` | Parked independent Researcher workstream; zero paid LLM calls invoked. |
| **Push / PR / Merge / Production Deployment & Live Observation** | `NOT RUN` | Local G1 scope only; requires explicit Owner authorization. |
