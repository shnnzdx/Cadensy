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

| Task | Recorded status |
| --- | --- |
| [Collaborative Workspace V2](tasks/collaborative-workspace-v2/README.md) | CW-00–07 merged; maintenance; release readiness and deployment not established |
| [Governed realtime collaboration](tasks/governed-realtime-collaboration/README.md) | v0.3.5 closed |
| [Lean architecture](tasks/lean-architecture-v040/README.md) | v0.4.0 closed; single PydanticAI Chat Runtime |
| [Product-wide visual unification](tasks/product-wide-visual-unification/README.md) | v0.4.1; [frontend release record](tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) |
| [Option C invite](tasks/option-c-invite/README.md) | Historical design, QA and closeout |
| [Product analytics](tasks/product-analytics/README.md) | P0 complete in historical record; production event persistence not verified |
| [Engineering Harness V1](tasks/agent-native-engineering-harness/README.md) | Historical; current [Harness guide](../harness/README.md) |
| [PA-05E.1 controlled draft progression](tasks/pa05e1-controlled-draft-progression/README.md) | Offline experiment; Architect review pending |
| [PA-05E.2 evidence-driven planning](tasks/pa05e2-evidence-driven-planning/README.md) | Offline engineering evidence; Architect review pending |
| [PA-05E.2.1 live readiness](tasks/pa05e21-live-readiness/README.md) | Offline preflight; ready with known risks, Owner authorization pending |
| [PA-05E.2.1a final preflight](tasks/pa05e21a-final-preflight/README.md) | Two-day offline preflight; Owner and quota confirmation required |
| [PA-05E.4 isolated semantic planning](tasks/pa05e4-isolated-semantic-planning/README.md) | Offline evaluation and live evidence preservation; separate Owner authorization required |
| [PA-05E.4.1 semantic probe](tasks/pa05e41-isolated-semantic-probe/README.md) | Stopped after one request on reported model mismatch |
| [PA-05E.4.2 duration ablation](tasks/pa05e42-duration-decision-ablation/README.md) | Offline comparison prepared; separate Owner authorization required |

One task, one home. Keep decisions, design, investigations, QA and release evidence with the task. Split only when useful; preserve original pins and distinguish merge, release and live observation. Current contracts stay in their domain. Historical records do not override current source. [Release v0.4.1](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) is recorded evidence, not live inspection.
