# Cloud Infrastructure & Delivery

*Lean infrastructure. Reproducible releases. Evidence before action.*

[Cadensy](../README.md) · [Application Documentation](../application_docs/README.md) · [AI Engineering](../AI_enhanced/README.md) · [Engineering Harness](../harness/README.md) · [Releases](https://github.com/shnnzdx/Cadensy/releases)

Cadensy runs on a compact AWS architecture designed for a small pre-launch product. Separate frontend and backend containers share a private PostgreSQL database through the backend, with controlled artifact publication, schema-aware releases and explicit operational authorization.

> **Current state · 2026-12-17.** Cadensy migrated from ALB + ECS Fargate to a single `t3.small` EC2 host with Caddy (`i-09941dadfacc81c30`, EIP `3.230.124.156`) sharing the existing private RDS PostgreSQL 18 instance (`tripsync-postgres-pr06b-prod-20261020-01`). Legacy ALB and ECS services were deleted. Aliyun DNS cutover (`app.cadensy.top` `A` → `3.230.124.156`) is complete, Caddy has issued the Let's Encrypt HTTPS certificate, and both EC2 and RDS are **live and verified over HTTPS**. See [EC2 + Caddy migration runbook](EC2_CADDY_MIGRATION_2026-12-17.md). TripSync names are retained where they identify existing resources or historical records.

## Start here

| Goal | Entry point |
| --- | --- |
| Start, stop, or deploy current EC2 setup | [EC2 + Caddy migration and operations runbook](EC2_CADDY_MIGRATION_2026-12-17.md) |
| Open the application | [app.cadensy.top](https://app.cadensy.top) · [API health](https://app.cadensy.top/api/health) |
| Locate AWS resources and consoles | [URL and resource index](TRIPSYNC_AWS_URLS.md) |
| Historical ALB / ACM domain setup | [Custom domain and HTTPS (archived)](archive/CUSTOM_DOMAIN_HTTPS_RESULT.md) |
| Inspect release and CI contracts | [Active workflow inventory](../.github/workflows/README.md) |
| Apply public presentation or release-note conventions | [GitHub presentation and release standard](../application_docs/designs/github-presentation/README.md) |
| Review the current architecture and release decisions | [v0.4.0 architecture retrospective](../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) |
| Review recorded production state | [v0.4.0 release and incident evidence](../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md) · [v0.4.1 frontend delivery](../application_docs/tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) · [v0.4.1 release](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) |

## Cloud Architecture

The public application uses Aliyun-managed DNS pointing to a single `t3.small` EC2 host (`3.230.124.156`) running Caddy (automatic Let's Encrypt HTTPS and path-based reverse proxy) alongside the frontend and backend Docker containers. Path-based routing separates the public site and embedded trip workspace from the FastAPI API. The RDS PostgreSQL database remains private and is not exposed to the public internet.

```mermaid
flowchart TD
    U["Web browser"] --> DNS["Aliyun DNS<br/>app.cadensy.top"]
    DNS -.->|A record · 3.230.124.156| CADDY["Caddy Reverse Proxy<br/>Auto HTTPS · Let's Encrypt"]
    U -->|HTTPS| CADDY
    subgraph VPC["AWS · us-east-1 · vpc-0d1a573d0e3c80907"]
        subgraph EC2["EC2 t3.small · i-09941dadfacc81c30 (Docker Compose)"]
            CADDY -->|Public and workspace routes| F["Frontend container<br/>Vinext + embedded React · :3000"]
            CADDY -->|/api/*| B["Backend container<br/>FastAPI · PydanticAI · :8000"]
        end
        D[("Private RDS<br/>PostgreSQL 18 · db.t4g.micro")]
        B -->|SG TCP 5432| D
    end
    E["Amazon ECR"] -.->|Image pull| EC2
    S["SSM Parameter Store"] -.->|Runtime secrets & SSM admin| EC2
    B --> P["External providers<br/>DeepSeek · Geoapify · Unsplash"]
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef app fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    class CADDY primary;
    class F,B,D app;
    class U,DNS,E,S,P neutral;
    style VPC fill:none,stroke:#8FAFB9,stroke-dasharray:4 4
    style EC2 fill:none,stroke:#254963,stroke-dasharray:2 2
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG AWS-01 — Current logical cloud topology (2026-12-17) · Single-EC2 + Caddy host with private RDS. Legacy ALB and ECS Fargate services have been retired.*

| Layer | Current architecture (2026-12-17) |
| --- | --- |
| Region | `us-east-1` |
| Entry | Aliyun DNS (`A` → `3.230.124.156`), Caddy reverse proxy and automatic Let's Encrypt HTTPS |
| Compute | Single EC2 `t3.small` (`i-09941dadfacc81c30`), Docker Compose (`caddy`, `frontend`, `backend`), **running** |
| Persistence | Private, single-AZ RDS PostgreSQL 18 (`tripsync-postgres-pr06b-prod-20261020-01`, `db.t4g.micro`, 20 GB `gp3`, 1-day automated backups, KMS-encrypted), **available** |
| Delivery | Immutable ECR digests pulled via `/opt/cadensy/deploy.sh` over AWS SSM (no SSH port 22 exposed) |
| Operations | SSM Parameter Store (`/tripsync/backend/prod/*`), EC2 IAM Role (`cadensy-ec2-host-role`), start/stop standby controls |

The design deliberately avoids adding infrastructure without a demonstrated need. It is not a multi-region or high-availability claim. There is no ALB, ECS service, NAT gateway, or VPC endpoint active. See [EC2 + Caddy migration runbook](EC2_CADDY_MIGRATION_2026-12-17.md) for active vs standby cost estimates (~$36/mo active, ~$9.14/mo standby pre-tax).

## Recorded Release Baseline

| Component | Recorded state | Evidence |
| --- | --- | --- |
| Backend | `tripsync-backend:44` | [v0.4.0 release](https://github.com/shnnzdx/Cadensy/actions/runs/48707561767) |
| Frontend | `tripsync-frontend:25` | [Frontend-only release](https://github.com/shnnzdx/Cadensy/actions/runs/48849773208) |
| Database | Alembic `e5f6a7b8c9d0` | [v0.4.0 closeout](../application_docs/tasks/lean-architecture-v040/README.md) |
| Public browser acceptance | Passed, public/anonymous scope | [Run 48853885738](https://github.com/shnnzdx/Cadensy/actions/runs/48853885738) |
| Repository release | v0.4.1, tag source `454ddd3d21ffbb7324f2d1a22dbe0835b69dc7c6` | [Release notes](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) |

The frontend deployment used source `738bc9bb6775a7a2589bc6361a038c7721556671`; the backend remained on the v0.4.0 deployment. PR #100 is included in the v0.4.1 tag but its mobile Invite CSS adjustment was not separately promoted at the recorded checkpoint. The v0.4.1 public smoke is not authenticated production acceptance or a new paid AI test. See the release records for exact image digests and limitations.

## Delivery Architecture

Code acceptance, artifact publication and production promotion are separate evidence boundaries. A merge is not a deployment.

```mermaid
flowchart TD
    S["Reviewed source"] --> CI["CI · exact commit"]
    CI --> M["Main ancestry + matching successful application CI"]
    M --> A["Protected artifact publication"]
    A --> E["ECR · immutable image digests"]
    E --> R["Protected V040 release"]
    R --> P["Component and schema preflight"]
    P -->|Frontend only| F["Frontend promotion<br/>No schema task"]
    P -->|Backend or full| D["Verify actual schema / approved migration"]
    D --> B["Compatible component promotion"]
    F --> H["ECS rollout + ALB / HTTPS checks"]
    B --> H
    H --> V["Scoped production observation"]
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef app fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef human fill:#FBF1EC,stroke:#C98870,color:#8A4F3D,stroke-width:1px;
    class S,CI,M,E,P,F,D,B,H,V app;
    class R primary;
    class A human;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG AWS-02 — Release boundaries · Only authorized dispatches publish artifacts or promote production components.*

| Stage | Workflow | Responsibility |
| --- | --- | --- |
| CI | [build-validation](../.github/workflows/build-validation.yml) | Validate source; documentation-only changes use the relative-link job |
| Artifact | [backend images](../.github/workflows/artifact-backend-images.yml) | Publish runtime and migration images |
| Artifact | [frontend images](../.github/workflows/artifact-frontend-images.yml) | Publish frontend image |
| Release | [release-daily-v040](../.github/workflows/release-daily-v040.yml) | Single protected release entry point |
| Acceptance | [public production E2E](../.github/workflows/operation-public-production-e2e.yml) | Separate public browser verification, not a deployment |

All AWS mutation workflows must use `main` and the protected `Main` environment where specified. Artifact publication requires matching successful, non-skipped application CI, exact source SHA and main ancestry. Use digest-addressed artifacts; do not edit ECS task definitions manually. The [workflow inventory](../.github/workflows/README.md) owns the exact active contract.

### Schema-aware releases and recovery

| Release mode | Schema behavior | Recovery boundary |
| --- | --- | --- |
| Frontend only | No schema task | Compatible frontend rollback |
| Backend/full, same V040 schema (`auto`) | Read-only revision/catalog verification | Verified schema-compatible previous task definition only |
| Full, authorized V035 disposal | Backup and maintenance references, verified snapshot, quiescence, explicit disposal authorization, advisory-locked forward migration | Incompatible automatic rollback disabled; maintain isolation and verify actual state before forward repair or coordinated restore |
| Unknown, ahead or inconsistent revision/catalog | Fail closed | Investigate; no automatic stamp or downgrade |

The V035 disposal path was executed during the v0.4.0 release. Its preservation in the workflow is not permission to repeat it. The older Option C Gate M runbook requires a running backend during its own historical migration; do not transfer that condition to the V040 disposal procedure. See the [V040 contract](../application_docs/tasks/lean-architecture-v040/README.md) and [Option C runbook](runbooks/option-c-invite/CLEANUP-RUNBOOK.md).

## Cost & Resource Efficiency

The December 2026 cost audit compared actual billing with resource inventory before authorized cleanup. It preserved active application and recovery dependencies rather than removing services based on names or low utilization alone.

### Recorded 30-day net cost

| Cost category | Net USD |
| --- | ---: |
| RDS | 27.61 |
| ECS | 17.78 |
| ALB | 16.22 |
| VPC / IPv4 | 14.42 |
| Tax | 3.73 |
| ECR | 1.81 |
| KMS | 0.99 |
| Cost Explorer | 0.08 |
| **Total (unrounded source)** | **82.63** |

*Source: Cost Explorer evidence, 2026-11-10 to 2026-12-10 (end exclusive). Displayed components are rounded; the total follows the original record.*

### Optimization results

| Measure | Before | After cleanup |
| --- | ---: | ---: |
| RDS instances | 2 | 1 |
| Manual snapshots | 7 | 1 |
| Backend ECR unique digests | 210 | 12 |
| Frontend ECR unique digests | 106 | 6 |
| Total ECR unique digests | 316 | 18 |

These are point-in-time cleanup counts. A later recovery snapshot was created; these figures are not a current inventory. ECR object sizes are not deduplicated billed storage.

| Cost outlook | USD |
| --- | ---: |
| Recorded 30-day net baseline | $82.63 |
| Estimated recurring monthly savings | $15–16.50 |
| Estimated new monthly cost | $66–68 |
| Estimated reduction | approximately 18–20% |

Savings are projections, not verified post-cleanup billing. A subsequent complete billing period is needed to measure actual savings. The original record estimates annual savings of $180–198; credits, taxes, new artifacts and snapshots can change actual charges.

```mermaid
flowchart LR
    C["Actual cost"] --> I["Inventory + utilization"]
    I --> D["Dependency + recovery check"]
    D --> A["Owner authorization"]
    A --> V["Cleanup + health verification"]
    V --> N["Next billing period"]
    classDef step fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef human fill:#FBF1EC,stroke:#C98870,color:#8A4F3D,stroke-width:1px;
    class C,I,D,V,N step;
    class A human;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG AWS-03 — FinOps workflow · Verify dependencies and obtain authorization before changing resources.*

ECR lifecycle protection is bounded: `keep-*` count 20, other tagged count 10, untagged age seven days. `keep-*` is not a permanent retention guarantee. Validate the complete protected digest set, including OCI children, candidate/current/rollback/migration/recovery dependencies, and a completed matching lifecycle preview. See [production and cost evidence](../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md) for the complete audit and limitations.

## Operations & Security

| Operation | Approved entry point / reference |
| --- | --- |
| Start / stop / deploy EC2 host | [EC2 + Caddy migration runbook](EC2_CADDY_MIGRATION_2026-12-17.md) |
| Release (legacy ECS V040) | [V040 release workflow](../.github/workflows/release-daily-v040.yml) |
| Fixed cloud accounts | [Runbook](CLOUD_FIXED_ACCOUNTS_RUNBOOK.md) · [protected upsert workflow](../.github/workflows/cloud-fixed-accounts-upsert.yml) |
| Obsolete demo data | [Protected demo purge workflow](../.github/workflows/cloud-demo-purge.yml) |
| Historical ALB / ACM HTTPS | [Aliyun / ACM setup record (archived)](archive/CUSTOM_DOMAIN_HTTPS_RESULT.md) |
| Public acceptance | [Production browser workflow](../.github/workflows/operation-public-production-e2e.yml) |
| Local operator setup | [URL index — local AWS credential source](TRIPSYNC_AWS_URLS.md#local-aws-operator-credential-source) |

- Keep RDS private; use the isolated, approved ECS data-operation workflows instead of exposing the database for laptop access.
- Keep release and data-operation permissions separate. Obtain explicit Owner authorization for AWS changes, migration, destructive cleanup and paid operations.
- The historical local operator setup uses `backend/.env`. AWS CLI does not load that file automatically; verify the approved identity and region in the current shell before operating. Never print, paste or commit secret values. Do not assume the historical workstation setup applies to another environment.
- Recheck current ECS task identity, actual schema, target health and recovery compatibility. A snapshot is not proof of a successful restore drill.
- Production smoke scope must be stated; public-route acceptance does not prove authenticated collaboration, all AI behavior or availability guarantees.

## Engineering History

| Milestone | Evidence |
| --- | --- |
| Initial AWS access, provisioning and cost guardrails | [Master context — archived](archive/TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md) |
| Initial infrastructure and HTTPS | [Completed phases](archive/completed-phases/) · [HTTPS setup — archived](archive/CUSTOM_DOMAIN_HTTPS_RESULT.md) |
| Runtime secrets and provider transition | [Phase 6 secrets plan — archived](archive/PHASE6_RUNTIME_SECRETS_PLAN.md) · [Ollama retirement plan — archived](archive/DEEPSEEK_ONLY_OLLAMA_RETIREMENT_PLAN.md) |
| Option C invite delivery | [Delivery evidence](../application_docs/tasks/option-c-invite/README.md) · [Migration runbook](runbooks/option-c-invite/CLEANUP-RUNBOOK.md) |
| v0.4.0 architecture, release incidents and FinOps | [Architecture decisions](../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) · [Production evidence](../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md) |
| v0.4.1 frontend-only promotion | [Delivery record](../application_docs/tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) · [Release notes](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) |
| Single-EC2 + Caddy migration & ALB/ECS retirement | [EC2 + Caddy migration runbook (2026-12-17)](EC2_CADDY_MIGRATION_2026-12-17.md) |

The original advisory conversation and Phase 1–10 decision chronology remain in the [AWS advisory session archive](archive/TRIPSYNC_AWS_ADVISORY_SESSION_HISTORY_2026-12-09.md). The [Route 53-oriented Phase 10 plan (archived)](archive/PHASE10_HTTPS_CUSTOM_DOMAIN_PLAN.md) was superseded by manual Aliyun DNS and ACM setup, which in turn was superseded by Caddy automatic HTTPS on EC2. The [archived demo purge runbook](archive/CLOUD_DEMO_PURGE_RUNBOOK.md) and [retired workflows](archive/workflows/README.md) are historical material, not active procedures. Do not reactivate archived CD-01/CD-03 or Pydantic release workflows. CD-03 did not itself execute real Pydantic provider acceptance.

## Maintenance Boundary

AWS owns infrastructure and operational records; application contracts belong in [application_docs](../application_docs/README.md), AI implementation and evaluation in [AI_enhanced](../AI_enhanced/README.md), and local verification in [harness](../harness/README.md). Follow [repository working rules](../AGENTS.md) and preserve dated evidence in place. When the release or operational state changes, add a new dated record and update the current index rather than rewriting historical conclusions.

---

*Cadensy — One plan. Every voice.*
