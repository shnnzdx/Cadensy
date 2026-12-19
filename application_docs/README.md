# Application Documentation

*One product. Clear ownership. Traceable decisions.*

[Cadensy](../README.md) · [AI Engineering](../AI_enhanced/README.md) · [AWS](../AWS/README.md) · [Harness](../harness/README.md)

## Current contracts

| Directory | Responsibility |
| --- | --- |
| [product/](product/) | Product behavior and positioning |
| [architecture/](architecture/README.md) | Current application architecture and contracts |
| [analytics/](analytics/activation-funnel.md) | Events, metrics, privacy and deduplication |
| [designs/](designs/) | Shared design standards |
| [tasks/](tasks/) | One home per task: design, decisions, investigations, development, QA and delivery |
| [maintenance/](maintenance/README.md) | Continuation and known issues |
| [assets/](assets/) | Presentation assets |
| [_archive/](_archive/README.md) | Historical proposals, handoffs, standalone evidence |

Start with [repository rules](../AGENTS.md), [documentation rules](AGENTS.md), [root handoff](../HANDOFF.md) and the relevant contract. [Product strategy & business blueprint](product/PRODUCT_STRATEGY.md) records Owner-confirmed directions and the roadmap; [product logic](product/PRODUCT.md) describes current repository behavior and [project description](product/PROJECT_DESCRIPTION.md) summarizes positioning. Accepted implementation contracts and source govern current behavior; roadmap approval does not establish implementation or deployment. [GitHub presentation](designs/github-presentation/README.md) defines public presentation.

## Task homes

Planner-specific engineering, historical PA-03/04 tasks and acceptance evidence are maintained in the [Planner AI engineering task archive](../AI_enhanced/next-generation-agent/tasks/README.md). Application-wide contracts and other tasks remain here.

| Task | Recorded status |
| --- | --- |
| [Architecture north star](tasks/architecture-north-star/README.md) | Proposed pre-launch priorities, pilot metrics and criteria for future changes |
| [Collaborative Workspace V2](tasks/collaborative-workspace-v2/README.md) | CW-00–07 merged; maintenance; release readiness and deployment not established |
| [Application Stability](tasks/application-stability/README.md) | Task 01 closed; AS-01–04 merged; 8 fixed, BUG-06 deferred; deployment not established |
| [Preference Experience V2](tasks/preference-experience-v2/README.md) | Design 01–06 Owner-confirmed; technical design and implementation pending |
| [Governed realtime collaboration](tasks/governed-realtime-collaboration/README.md) | v0.3.5 closed |
| [Lean architecture](tasks/lean-architecture-v040/README.md) | v0.4.0 closed; single PydanticAI Chat Runtime |
| [Product-wide visual unification](tasks/product-wide-visual-unification/README.md) | v0.4.1; [frontend release record](tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) |
| [Option C invite](tasks/option-c-invite/README.md) | Historical design, QA and closeout |
| [Product analytics](tasks/product-analytics/README.md) | P0 complete in historical record; production event persistence not verified |
| [Engineering Harness V1](tasks/agent-native-engineering-harness/README.md) | Historical; current [Harness guide](../harness/README.md) |

One task, one home. Keep decisions, design, investigations, QA and release evidence with the task. Split only when useful; preserve original pins and distinguish merge, release and live observation. Current contracts stay in their domain. Historical records do not override current source. [Release v0.4.1](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) is recorded evidence, not live inspection.
