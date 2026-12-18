# Application continuation

Status: current reading guidance; repository evidence, not live production inspection.

Read [AGENTS](../../AGENTS.md), root [README](../../README.md), root [HANDOFF](../../HANDOFF.md), [application index](../README.md), relevant source/tests and [Harness](../../harness/README.md).

- [CW V2](../tasks/collaborative-workspace-v2/README.md): CW-00–07 merged; maintenance; release readiness and production deployment separate.
- [Lean Architecture](../tasks/lean-architecture-v040/README.md): retired legacy decision paths, single official PydanticAI Chat Runtime.
- [Planner track](../../AI_enhanced/next-generation-agent/README.md): independent workstream; verify current source/PR.
- [Release schema readiness](../architecture/release-schema-readiness.md), [finalization](../architecture/final-plan-finalization.md), [known issues](KNOWN_ISSUES.md).
- [Cloud EC2 + Caddy runtime and release](../../AWS/EC2_CADDY_MIGRATION_2026-12-17.md): production runs on single-EC2 `t3.small` + Caddy + private RDS (`app.cadensy.top`); releases use [release-ec2.yml](../../.github/workflows/release-ec2.yml) (`Main` approval + AWS SSM) and PR CI uses 4-shard parallel backend regression in [build-validation.yml](../../.github/workflows/build-validation.yml).

For backend work read [architecture](../architecture/backend-architecture.md), [backend guide](../../backend/README.md) and [local development](../../backend/LOCAL_DEV.md). For broad cleanup assess dependencies, transactions, authorization, concurrency and test seams; select the smallest useful change. Routine tasks need no extra assessment packet. Preserve established session/navigation/Plan ownership, privacy, membership checks and persisted authority. Do not merge, deploy, migrate, use paid providers or change production infrastructure without explicit authorization. Historical prompts are in [handoff history](../_archive/handoff-history/).
