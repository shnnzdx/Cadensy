# Active GitHub Actions Workflows

Status: current operator map
Last reviewed: 2026-12-10

Only workflows that remain valid CI, artifact, release, or production-operation entry points belong in this directory. Completed setup workflows and superseded release paths are preserved under [`../../AWS/archive/workflows/`](../../AWS/archive/workflows/README.md), where GitHub will not expose them as runnable Actions.

## Active workflow inventory

| Category | Workflow | Trigger | Responsibility |
| --- | --- | --- | --- |
| CI | `build-validation.yml` | pull request, push, manual | Classifies documentation versus code changes; validates changed Markdown links and runs required regression gates only for code changes |
| Artifacts | `artifact-backend-images.yml` | protected manual dispatch | Build and publish digest-addressed backend and migration images only after a successful matching main CI run; no deployment |
| Artifacts | `artifact-frontend-images.yml` | protected manual dispatch | Build and publish a digest-addressed frontend image only after a successful matching main CI run; no deployment |
| Release | `release-daily-v040.yml` | protected manual dispatch | The single V040 daily entry point for frontend-only, backend-only, or coordinated promotion; it applies the controlled schema decision only when backend is selected |
| Operations | `cloud-fixed-accounts-upsert.yml` | protected manual dispatch | Upsert the two fixed cloud accounts through an isolated ECS task |
| Operations | `cloud-demo-purge.yml` | protected manual dispatch | Remove obsolete demo data through an isolated ECS task |
| Operations | `operation-public-production-e2e.yml` | manual dispatch | Run browser acceptance against the public production URL |

## Frozen boundaries

- CI validates source; it does not publish or deploy.
- Pure documentation changes run the `Documentation — Relative Link Check` job. Required code jobs are intentionally skipped with a successful conclusion, preserving `main` branch protection without consuming application-test runners.
- Artifact workflows publish immutable-addressed build outputs only after explicit dispatch with a matching successful CI run, source SHA, and main ancestry. They never update ECS, run migrations, or change data.
- `release-daily-v040.yml` is the only new release entry point. It requires `Main` approval, exact CI provenance, immutable digest inputs, and a source committed to main. Frontend-only cannot invoke a migration. Backend/full runs a schema task that verifies an equal V040 head without mutation, recognizes only the v0.3.5 head for the one-way migration, and rejects unknown/ahead revisions; the v0.3.5 path requires maintenance/backup references and explicit disposal confirmation.
- The reviewed V040 head is `e5f6a7b8c9d0`. Deployment is digest-pinned, uses ECS circuit-breaker rollback and HTTPS health checks. It has no runtime-profile switching path and never uses a v0.3.5 image against a V040 database.
- ECR lifecycle `keep-*` is capped at 20, not permanent protection. The daily workflow protects candidate digest pairs only after proving the cap; it does not automatically retire a protection tag.
- Data operations remain separate from release operations so an account repair or demo purge cannot inherit deployment permissions accidentally.
- All AWS mutation workflows must be dispatched from `main` and use the protected `Main` environment where specified.

## Consolidation policy

Do not add a new top-level workflow for a one-time setup phase. Prefer an existing release/operations entry point, a reviewed script invoked by it, or a dated archived runbook. A new workflow is justified only when it owns a distinct permission, approval, trigger, rollback, or evidence boundary.

Backend and frontend artifacts intentionally remain independently dispatchable, but both share the same CI-provenance and main-ancestry contract.

## Release tooling

Host-side CD01 helpers live under [`.github/scripts/cd01/`](../scripts/cd01/README.md). Keep them outside the documentation-only AWS/ domain so changes receive code CI. Workflows that check out immutable source/tooling SHAs resolve the legacy root location or the current location only after their existing ancestry checks. The backend image's `backend/scripts/cd01/` is a separate runtime boundary and remains unchanged. Historical release records retain the paths at their original code pins.

The V040 local migration proof and Owner-authorized release contract are maintained in the [V040 living README](../../application_docs/tasks/lean-architecture-v040/README.md). This documentation does not authorize an AWS operation.
