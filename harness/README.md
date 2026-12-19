# Engineering Harness

*Discover the right source. Make the smallest change. Verify the behavior.*

[Cadensy](../README.md) · [Feature Map](feature-map.json) · [Agent Rules](../AGENTS.md) · [Engineering History](../application_docs/tasks/agent-native-engineering-harness/README.md)

The Engineering Harness is Cadensy's lightweight, repository-owned discovery and verification layer. It connects selected product features to their canonical implementation, targeted tests, invariants, and recovery guidance. It is intended to help both human developers and coding agents work with less guesswork and more executable evidence.

It is not an AI framework, the product's PydanticAI runtime, a replacement for CI, or an authorization mechanism for production operations.

## At a glance

| Feature slices | Local browser flows | Source of truth |
| :--- | :--- | :--- |
| 13 | 4 | [`feature-map.json`](feature-map.json) |

*Repository baseline reviewed December 18, 2026. Counts describe mapped capabilities, not test results.*

## How the Harness works

```mermaid
flowchart TD
    U["Developer / coding agent"] --> C["Harness CLI"]
    C --> V["Validate Feature Map"]
    V --> M["Select feature slice"]
    M --> S["Canonical source + tests"]
    M --> P["Declared checks + prerequisites"]
    S --> W["Smallest correct change"]
    W --> T["Targeted verification"]
    P --> T
    T --> R{"Browser evidence needed<br/>and mapped?"}
    R -->|Yes| B["Opt-in local browser runtime"]
    R -->|No| E["Report scoped evidence"]
    B --> E
    E -.->|Diagnose and repair failures| W

    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef app fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    class C,V primary;
    class M,S,P,W,T,B app;
    class U,R,E neutral;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG H-01 — Feature-level engineering loop. The CLI discovers and executes declared checks; the developer or coding agent owns implementation and repair.*

## Quick start

Run from the repository root:

```bash
node harness/cli.mjs validate
node harness/cli.mjs list
node harness/cli.mjs doctor
```

| Command | What it does |
| --- | --- |
| `validate` | Checks the map structure, required metadata (`owner`, `task_home`, `evidence_tier`), source/test anchors, declared command paths, and runtime safety metadata. |
| `list` | Lists feature IDs, owners, `task_home` links, `evidence_tier`, purposes, check IDs, and runtime availability as JSON. |
| `impact [path ...]` | Previews affected features (with `owner`, `task_home`, `evidence_tier`, and deduplicated `required_evidence` derived from the highest matched tier) and reports unmapped paths separately. Never runs checks. |
| `doctor` | Reports Node version and local dependency presence, including both Windows (`backend/.venv/Scripts/python.exe`) and POSIX (`backend/.venv/bin/python`) backend virtual environments. Never reads environment files or secrets, or establishes database, browser, or provider readiness. |
| `verify <feature-id>` | Prints ownership, proportionate `required_evidence`, declared targeted checks, and their prerequisites without executing anything. |
| `verify <feature-id> --run [--check <id>] [--fail-fast]` | Executes declared checks (or selected checks) and prints a dated JSON summary explicitly classifying every check as `PASSED`, `FAILED`, or `SKIPPED` with reasons. Exits non-zero if any check fails. |
| `runtime <feature-id>` | Prints the mapped local browser driver and safety prerequisites. |
| `runtime <feature-id> --run` | Executes the declared disposable browser runtime, where available. |

For example, inspect direct-editing checks before running them:

```bash
node harness/cli.mjs verify plan.direct-editing
node harness/cli.mjs verify plan.direct-editing --run
```

Review prerequisites before adding `--run`. The CLI does not install dependencies or establish their readiness. Python checks use the `python` executable on PATH; select the intended backend environment first. PostgreSQL-backed tests require a safe disposable `TEST_DATABASE_URL` as documented in the [local development guide](../backend/LOCAL_DEV.md).

### Find checks for a change

```bash
node harness/cli.mjs impact
node harness/cli.mjs impact trip/src/final/TripAppState.jsx
node harness/cli.mjs verify plan.direct-editing
```

Without paths, `impact` reads tracked changes against Git HEAD, including staged
and unstaged edits. Pass repository-relative paths explicitly for untracked
files or committed changes. Explicit paths replace Git discovery.

The JSON lists every matching feature (`id`, `owner`, `task_home`, `evidence_tier`, `matched`, `checks`, and `preview`), the `highest_evidence_tier`, and a deduplicated `required_evidence` checklist aligned with the four tiers in [Architecture North Star Section 4](../application_docs/tasks/architecture-north-star/README.md#4-engineering-workflow-and-harness). Review prerequisites with the preview command before choosing to run checks. Matching uses exact entrypoint and test paths only. Review `unmapped` paths and indirect dependencies separately. An empty result gives no assurance of coverage. This command never runs checks or starts a browser runtime.

## Feature Map

Every entry links a real implementation boundary to executable evidence.

| Feature ID | Targeted verification | Browser runtime |
| --- | --- | :---: |
| `delivery.v040-release-contract` | Schema decision and release contract | — |
| `plan.direct-editing` | Client operations and transactional API/domain behavior | — |
| `plan.finalization` | PostgreSQL version-bound approval, validation and export | — |
| `assistant.durable-conversation` | Local runtime safety guards | Available |
| `plan.canvas-browser-acceptance` | Canvas gesture contract | Available |
| `frontend.product-browser-acceptance` | Embedded workspace integration | Available |
| `planner.product-acceptance` | Next Planner product journey | Available |
| `planner.intelligence-integrity` | Bounded optimization, group privacy, validation and repair | — |
| `planner.publication-lifecycle` | Completion and export contracts, with PostgreSQL lifecycle test anchors | — |
| `planner.evaluation-integrity` | Scripted evaluation, checkpoints and independent grading | — |
| `planner.research-boundary` | Controlled provider contracts, entity resolution, routes and privacy | — |
| `privacy.inference-protection` | PE-10 category-only public conflicts, caller-scoped self-view, probing mitigation, P3 copy and P4 server isolation | — |
| `collaboration.group-activation` | North Star Section 1 weekly America/Chicago collaborative trip metric, activation privacy blacklist, and dual-session protection | — |

Every feature entry declares an explicit `owner`, existing `task_home` path, and `evidence_tier` (`copy_or_narrow_bug`, `feature_or_ownership`, `planner_behavior`, or `identity_privacy_or_schema`), validated by `node harness/cli.mjs validate` in both code (`frontend-regression`) and documentation (`documentation-ci`) CI gates.

The map additionally declares relevant source/test anchors, expected invariants and recovery guidance. A mapped test anchor is not necessarily a test invoked by `verify --run`; use the declared command list to determine execution scope. Direct editing has no dedicated runtime entry, although the separate Canvas browser flow exercises relevant direct-edit behavior.

### Planner verification

Use the intelligence slice for solver, evidence, privacy, deadline and repair changes. Use the publication slice for authorization and lifecycle changes, and the evaluation slice for checkpoint, measurement and grader changes.

```bash
node harness/cli.mjs verify planner.intelligence-integrity
node harness/cli.mjs verify planner.publication-lifecycle
node harness/cli.mjs verify planner.evaluation-integrity
node harness/cli.mjs verify planner.research-boundary
```

The publication checks run scripted completion and export tests and the client generation lifecycle tests. Its PostgreSQL test anchors require separate verification with a disposable local test database. Browser acceptance remains under `planner.product-acceptance`. Check the [Planner handoff](../AI_enhanced/next-generation-agent/HANDOFF.md) for current branch and evidence status. The map describes files on the checked-out revision, so open-PR evidence may not be present on Main.

Provider probes and paid evaluations require separate Owner authorization. The evaluation slice only runs local scripted tests. A successful probe does not establish full-trip success, and historical failures and unknown metrics remain preserved.

## Local browser acceptance

The browser runtime entries share the same [guarded PowerShell driver](../backend/scripts/run_pr06b4_local_e2e.ps1). They use the actual local frontend, backend, PostgreSQL and Chromium with synthetic fixtures and a deterministic fake assistant runtime.

```powershell
# Inspect requirements; no runtime execution.
node harness/cli.mjs runtime assistant.durable-conversation

# Run only the relevant browser flow after checking prerequisites.
node harness/cli.mjs runtime assistant.durable-conversation --run
node harness/cli.mjs runtime plan.canvas-browser-acceptance --run
node harness/cli.mjs runtime frontend.product-browser-acceptance --run
node harness/cli.mjs runtime planner.product-acceptance --run
```

```mermaid
flowchart TD
    A["Opt-in runtime command"] --> G{"Local host + safe database<br/>configuration?"}
    G -->|No| X["Reject unsafe setup"]
    G -->|Yes| D["Create unique disposable PostgreSQL DB"]
    D --> F["Seed synthetic fixtures"]
    F --> S["Start local frontend + backend"]
    S --> B["Playwright Chromium<br/>Deterministic assistant runtime"]
    B --> E["Scoped browser / API evidence"]
    E --> C["Cleanup owned resources"]
    S -.->|Failure| C
    B -.->|Failure| C

    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef app fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    classDef blocked fill:#FBF1EC,stroke:#C98870,color:#8A4F3D,stroke-width:1px;
    class G,B primary;
    class D,F,S,E,C app;
    class A neutral;
    class X blocked;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG H-02 — Disposable runtime lifecycle. Simplified normal execution and failure cleanup; inspect the result rather than assuming cleanup succeeded.*

### Prerequisites

- Windows PowerShell (the current driver uses Windows virtual-environment paths and process tooling).
- Local PostgreSQL, `backend/.venv`, installed `frontend/` and `trip/` dependencies, and preinstalled Playwright Chromium.
- An explicitly local database configuration. No production access or paid-provider invocation is needed.

### Database configuration

Configuration precedence, highest first:

| Priority | Configuration |
| --- | --- |
| 1 | Explicit script parameters: `-DatabaseHost`, `-DatabasePort`, `-DatabaseUser`, `-DatabasePassword` |
| 2 | Inherited `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` |
| 3 | Local defaults: `127.0.0.1`, `5432`, `postgres`, `postgres` |

Explicit script parameters apply when invoking the PowerShell driver directly. When using the Harness CLI, configure non-default PostgreSQL settings through the current shell. Keep passwords out of source, screenshots, and logs.

The driver builds `DATABASE_URL` using SQLAlchemy `URL.create(...)`, safely encoding special characters. It does not auto-read `backend/.env`. Non-loopback `PGHOSTADDR` values are rejected; non-empty `PGSERVICE` and `PGSERVICEFILE` are rejected to prevent bypassing local-only validation.

### Safety boundaries

| Boundary | Enforced behavior |
| --- | --- |
| Database host | Only `localhost`, `127.0.0.1`, or `::1` |
| Database identity | Unique `cadensy_pr06b4_e2e_*_test` database by default; refuses an existing database |
| Provider | `APP_ENV=test`, `MOCK_AI=1`, `CADENSY_E2E_FAKE_RUNTIME=1` |
| Cleanup | Own database and child processes only; temporary run directory removed and managed environment restored in `finally` |
| Evidence | Browser interactions, API responses and assertions for the exercised flow only |

The driver delivers database setup/cleanup Python programs via standard input to avoid embedded-SQL PowerShell quoting problems. Check its final output for failures and cleanup status.

## Evidence, not assumptions

| Evidence layer | Establishes | Does not establish |
| --- | --- | --- |
| Map validation | Declared paths, anchors and metadata are valid | Product correctness |
| Targeted tests | Exercised client, API, or domain contracts | Full regression coverage |
| Local browser acceptance | Exercised browser and API behavior with controlled fixtures | Real AI quality or live production behavior |
| Repository CI | Checks required by the workflow for its source and change scope | Deployment or production health |

Live-provider evaluation belongs to [AI Engineering](../AI_enhanced/README.md). Release controls and production observations belong to [Cloud Infrastructure](../AWS/README.md). The Harness never grants permission to deploy, spend money, access production data, or perform destructive operations.

## Extend deliberately

Add a feature only when a recurring engineering task benefits from a canonical discovery and verification path. An entry should contain a stable ID, purpose, real source and test anchors, targeted executable commands, prerequisites, invariants and recovery guidance. Declare a runtime only when it is owned, disposable, local-only and carries explicit safety metadata.

After changing the map or validator, run:

```bash
node harness/cli.mjs validate
node --test harness/harness-lib.test.mjs
```

The [validator](harness-lib.mjs) checks anchors, duplicate IDs, declared commands and runtime safety metadata. Its [negative tests](harness-lib.test.mjs) exercise missing anchors, duplicate IDs and unsafe runtime declarations. Existing [CI](../.github/workflows/README.md) integrates these checks with the existing workflow; no parallel CI system is required.

## Context audit

[`context-audit.mjs`](context-audit.mjs) inventories tracked agent-facing and review-candidate text and supports a controlled A/B/C evaluation of instruction sets.

```bash
node harness/context-audit.mjs inventory .
node harness/context-audit.mjs self-test
```

The inventory measures bytes and hashes, not token savings or agent quality. The historical instruction-ablation experiment was prepared but not run; no quality or cost improvement is claimed. The scorer can identify a candidate condition for human review, never automatically delete instructions. See the [V1 historical record](../application_docs/tasks/agent-native-engineering-harness/README.md) for its protocol and limitations.

## Source & history

| Source | Responsibility |
| --- | --- |
| [`feature-map.json`](feature-map.json) | Feature definitions and executable evidence routing |
| [`cli.mjs`](cli.mjs) | Discovery, preview and execution interface |
| [`harness-lib.mjs`](harness-lib.mjs) | Map loading and validation |
| [`harness-lib.test.mjs`](harness-lib.test.mjs) | Map validator tests |
| [`context-audit.mjs`](context-audit.mjs) | Context inventory and evaluation controls |
| [Local browser driver](../backend/scripts/run_pr06b4_local_e2e.ps1) | Guarded disposable runtime |
| [V1 construction record](../application_docs/tasks/agent-native-engineering-harness/README.md) | Original decisions and point-in-time evidence |

The current Harness is intentionally small. Preserve existing source ownership, keep checks tied to actual behavior, and report what was verified, reported, not run, or unknown.

---

*Cadensy — One plan. Every voice.*

The Planner acceptance driver uses a separate guarded Next composition with scripted model and frozen providers. Its redacted results and actual evidence levels are recorded in the [PA-04D phase record](../AI_enhanced/next-generation-agent/phases/PA-04D_PRODUCT_ACCEPTANCE.md).
