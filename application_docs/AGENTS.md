# Application Documentation and Agent Working Rules

Status: current companion to [repository AGENTS.md](../AGENTS.md)  
Last reviewed: 2026-12-09

The root AGENTS.md is authoritative. Follow the [application documentation index](README.md) and its taxonomy. Do not create a parallel top-level docs directory. AWS operations belong in [AWS](../AWS/README.md); AI-agent engineering evidence belongs in [AI_enhanced](../AI_enhanced/README.md).

## Read order

1. [Repository rules](../AGENTS.md), [README](../README.md), [HANDOFF](../HANDOFF.md), [integration roadmap](../INTEGRATION-ROADMAP.md).
2. [Application index](README.md) and the relevant current contract.
3. [Frontend architecture](architecture/frontend-architecture.md) or [Backend architecture](architecture/backend-architecture.md).
4. For backend cleanup, also read the [backend handoff prompt](handoffs/HANDOFF_PROMPT_BACKEND_REFACTOR_CURRENT.md), [backend README](../backend/README.md) and [local development guide](../backend/LOCAL_DEV.md).

## Placement and lifecycle

- Follow the root small-team default: one living task README, concise actual evidence and necessary contract updates; no extra review packet or repeated assessment for routine work.

- Current product, architecture, analytics, known issues and handoff guidance go in their named directories.
- For active cross-functional feature tasks, use one living home in tasks/ for product direction, API contract, tasks, decisions and evidence. Link shared contracts in their established directories; preserve historical pins. The [governed realtime task](tasks/governed-realtime-collaboration/README.md) is the first such home.
- Standalone feature specifications and addenda go in designs/; standalone point-in-time decisions go in decisions/.
- Delivery and QA go in delivery-records/; scoped research and audits go in investigations/.
- Keep historical backend/ and frontend/ handoffs archived in place where relocation would disrupt references. Superseded material goes in _archive/.
- Keep the root limited to README.md and AGENTS.md. No new parallel documentation tree.
- Preserve frozen design/QA evidence and original pins; add newer notes for changes.
- Update current contracts when behavior changes; distinguish repository and actual production state.
- Verify links; preserve session, navigation and Plan workspace ownership; never store secrets or private raw user content.

Design approval is not execution authorization; merge does not imply migration or deployment.
