# AI Engineering

*Grounded suggestions. Durable conversations. Human control.*

[Cadensy](../README.md) · [Runtime source](../backend/app/agents/) · [Evaluation](../backend/evals/) · [Releases](https://github.com/shnnzdx/Cadensy/releases)

**AI proposes. Rules protect. Humans decide.**

This is the canonical AI engineering entry point. The research direction agreed on December 12, 2026 is distinct from implemented and released behavior.

| Track | Read |
| --- | --- |
| **Active — Next-generation Agent research** | [Decision Record 001 and living roadmap](next-generation-agent/README.md). Phase 00 delivered; next: Agent Harness Engineering. |
| **Archive — Previous AI optimization** | [Historical engineering index](archive/README.md), audit, PR-00 through PR-09, evaluation artifacts and release evidence. |
| Current application contracts | [v0.4.0 architecture decisions](../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) and [agent source map](../backend/app/agents/AI_AGENT_SUMMARY.md). |
| Research advisor | [AI Agent Research & Engineering Advisor skill](https://github.com/shnnzdx/Skills/tree/main/skills/ai-agent-research-advisor). |

## Recorded implementation baseline

The previous source audit confirmed PydanticAI Core for Chat, DeepSeek, scoped read tools, typed outcomes, server-owned durable PostgreSQL conversation, and separate candidate-based Planner generation via `base.call_model()`. Authoritative changes remain in deterministic application services. This baseline is a point-in-time source observation, not a live deployment inspection.

The historical index records v0.4.1 release evidence, deterministic V2 8/8 (zero violations in its fixture suite), and three bounded live DeepSeek smoke submissions. See [previous engineering evidence](archive/README.md) for conditions and limitations. None establish broad real-model accuracy, adoption, or general safety.

## Agreed research direction

Application Agent Harness (select capabilities rather than wholesale adoption); Agentic Search; agentic planning with independent constraint enforcement; Group Intelligence; and continuous Evaluation. Unified assistant experience with specialized execution paths, retaining existing Workflow as a comparison baseline. Implementation, models, provider selection and optimization experiments remain open; see the active record.

## Archive policy

The old `AI_enhanced/` phase hierarchy is now under [archive/](archive/README.md). All 140 original file blobs are retained, including the former index as `README.original.txt`. The navigable archive index has updated links and historical labels. The [original snapshot](https://github.com/shnnzdx/Cadensy/tree/c3d30b1c30d7ccbb3d72b3769ec2443d61d3511b/AI_enhanced) preserves original paths and relative links for evidence reconstruction. Historical commands, source paths and hashes describe their original checkpoint; do not rewrite them to imply current execution. Use the pinned snapshot if an old path or link no longer resolves.

For local checks see [Engineering Harness](../harness/README.md) and [local development](../backend/LOCAL_DEV.md); for live release evidence see [AWS](../AWS/README.md). No roadmap entry authorizes paid model calls, deployments or merges.
