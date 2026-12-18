# AI Engineering

*Grounded suggestions. Durable conversations. Human control.*

[Cadensy](../README.md) · [Runtime source](../backend/app/agents/) · [Evaluation](../backend/evals/) · [Releases](https://github.com/shnnzdx/Cadensy/releases)

**AI proposes. Rules protect. Humans decide.**

This is the canonical AI engineering entry point. The research direction agreed on December 12, 2026 is distinct from implemented and released behavior.

| Track | Read |
| --- | --- |
| **Active — Next-generation Agent research** | [Living research record](next-generation-agent/README.md). PA-04 complete; PA-05 Pilots 04–06 merged. Draft #139 Holdout and live diagnosis remain unmerged. [PA-05E handoff](next-generation-agent/HANDOFF.md) covers the proposed hybrid workflow and pending offline experiment. |
| **Active — Planner Agent development** | [First-principles development plan](next-generation-agent/PLANNER_AGENT_DESIGN.md). Planner first, Chat enhancement later. [Planner task records and acceptance evidence](next-generation-agent/tasks/README.md). |
| **Archive — Previous AI optimization** | [Historical engineering index](archive/README.md), audit, PR-00 through PR-09, evaluation artifacts and release evidence. |
| Current application contracts | [v0.4.0 architecture decisions](../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) and [agent source map](../backend/app/agents/AI_AGENT_SUMMARY.md). |
| Research advisor | [AI Agent Research & Engineering Advisor skill](https://github.com/shnnzdx/Skills/tree/main/skills/ai-agent-research-advisor). |

## Recorded implementation baseline

The previous source audit confirmed PydanticAI Core for Chat, DeepSeek, scoped read tools, typed outcomes, server-owned durable PostgreSQL conversation, and separate candidate-based Planner generation via `base.call_model()`. Authoritative changes remain in deterministic application services. This baseline is a point-in-time source observation, not a live deployment inspection.

The historical index records v0.4.1 release evidence, deterministic V2 8/8 (zero violations in its fixture suite), and three bounded live DeepSeek smoke submissions. See [previous engineering evidence](archive/README.md) for conditions and limitations. None establish broad real-model accuracy, adoption, or general safety.

## Agreed research direction

Build a formal adaptive Planner Agent from first principles, not an experimental demo or a wrapper around the old fixed Workflow. The Owner has chosen the Planner-first sequence: rethink requirements, search, tools, planning, constraints, working state, validation and evaluation before selecting what to reuse, adapt, replace or build. The existing implementation is a reference, not the design specification.

The Chat Agent remains on PydanticAI, with Pydantic AI Harness as its later enhancement direction. For Planner, PA-01 selected LangChain/LangGraph with native middleware and a minimal travel-scoped Harness after auditing Deep Agents; the Deep Agents package was not installed by that decision. Shared domain authority does not require identical frameworks. Agentic Search, Group Intelligence and continuous Evaluation remain central. See the [Planner development plan](next-generation-agent/PLANNER_AGENT_DESIGN.md) for scope, architecture, unresolved choices and delivery sequence.

## Archive policy

The old `AI_enhanced/` phase hierarchy is now under [archive/](archive/README.md). All 140 original file blobs are retained, including the former index as `README.original.txt`. The navigable archive index has updated links and historical labels. The [original snapshot](https://github.com/shnnzdx/Cadensy/tree/c3d30b1c30d7ccbb3d72b3769ec2443d61d3511b/AI_enhanced) preserves original paths and relative links for evidence reconstruction. Historical commands, source paths and hashes describe their original checkpoint; do not rewrite them to imply current execution. Use the pinned snapshot if an old path or link no longer resolves.

For local checks see [Engineering Harness](../harness/README.md) and [local development](../backend/LOCAL_DEV.md); for live release evidence see [AWS](../AWS/README.md). No roadmap entry authorizes paid model calls, deployments or merges.
