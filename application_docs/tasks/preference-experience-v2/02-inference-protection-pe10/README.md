# Subtask 02 — PE-10 Inference Protection Architecture & Threat Model

*Protect member privacy beyond hiding names — without ever weakening hard constraints or promising impossible anonymity.*

**Status:** Owner-confirmed product & architecture design (2026-12-18). Implementation, adversarial test execution, and production observation are **NOT RUN**. This record does not authorize coding, spend, merge, or deployment.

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
