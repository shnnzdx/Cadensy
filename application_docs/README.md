# Application Documentation

*One product. Clear ownership. Traceable decisions.*

[Cadensy](../README.md) · [AI Engineering](../AI_enhanced/README.md) · [Cloud Infrastructure](../AWS/README.md) · [Engineering Harness](../harness/README.md)

This directory is the home of Cadensy's product contracts, application architecture, feature designs, and engineering evidence. It connects what the product is intended to do with how it is implemented, verified, and delivered.

**Documentation baseline:** [v0.4.1](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) · Reviewed 2026-12-11. Release records describe recorded evidence, not a fresh inspection of production.

## Start here

| Area | Read first | Purpose |
| --- | --- | --- |
| Product | [Product logic](product/PRODUCT.md) · [Project description](product/PROJECT_DESCRIPTION.md) | Product intent, roles, privacy and planning behavior |
| Architecture | [Architecture index](architecture/README.md) · [Frontend](architecture/frontend-architecture.md) · [Backend](architecture/backend-architecture.md) | Application boundaries and source ownership |
| Engineering | [Repository rules](../AGENTS.md) · [Documentation rules](AGENTS.md) · [Harness](../harness/README.md) | Feature discovery, targeted verification and working conventions |
| Delivery | [Delivery records](delivery-records/README.md) · [Operational handoff](../HANDOFF.md) · [Integration roadmap](../INTEGRATION-ROADMAP.md) | Recorded changes, release evidence and continuation context |
| GitHub presentation | [Presentation and release standard](designs/github-presentation/README.md) | Public README, Mermaid, repository metadata, social preview and release-note conventions |

> **Reading precedence:** Some linked product, architecture, roadmap and handoff documents retain pre-v0.3.5 or pre-v0.4.0 descriptions. For direct editing, collaboration, retired APIs and the single PydanticAI Chat Runtime, start with the accepted milestone records below and verify against the relevant current source. Do not revive superseded behavior merely because an older document calls it current.

## Documentation map

```mermaid
flowchart TD
    R["Application documentation"]
    P["Product & architecture<br/>Current contracts"]
    T["Tasks & designs<br/>Feature development"]
    E["Decisions & delivery<br/>Engineering evidence"]
    H["Handoffs & known issues<br/>Continuation context"]
    A["Historical archives<br/>Original records"]
    R --- P
    R --- T
    R --- E
    R --- H
    R --- A
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef standard fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    class R primary;
    class P,T,E,H standard;
    class A neutral;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG APP-01 — Documentation map · Responsibilities, not a physical directory tree.*

AI-agent engineering evidence belongs in [`AI_enhanced/`](../AI_enhanced/README.md). Cloud infrastructure and operations belong in [`AWS/`](../AWS/README.md). The executable feature map and verification tooling belong in [`harness/`](../harness/README.md). Keep application documentation within this directory rather than creating a parallel top-level documentation tree.

## Product and application contracts

| Document | Scope |
| --- | --- |
| [Product logic](product/PRODUCT.md) | Shared plan, roles, preferences, privacy and product rules; read with the accepted V2 and v0.4.0 records |
| [Project description](product/PROJECT_DESCRIPTION.md) | Product positioning and design intent; legacy examples are not current routing rules |
| [Frontend architecture](architecture/frontend-architecture.md) | Public site, embedded Trip workspace and shared runtime ownership |
| [Backend architecture](architecture/backend-architecture.md) | API, domains, persistence and transactions; older decision/runtime descriptions are superseded by v0.4.0 |
| [Trip-independent X-Trip-Id](architecture/trip-independent-x-trip-id.md) | Pinned evidence for trip-context behavior |
| [Option C invite design](designs/option-c-invite/README.md) | Invitation specification and implementation addenda |
| [Activation funnel](analytics/activation-funnel.md) | Analytics definitions, deduplication and privacy boundaries |
| [Navigation limitations](known-issues/navigation-known-wrong-behavior.md) | Recorded known issues; verify against current behavior before acting |

## Engineering milestones

Completed work remains available as point-in-time evidence. A closed task is not an active implementation assignment.

| Milestone | Recorded status | Engineering record |
| --- | --- | --- |
| Governed real-time collaboration V2 · v0.3.5 | Closed · release recorded, Dec 10 | [Task and retrospective](tasks/governed-realtime-collaboration/README.md) |
| Lean Architecture · v0.4.0 | Closed · release accepted, Dec 10–11 | [Task and retrospective](tasks/lean-architecture-v040/README.md) |
| Collaborative Workspace V2 (CW) | CW-00–06 integrated in Main; CW-07 implementation and merge gates complete on PR #121; Owner review/merge decision pending; release readiness remains separate | [Design and tasks](tasks/collaborative-workspace-v2/README.md) · [Architecture contracts](architecture/README.md) · [Parallel Planner track](../AI_enhanced/next-generation-agent/README.md) |
| Engineering Harness V1 | Historical implementation record | [V1 evidence](tasks/agent-native-engineering-harness/README.md) · [Current guide](../harness/README.md) |
| Product-wide visual unification · v0.4.1 | Closed · PR #96 merged; frontend release separately recorded | [Task record](tasks/product-wide-visual-unification/README.md) · [Release evidence](delivery-records/2026-12-11-frontend-experience-upgrade-release.md) |
| Option C invite | Merge and production close-out recorded, Dec 8 | [Delivery evidence](delivery-records/option-c-invite/README.md) |

### Collaboration and lean architecture

The accepted [V2 collaboration record](tasks/governed-realtime-collaboration/README.md) documents direct editing, durable majority protection, Organizer Protected Edit, Change Request, booking, offline updates, and PostgreSQL-backed SSE. The [v0.4.0 architecture decision record](tasks/lean-architecture-v040/01-architecture-decisions.md) documents the subsequent retirement of legacy decision paths and the consolidation of the official Chat Runtime.

For the rationale behind the architectural changes, the v0.4.0 retrospective provides four focused reading paths:

| Reading path | Document |
| --- | --- |
| Architecture and trade-offs | [Architecture & Decision Record](tasks/lean-architecture-v040/01-architecture-decisions.md) |
| Execution and coordination | [Lead Execution Journal](tasks/lean-architecture-v040/02-lead-execution-journal.md) |
| Production evidence and cost | [Production Incident & Cost](tasks/lean-architecture-v040/03-production-incident-and-cost.md) |
| Technical study and interview review | [Interview Study Guide](tasks/lean-architecture-v040/04-interview-study-guide.md) |

### Release evidence

The [v0.4.1 release](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) records the frontend experience upgrade, product-wide visual unification and local Harness portability changes. Its tag includes PR #100; the mobile Invite CSS adjustment in that PR was not separately promoted to production at the recorded checkpoint. The frontend deployment from PR #96 and unchanged v0.4.0 backend are documented in the [frontend-only release record](delivery-records/2026-12-11-frontend-experience-upgrade-release.md).

## Directory guide

| Directory | Ownership and lifecycle |
| --- | --- |
| [`product/`](product/) | Product behavior and positioning; maintain current contracts |
| [`architecture/`](architecture/) | Application architecture, module boundaries and cross-cutting contracts |
| [`tasks/`](tasks/) | One living home per active cross-functional task; retain closed task records as evidence |
| [`designs/`](designs/) | Feature specifications, addenda and supersession history |
| [`analytics/`](analytics/) | Event definitions, deduplication, metrics and privacy |
| [`known-issues/`](known-issues/) | Known limitations, not desired policy |
| [`handoffs/`](handoffs/) | Continuation prompts; root HANDOFF remains the operational entry |
| [`decisions/`](decisions/README.md) | Dated decisions, alternatives, rationale and revisit criteria |
| [`delivery-records/`](delivery-records/README.md) | Implementation, QA, merge, artifact, migration and release evidence |
| [`investigations/`](investigations/README.md) | Scoped research, audits and debugging evidence |
| [`backend/`](backend/README.md) · [`frontend/`](frontend/README.md) | Historical area records archived in place; use architecture/ and accepted milestones for current behavior |
| [`_archive/`](_archive/README.md) | Superseded proposals, temporary material and historical handoffs |

## Working with the documentation

Follow the repository's [AGENTS.md](../AGENTS.md) and the [application documentation rules](AGENTS.md). For new cross-functional tasks, keep product direction, API contracts, decisions, milestones and focused evidence in one living task README. Link shared contracts instead of duplicating them. Keep this directory's root limited to README.md and AGENTS.md.

```mermaid
flowchart LR
    D["Design"] --> I["Implementation"] --> V["CI / QA"] --> M["Merge"]
    M -.-> A["Artifact publication"]
    A -.-> R["Authorized release"]
    R --> O["Production observation"]
    classDef standard fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    classDef human fill:#FBF1EC,stroke:#C98870,color:#8A4F3D,stroke-width:1px;
    class D,I,V,M standard;
    class A,O neutral;
    class R human;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG APP-02 — Evidence boundaries · A merge does not authorize or prove a production release. Migration, when required, is separately authorized and recorded.*

- Update affected current contracts when behavior changes; preserve historical conclusions and original commit pins.
- Distinguish design, implementation, CI/QA, merge, artifact publication, protected migration, deployment and live production observation. Not every task requires every stage.
- Verify relative links after moves. Never store credentials, bearer tokens or unredacted private user content.
- Prefer targeted executable checks to repeated review documents. Use the [Engineering Harness](../harness/README.md) where a supported feature is mapped.

## Continue development

| Need | Entry point |
| --- | --- |
| General continuation | [Current handoff prompt](handoffs/HANDOFF_PROMPT_CURRENT.md) |
| Backend continuation | [Backend handoff prompt](handoffs/HANDOFF_PROMPT_BACKEND_REFACTOR_CURRENT.md) |
| Local backend development | [Local development guide](../backend/LOCAL_DEV.md) |
| Frontend and Trip modules | [Frontend guide](../frontend/README.md) · [Trip guide](../trip/README.md) |
| Current implementation constraints | [Repository rules](../AGENTS.md) · [Accepted v0.4.0 architecture](tasks/lean-architecture-v040/README.md) |

---

*Cadensy — One plan. Every voice.*
