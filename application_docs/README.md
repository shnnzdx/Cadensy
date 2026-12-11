# Cadensy Application Documentation

Status: current documentation index  
Last reviewed: 2026-12-11

Application product and engineering documentation has one home: this directory. AI-agent engineering evidence belongs in [AI_enhanced](../AI_enhanced/README.md); infrastructure and operations belong in [AWS](../AWS/README.md). Do not create a parallel top-level documentation tree.

## Start here

| Area | Source |
| --- | --- |
| Repository setup and overview | [README](../README.md) |
| Operational handoff | [HANDOFF](../HANDOFF.md) |
| Integration status | [Roadmap](../INTEGRATION-ROADMAP.md) |
| Product behavior | [Product rules](product/PRODUCT.md) |
| Product positioning | [Project description](product/PROJECT_DESCRIPTION.md) |
| Unified frontend (frontend, trip, shared) | [Frontend architecture](architecture/frontend-architecture.md) |
| Backend | [Backend architecture](architecture/backend-architecture.md) |
| Trip context | [Trip-independent X-Trip-Id](architecture/trip-independent-x-trip-id.md) |
| Active task — lean architecture v0.4.0 | [Task home (scope, B1–B5, migration preflight, API manifest)](tasks/lean-architecture-v040/README.md) |
| Active task — governed realtime collaboration V2 | [Task home (product, API, A0, roadmap, evidence)](tasks/governed-realtime-collaboration/README.md) |
| Completed task — product-wide visual unification (Increment 02) | [Closed task record (Urban Cartography V1.1 across all 7 pages, PR #96 merged)](tasks/product-wide-visual-unification/README.md) |
| Engineering harness | [Current guide](../harness/README.md); [V1 historical record](tasks/agent-native-engineering-harness/README.md) |
| Feature designs | [Option C invite](designs/option-c-invite/README.md) |
| Analytics and privacy | [Activation funnel](analytics/activation-funnel.md) |
| Known limitations | [Navigation](known-issues/navigation-known-wrong-behavior.md) |
| Continuation prompts | [General](handoffs/HANDOFF_PROMPT_CURRENT.md), [Backend](handoffs/HANDOFF_PROMPT_BACKEND_REFACTOR_CURRENT.md) |
| Decisions | [Decision records](decisions/README.md) |
| Delivery and QA | [Delivery records](delivery-records/README.md) |
| Research and audits | [Investigations](investigations/README.md) |
| Historical material | [Backend history](backend/README.md), [Frontend history](frontend/README.md), [Archive](_archive/README.md) |

## Classification and lifecycle

- **product/**: current behavior and product definitions.
- **architecture/**: current application architecture, module boundaries and cross-cutting contracts.
- **tasks/**: one living home per active cross-functional feature task; consolidate task-specific product direction, API, decisions, milestones and evidence here. Link shared contracts and historical evidence instead of duplicating them.
- **designs/**: feature design and implementation specifications; identify baseline, addenda and supersession.
- **analytics/**: event definitions, deduplication, metrics and privacy.
- **known-issues/**: current known limitations, not desired policy.
- **handoffs/**: current continuation prompts; root HANDOFF remains the operational entry.
- **decisions/**: dated decisions, alternatives, rationale and revisit criteria.
- **delivery-records/**: dated implementation, QA, merge, artifact, migration and release evidence.
- **investigations/**: scoped research, audits and debugging evidence.
- **backend/** and **frontend/**: historical area records archived in place for stable references; use architecture/ for current system documentation.
- **_archive/**: superseded proposals, temporary materials and historical handoffs.

Keep the root limited to this index and [AGENTS.md](AGENTS.md). Add new material to the appropriate domain and update the index. Preserve the original conclusions and code pins in dated evidence; add a new record when evidence changes.

Separate design, implementation, CI/QA, merge, artifact publication, protected migration, deployment and live production observation. A merge is not a production release. Do not infer current AWS state from old evidence. Verify relative links after moves. Never store credentials, bearer tokens or unredacted user data.
