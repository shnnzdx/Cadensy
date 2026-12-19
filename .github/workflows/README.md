# Active GitHub Actions Workflows

Status: current operator map
Last reviewed: 2026-12-10

Only workflows that remain valid CI, artifact, release, or production-operation entry points belong in this directory. Completed setup workflows and superseded release paths are preserved under [`../../AWS/archive/workflows/`](../../AWS/archive/workflows/README.md), where GitHub will not expose them as runnable Actions.

## Active workflow inventory

| Category | Workflow | Trigger | Responsibility |
| --- | --- | --- | --- |
| CI | `build-validation.yml` | pull request, push (`main`), manual | Classifies documentation versus code changes; validates changed Markdown links and runs 4-shard parallel backend regression + frontend/image checks for code changes |
| Artifacts | `artifact-backend-images.yml` | protected manual dispatch | Build and publish digest-addressed backend and migration images only after a successful matching main CI run; no deployment |
| Artifacts | `artifact-frontend-images.yml` | protected manual dispatch | Build and publish a digest-addressed frontend image only after a successful matching main CI run; no deployment |
| Release | `release-ec2.yml` | protected manual dispatch (`Main`) | Deploy immutable ECR digests (`full`, `backend`, or `frontend`) to the single-EC2 + Caddy host (`i-09941dadfacc81c30`) via AWS SSM, with optional Alembic migration and live HTTPS verification |
| Operations | `cloud-fixed-accounts-upsert.yml` | protected manual dispatch | Upsert the two fixed cloud accounts through an isolated ECS task |
| Operations | `cloud-demo-purge.yml` | protected manual dispatch | Remove obsolete demo data through an isolated ECS task |
| Operations | `operation-public-production-e2e.yml` | manual dispatch | Run browser acceptance against the public production URL |

## Frozen boundaries

- CI validates source; it does not publish or deploy.
- Pure documentation changes run the `Documentation — Relative Link Check` job. Required code jobs are intentionally skipped with a successful conclusion, preserving `main` branch protection without consuming application-test runners.
- Artifact workflows publish immutable-addressed build outputs only after explicit dispatch with a matching successful CI run, source SHA, and main ancestry. They never update ECS, run migrations, or change data.
- `release-ec2.yml` is the active release entry point (replacing the retired ECS `release-daily-v040.yml`). It requires `Main` approval, exact CI provenance (including non-skipped required application CI jobs), immutable digest inputs passed via `env:`, and a source committed to main. Frontend-only cannot invoke a migration and requires successful preflight. Backend/full releases run the recognized forward schema decision under advisory lock. Legacy V035→V040 data disposal still requires `component=full`, explicit disposal confirmation, verified active RDS instance + available manual snapshot, service quiescence (`desired-count=0`), disabled ECS automatic rollback (`rollback=false`), and maintenance-hold on failure.
- The current additive CW-07 target is `d31f07b4c82a`; recognized V040/CW-01/CW-06 schema heads advance forward, and the CW-07 head is verified read-only. Backend releases retain the V040 runtime task-definition compatibility profile (retired B2C/B2D/B2E/B3 gates removed and conversation retention enabled), separate from migration-runner `prepare_ecs_task_definition.py`. Every promotion proves PRIMARY ECS deployment `taskDefinition == candidate` and `rolloutState == COMPLETED` before HTTPS health checks.
- ECR lifecycle `keep-*` is capped at 20, not permanent protection. `validate_v040_ecr_protection.py` validates the complete post-change protected unique-digest set before idempotently adding candidate tags; obsolete protection tags are retired manually only after all ECS, rollback, and recovery dependencies have ended.
- Data operations remain separate from release operations so an account repair or demo purge cannot inherit deployment permissions accidentally.
- All AWS mutation workflows must be dispatched from `main` and use the protected `Main` environment where specified.

## Consolidation policy

Do not add a new top-level workflow for a one-time setup phase. Prefer an existing release/operations entry point, a reviewed script invoked by it, or a dated archived runbook. A new workflow is justified only when it owns a distinct permission, approval, trigger, rollback, or evidence boundary.

Backend and frontend artifacts intentionally remain independently dispatchable, but both share the same CI-provenance and main-ancestry contract.

## Release tooling

Host-side CD01 helpers live under [`.github/scripts/cd01/`](../scripts/cd01/README.md). Keep them outside the documentation-only AWS/ domain so changes receive code CI. Workflows that check out immutable source/tooling SHAs resolve the legacy root location or the current location only after their existing ancestry checks. The backend image's `backend/scripts/cd01/` is a separate runtime boundary and remains unchanged. Historical release records retain the paths at their original code pins.

The V040 local migration proof and Owner-authorized release contract are maintained in the [V040 living README](../../application_docs/tasks/lean-architecture-v040/README.md). This documentation does not authorize an AWS operation.
