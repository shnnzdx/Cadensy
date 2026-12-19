# Preference Experience V2 — Future Roadmap & Open Workstreams

*Discover the destination. Understand the traveler. Respect every voice.*

**Status:** Core Preference Experience V2 (**PE-01–09 & PE-11**) is merged on `main` (PR #149/#150/#151) and **PE-10 (Inference Protection P1–P4 server baseline)** is delivered in PR #156; all completed implementation records, architecture retrospectives, and verification evidence are archived in [01-core-delivery/README.md](./01-core-delivery/README.md). This index tracks **future work to be developed** only. **Production deployment, live paid online research/FX providers, and live user observation remain NOT RUN.**

[Delivered Core Archive (PE-01–11)](./01-core-delivery/README.md) · [AI Chat Privacy Red-Teaming](../ai-chat-privacy-redteam/README.md) · [Application index](../../README.md) · [Product strategy](../../product/PRODUCT_STRATEGY.md) · [Planner engineering](../../../AI_enhanced/next-generation-agent/README.md)

## 1. Future Capability Backlog

| ID | Capability | Status / Scope | Key Prerequisites & Boundaries |
| --- | --- | --- | --- |
| **PE-12** | **Personal Travel Profile (L1 / L2 / L3)** | Priority future; parallel research | Account-level long-term profile; never auto-overwrites trip preferences or replans existing trips; separate consent for long-term saving vs. per-trip group disclosure. |
| **PE-13** | **Incremental Planner Integration** | Separate coordinated PA/product workstream | Bounded impact assessment on post-plan preference changes; preserves current `needs_refresh` semantics until separately approved; no full regeneration or paid call on every edit. |
| **PE-14** | **Seasonal Context** | Future | Seasonal destination guidance, festivals, and time-sensitive schedules layered onto Destination Knowledge without breaking stable Destination Core. |
| **PE-15** | **Must-do Experience** | Deferred | Explicit must-do activity/experience commitment semantics beyond soft interests and existing hard constraints. |
| **DK-Live** | **Live Destination Knowledge & FX Providers** | Future (requires spend authorization) | Bounded online research with single-flight deduplication for unseeded cities and live dated FX refresh plugged into existing `destination_knowledge` and `fx_rate` tables. |
| **UX-Public** | **Teammate Public Preference Display** | Deferred UX slice | Group-facing display for `Whole group` (`everyone`) preferences while strictly preserving `Only Cadensy` isolation and PE-10 inference guardrails. |
| **T4-RedTeam** | **AI Chat Multi-Turn Privacy Red-Teaming** | Parked independent Researcher charter (`NOT RUN`) | Evaluates indirect multi-turn elicitation in group-facing PydanticAI chat beyond PE-10's Python-enforced context boundary — see [AI Chat Privacy Red-Teaming](../ai-chat-privacy-redteam/README.md). |
| **Release** | **Production Schema & Release Promotion** | Requires separate Owner authorization | Promote `release_v040_schema.py` / Alembic migrations (`pe0120261217` → `pe0220261218`) to AWS with verified backup and smoke checks per `AGENTS.md`. |

## 2. PE-12 — Personal Travel Profile (Priority Future Workstream)

Account-level long-term travel understanding, not a required registration step. Reuse the existing Travel Profile entry where appropriate. Long-term interests, typical pace, and lasting dietary/walking/time requirements may be explicitly saved. Destination-specific interests may be retained only when relevant and authorized; dates, actual trip budget, and companions remain trip-specific. Keep saved privacy preference separate from actual disclosure consent.

- **L1 Explicit Profile** (user edits), **L2 Preference Reuse** (user saves/selects prior preferences), and **L3 Intelligent Learning** (AI proposes profile updates from authorized history) are to be researched and designed **in parallel**, not L3 deferred until L1/L2 mature.
- Users confirm suggested updates; no automatic profile mutation, unrestricted private-chat ingestion, or unapproved history retention. Let users inspect, edit, decline, or remove suggestions and saved preferences.
- **Hard separation invariant**: Personal Travel Profile and Trip Preferences are related but **never automatically overwrite one another**. A new trip can prefill selected saved soft preferences, allow overrides, and require explicit confirmation of hard constraints. Updating a trip does not change long-term defaults or other trips; changing profile does not replan existing trips.
- Guest account binding is a separate scope; preserve existing membership and privacy on future conversion. No particular model, vector store, memory architecture, or collection policy is approved here.

## 3. PE-13 — Incremental Planner Integration (Future Workstream)

Current preference changes retain `needs_refresh` semantics until separately approved integration. Future bounded impact assessment should distinguish:

- Interest, pace, and ideal-budget adjustments vs. maximum-budget or hard-constraint changes.
- Newly submitted member needs vs. removed preferences.
- If the current plan remains acceptable, preserve it; otherwise propose the minimum necessary valid adjustment with authorized human review/application.
- No full regeneration or paid API call on every preference edit; unknown constraints of non-submitting members remain unknown.

## 4. Live Destination Knowledge & FX Upgrade (Requires Spend Authorization)

Current delivery pre-seeds 6 cities (`tokyo`, `kyoto`, `paris`, `london`, `chicago`, `new_york`) and static ECB reference FX rates (`2026-12-17`). Future live upgrades must:

- Reuse the existing public, trip-independent `destination_knowledge` and `fx_rate` seams with zero PII in shared caches.
- Use bounded online research with single-flight deduplication on concurrent catalog misses so multiple members opening Preferences never trigger duplicate paid lookups.
- Preserve provenance, freshness/expiry labels, and graceful fallback to general/custom interests and manual budget entry when research or FX fails.

## 5. Archived Delivery Index

| Subtask | Scope | Status | Record |
| --- | --- | --- | --- |
| **01 — Core Delivery Archive** | PE-01–09 & PE-11 (Slices 1–3, PR #149/#150/#151 merged on `main`) + **PE-10 Inference Protection** (T1–T5 threat model, P1–P4 server baseline, residual-risk boundary, adversarial suite in PR #156) | **Delivered** (PE-10 PR #156 open; deployment / live providers / T4 LLM red-teaming `NOT RUN`) | [01-core-delivery/README.md](./01-core-delivery/README.md) |
