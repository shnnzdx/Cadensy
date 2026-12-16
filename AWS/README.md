# Cloud Infrastructure & Delivery

*Lean infrastructure. Reproducible releases. Evidence before action.*

[Cadensy](../README.md) · [Application Documentation](../application_docs/README.md) · [AI Engineering](../AI_enhanced/README.md) · [Engineering Harness](../harness/README.md) · [Releases](https://github.com/shnnzdx/Cadensy/releases)

Cadensy runs on a compact AWS architecture designed for a small pre-launch product. Separate frontend and backend containers share a private PostgreSQL database through the backend, with controlled artifact publication, schema-aware releases and explicit operational authorization.

> **Recorded baseline · v0.4.1 · 2026-12-11.** This index summarizes repository and release evidence, not a fresh inspection of AWS. Verify actual infrastructure, permissions, costs and recovery state before an authorized operation. TripSync names are retained where they identify existing resources or historical records.

## Start here

| Goal | Entry point |
| --- | --- |
| Open the application | [app.cadensy.top](https://app.cadensy.top) · [API health](https://app.cadensy.top/api/health) |
| Locate AWS resources and consoles | [URL and resource index](TRIPSYNC_AWS_URLS.md) — includes historical references; verify against current release evidence |
| Understand the domain and routing | [Custom domain and HTTPS](CUSTOM_DOMAIN_HTTPS_RESULT.md) — original setup record; its database identifier predates the current RDS instance |
| Inspect release and CI contracts | [Active workflow inventory](../.github/workflows/README.md) |
| Apply public presentation or release-note conventions | [GitHub presentation and release standard](../application_docs/designs/github-presentation/README.md) |
| Review the current architecture and release decisions | [v0.4.0 architecture retrospective](../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) |
| Review recorded production state | [v0.4.0 release and incident evidence](../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md) · [v0.4.1 frontend delivery](../application_docs/tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) · [v0.4.1 release](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) |

## Cloud Architecture

The public application uses Aliyun-managed DNS and an ACM certificate on an Application Load Balancer. Path-based routing separates the public site and embedded trip workspace from the FastAPI API. The database is not exposed to the public internet.

```mermaid
flowchart TD
    U["Web browser"] --> DNS["Aliyun DNS<br/>app.cadensy.top"]
    DNS -.->|Resolves ALB hostname| L["Application Load Balancer<br/>HTTPS · ACM"]
    U -->|HTTPS| L
    subgraph VPC["AWS · us-east-1 · application network"]
        F["Frontend ECS Fargate<br/>Vinext + embedded React workspace"]
        B["Backend ECS Fargate<br/>FastAPI · PydanticAI"]
        D[("Private RDS<br/>PostgreSQL")]
        L -->|Public and workspace routes| F
        L -->|/api/*| B
        B -->|Authorized database access| D
    end
    E["Amazon ECR"] -.->|Image pull| F
    E -.->|Image pull| B
    S["SSM Parameter Store"] -.->|Runtime secret references| B
    F -.-> C["CloudWatch Logs"]
    B -.-> C
    B --> P["External providers<br/>DeepSeek · Geoapify · Unsplash"]
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef app fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    class L primary;
    class F,B,D app;
    class U,DNS,E,S,C,P neutral;
    style VPC fill:none,stroke:#8FAFB9,stroke-dasharray:4 4
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG AWS-01 — Logical cloud topology · Request routing, persistence and operational dependencies. Not a subnet or firewall configuration diagram.*

| Layer | Recorded architecture |
| --- | --- |
| Region | `us-east-1` |
| Entry | Aliyun DNS, ALB path routing, ACM HTTPS |
| Compute | ECS Fargate: frontend and backend services, one task each at the recorded baseline |
| Persistence | Private, single-AZ RDS PostgreSQL; seven-day automated backup retention and deletion protection recorded |
| Delivery | GitHub Actions, immutable ECR digests, ECS service promotion |
| Operations | SSM Parameter Store, CloudWatch, separate protected data operations |

The design deliberately avoids adding infrastructure without a demonstrated need. It is not a multi-region or high-availability claim. The cost audit recorded no NAT gateway or VPC endpoints; recheck actual network configuration before changing it.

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
| Release | [V040 release workflow](../.github/workflows/release-daily-v040.yml) |
| Fixed cloud accounts | [Runbook](CLOUD_FIXED_ACCOUNTS_RUNBOOK.md) · [protected upsert workflow](../.github/workflows/cloud-fixed-accounts-upsert.yml) |
| Obsolete demo data | [Protected demo purge workflow](../.github/workflows/cloud-demo-purge.yml) |
| Custom domain or HTTPS | [Aliyun / ACM setup record](CUSTOM_DOMAIN_HTTPS_RESULT.md) |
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
| Initial AWS access, provisioning and cost guardrails | [Master context — historical](TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md) |
| Initial infrastructure and HTTPS | [Completed phases](archive/completed-phases/) · [HTTPS setup](CUSTOM_DOMAIN_HTTPS_RESULT.md) |
| Runtime secrets and provider transition | [Phase 6 secrets plan](PHASE6_RUNTIME_SECRETS_PLAN.md) · [Ollama retirement plan](DEEPSEEK_ONLY_OLLAMA_RETIREMENT_PLAN.md) |
| Option C invite delivery | [Delivery evidence](../application_docs/tasks/option-c-invite/README.md) · [Migration runbook](runbooks/option-c-invite/CLEANUP-RUNBOOK.md) |
| v0.4.0 architecture, release incidents and FinOps | [Architecture decisions](../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) · [Production evidence](../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md) |
| v0.4.1 frontend-only promotion | [Delivery record](../application_docs/tasks/product-wide-visual-unification/archive/2026-12-11-frontend-experience-upgrade-release.md) · [Release notes](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) |

The original advisory conversation and Phase 1–10 decision chronology remain in the [AWS advisory session archive](archive/TRIPSYNC_AWS_ADVISORY_SESSION_HISTORY_2026-12-09.md). The [Route 53-oriented Phase 10 plan](PHASE10_HTTPS_CUSTOM_DOMAIN_PLAN.md) was superseded by manual Aliyun DNS and ACM setup. The [archived demo purge runbook](archive/CLOUD_DEMO_PURGE_RUNBOOK.md) and [retired workflows](archive/workflows/README.md) are historical material, not active procedures. Do not reactivate archived CD-01/CD-03 or Pydantic release workflows; the V040 workflow is the active release entry point. CD-03 did not itself execute real Pydantic provider acceptance.

## Maintenance Boundary

AWS owns infrastructure and operational records; application contracts belong in [application_docs](../application_docs/README.md), AI implementation and evaluation in [AI_enhanced](../AI_enhanced/README.md), and local verification in [harness](../harness/README.md). Follow [repository working rules](../AGENTS.md) and preserve dated evidence in place. When the release or operational state changes, add a new dated record and update the current index rather than rewriting historical conclusions.

---

*Cadensy — One plan. Every voice.*
