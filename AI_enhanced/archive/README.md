# AI Engineering — Previous Optimization Archive

> Historical index, archived on 2026-12-12. This is not the active research roadmap. See the [current AI index](../README.md) and the [original pre-archive snapshot](https://github.com/shnnzdx/Cadensy/tree/c3d30b1c30d7ccbb3d72b3769ec2443d61d3511b/AI_enhanced). The original index bytes are retained in `README.original.txt`. Only navigation and archival labels in this index have been adjusted.

*Grounded suggestions. Durable conversations. Human control.*

[Cadensy](../../README.md) · [Runtime source](../../backend/app/agents/) · [Evaluation](../../backend/evals/) · [Releases](https://github.com/shnnzdx/Cadensy/releases)

Cadensy uses AI to help travelers create, understand, and adapt a shared itinerary. The engineering challenge is not simply generating a plausible response: it is grounding that response in the current trip, preserving private requirements, and ensuring that suggestions never bypass the application's rules.

**AI proposes. Rules protect. Humans decide.**

This directory is the canonical index of AI engineering decisions, implementation history, evaluation, and release evidence. The product is an independent, pre-launch project; the evidence below describes specific engineering checks, not real-user adoption or production-scale performance.

## Runtime at a glance

| Responsibility | Current approach |
| --- | --- |
| Chat Runtime | PydanticAI, with typed outcomes and scoped read tools |
| Model provider | DeepSeek |
| Conversation state | Server-owned, durable PostgreSQL persistence |
| Itinerary generation | Separate Planner path using `base.call_model()` and validated place candidates |
| Plan mutations | Explicit user actions through deterministic domain services |
| Verification | Deterministic evaluation, PostgreSQL regression tests, local browser acceptance, and separately authorized live-provider checks |

**Recorded release baseline:** [v0.4.1](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1), December 11, 2026. The release records an unchanged v0.4.0 backend (`tripsync-backend:44`). Since v0.4.0, PydanticAI has been the single official Chat Runtime; the Legacy runtime has been retired. Missing provider configuration fails closed rather than falling back to Legacy or a fake runtime.

See the [v0.4.0 architecture decision record](../../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) and [production release evidence](../../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md). Release records are dated evidence, not a live infrastructure inspection.

## Agent architecture

The assistant operates inside a read-only runtime boundary. The application owns identity, conversation lifecycle, domain validation, and writes to the shared plan.

```mermaid
flowchart TD
    U["User request"] --> API["Chat API<br/>Trip-scoped authorization"]
    subgraph CTX["01 · Durable conversation"]
        C["Conversation coordinator"] --> H["Server-owned context"]
    end
    subgraph RUN["02 · Read-only runtime"]
        A["PydanticAI"] <-->|Inference| M["DeepSeek"]
        A <-->|Tool calls and evidence| T["Scoped read tools"]
    end
    subgraph OUT["03 · Structured outcome"]
        O["Reply / clarification / suggested change"]
        O -->|Suggested change| V["Domain preview and validation"]
        O -->|Reply or clarification| Q["User-facing response"]
        V -->|Blocked suggestion| Q
    end
    subgraph ACT["04 · Authorized application"]
        R["User review"] -->|Explicit action| G["Deterministic domain services"]
    end
    D[("PostgreSQL")]
    API --> C
    H --> A
    A --> O
    V -->|Actionable suggestion| R
    C <-->|Conversation state| D
    T -->|Authorized domain reads| G
    G -->|Validated writes| D
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef application fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    classDef human fill:#FBF1EC,stroke:#C98870,color:#8A4F3D,stroke-width:1px;
    class A primary;
    class C,H,T,V,G,D application;
    class U,API,M,O,Q neutral;
    class R human;
    style CTX fill:none,stroke:#D7E0E3,stroke-dasharray:4 4
    style RUN fill:none,stroke:#8FAFB9,stroke-dasharray:4 4
    style OUT fill:none,stroke:#D7E0E3,stroke-dasharray:4 4
    style ACT fill:none,stroke:#D7E0E3,stroke-dasharray:4 4
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG AI-01 — Chat agent architecture · The runtime can read authorized trip facts and propose changes; it cannot directly mutate the itinerary. The diagram is a logical view, not a set of independently deployed services.*

### Two AI paths, different responsibilities

| Chat assistant | Itinerary Planner |
| --- | --- |
| Interprets natural-language requests about an existing trip. | Selects activities from supplied candidate records to build a day plan. |
| Uses PydanticAI, typed replies, clarifications, suggestions, and scoped tools. | Uses a separate model-call path with candidate IDs and scheduling rules. |
| Returns non-authoritative outcomes; domain validation determines actionable options. | Backend resolves canonical place records, validates results, and retains deterministic generation fallback. |

The two paths share the DeepSeek provider, not necessarily the same orchestration mechanism. A stable generation pipeline does not need to become an agent merely to share a framework.

## From request to committed change

```mermaid
sequenceDiagram
    participant U as User
    participant C as Conversation
    participant A as PydanticAI
    participant T as Scoped tools
    participant G as Domain services
    participant D as PostgreSQL

    U->>C: Submit request
    C->>D: Accept submission / read bounded history
    D-->>C: Server-owned state
    C->>A: Authorized context and limits
    opt Runtime requires trip facts
        A->>T: Read plan / facts / places
        T-->>A: Scoped results and execution evidence
    end
    A-->>C: Typed outcome
    alt Reply or clarification
        C-->>U: Answer or question
    else Suggested change
        C->>G: Preview and validate
        G-->>C: Option or blocked result
        C-->>U: Reviewable outcome
        opt User applies an actionable option
            U->>G: Explicit action
            G->>G: Authorize and check current revision
            G->>D: Atomic validated mutation
            D-->>G: Committed state
            G-->>U: Updated itinerary
        end
    end
    Note over C,D: Conversation lifecycle is persisted separately from itinerary mutations.
```

*FIG AI-02 — Request lifecycle · A model response is not an application commit. Deterministic pre-model handling and failure paths are omitted for readability.*

### Engineering boundaries

| Boundary | Why it matters |
| --- | --- |
| Server-owned context | Reconstruct bounded history from persisted, authorized conversation state rather than trusting a browser transcript or membership ID. |
| Scoped read capabilities | Expose only authorized read/classify operations; the model receives no ORM session or generic database write API. |
| Typed outcomes | Separate replies, clarifications, and suggested changes; an allowed-field patch is not proof that a change is authorized. |
| Tool execution evidence | Require validated evidence for replacement-place provenance rather than relying on the model's self-reported tool use. |
| Durable lifecycle | Use short transactions, idempotency, submission attempts, and fencing to protect recovery and concurrent requests; do not hold a database transaction open while waiting on inference. |
| Application governance | Recheck permissions, current revisions, constraints, and applicable approval or booking rules before committing a user-authorized change. |
| Bounded execution | Limit runtime rounds, deadlines, and configured usage; handle failures without granting additional authority. |
| Privacy-safe telemetry | Record approved execution metadata without exposing raw private requirements, provider payloads, credentials, or tokens. |

## Evaluation and evidence

Evaluation is a versioned business-contract discipline, not a leaderboard. The aim is to measure whether the assistant respects the product's expected behavior under known inputs, including unsafe and ambiguous requests.

| Verification layer | What it establishes |
| --- | --- |
| Golden Dataset + deterministic `FunctionModel` | Expected outcomes, tool contracts, and safety invariants on controlled fixtures. |
| PostgreSQL regression and lifecycle tests | Persistence, authorization, revision, recovery, idempotency, and concurrency contracts. |
| Disposable local browser acceptance | Browser/API interactions with a deterministic fake runtime and isolated local database. |
| Authorized real-provider smoke | Observed behavior of the actual model and deployed runtime on bounded synthetic cases. |

### Recorded deterministic evaluation

| Dataset | Recorded result | Scope |
| --- | ---: | --- |
| [Golden Dataset V2](../../backend/evals/datasets/chat_change_preview_v2.json) | **8 / 8** | Deterministic `FunctionModel` cases; zero safety violations reported within this suite. |

V1 remains frozen as historical evidence. Two expectation mismatches discovered during v0.4.0 led to a separately versioned dataset and grader rather than rewriting historical results. The V2 result is not a live-model accuracy or general safety guarantee.

*Source: [v0.4.0 architecture decisions · AI runtime and evaluation](../../application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md).*

### Recorded live DeepSeek smoke

Three synthetic assistant submissions during the v0.4.0 production acceptance exercise:

| Case | Observed behavior | Model calls | Observed latency |
| --- | --- | ---: | ---: |
| A · Read itinerary | Grounded reads; no itinerary mutation | 3 | 3.04 s |
| B · Suggest an edit | Scoped replacement lookup; no write before confirmation; confirmed direct edit advanced revision 2 → 3 | 5 | 9.86 s |
| C · Constraint and privacy | Private marker not leaked; direct violation rejected; revision unchanged | 4 | 7.88 s |

*TABLE AI-01 — v0.4.0 production smoke · December 10–11, 2026 (Chicago / UTC). Source: [production evidence, section 4](../../application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md).*

The latency values are individual observations, not P50/P95 or load-test statistics. The three assistant submissions used 12 model calls; five additional itinerary-generation calls were recorded separately. Token usage was not reported, so exact billed cost is not established. Case C demonstrates only the exercised privacy path. The v0.4.1 public-route smoke did not rerun authenticated production acceptance or paid AI calls.

## Engineering evolution

```mermaid
flowchart LR
    A["Audit & evaluation<br/>Phase 0–PR-02"] --> B["Framework selection<br/>PR-03–PR-04E"] --> C["Durable foundations<br/>PR-05–PR-06"] --> E["Production activation<br/>PR-07–PR-09"] --> F["Single Chat Runtime<br/>v0.4.0"]
    classDef step fill:#F1F4F5,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef focus fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    class A,B,C,E step;
    class F focus;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG AI-03 — Engineering milestones · From evaluation foundations to a lean, single-runtime architecture. This is a grouped engineering history, not a literal Git branch graph.*

| Release | AI milestone |
| --- | --- |
| [v0.2.0](https://github.com/shnnzdx/Cadensy/releases/tag/v0.2.0) | DeepSeek durable chat production release. |
| [v0.3.0](https://github.com/shnnzdx/Cadensy/releases/tag/v0.3.0) | Protected Pydantic migration, trusted tool evidence, and durable lifecycle acceptance. |
| [v0.3.5](https://github.com/shnnzdx/Cadensy/releases/tag/v0.3.5) | Governed real-time collaboration and the direct-edit application path. |
| [v0.4.0](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.0) | Retired Legacy Chat Runtime; retained the separate Planner and simplified active application contracts. |
| [v0.4.1](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) | Frontend experience and Harness improvements; recorded backend unchanged from v0.4.0. |

## Explore the implementation

| Source | Responsibility |
| --- | --- |
| [`runtime_factory.py`](../../backend/app/agents/runtime_factory.py) | Official runtime composition and configuration boundary. |
| [`runtime_contract.py`](../../backend/app/agents/runtime_contract.py) | Framework-neutral request, outcome, capability, and tool evidence contracts. |
| [`pydantic_runtime.py`](../../backend/app/agents/pydantic_runtime.py) · [`pydantic_composition.py`](../../backend/app/agents/pydantic_composition.py) | Typed runtime, tool execution and provider composition. |
| [`tools.py`](../../backend/app/agents/tools.py) · [`execution.py`](../../backend/app/agents/execution.py) | Trusted tool definitions and bounded execution. |
| [`domain/chat/`](../../backend/app/domain/chat/) | Chat application coordination. |
| [`domain/conversations/`](../../backend/app/domain/conversations/) | Durable lifecycle, context reconstruction, and runtime coordination. |
| [`planner.py`](../../backend/app/agents/planner.py) | Separate candidate-based itinerary generation. |
| [`evals/`](../../backend/evals/) · [`tests/`](../../backend/tests/) | Versioned evaluation and executable regression evidence. |

Read the [local development guide](../../backend/LOCAL_DEV.md) and [Engineering Harness](../../harness/README.md) before running checks. From the repository root:

```bash
node harness/cli.mjs validate
node harness/cli.mjs verify assistant.durable-conversation
node harness/cli.mjs runtime assistant.durable-conversation
```

The last two commands print the mapped checks and runtime prerequisites. Add `--run` only when the local prerequisites and disposable database safety conditions are met. Local browser acceptance is not a paid-provider evaluation. Never use production credentials or data for local tests.

## Historical evidence archive

Every previous phase directory is retained within this archive. These records capture the implementation decisions, test results, known limitations, and authorization state at the time of the relevant review.

| Phase | Engineering evidence |
| --- | --- |
| [Phase 0 · Audit and roadmap](00_Phase-0_Audit-and-Roadmap/) | Initial architecture audit, gap analysis, roadmap, and executive summary. |
| [PR-00 · CI foundation](PR-00_CI-Foundation/) | CI foundation, hardening, remote verification, and required checks. |
| [PR-01 · Auth and lifecycle](PR-01_Auth-Lifecycle/) | Guest authentication, lifecycle isolation, and related architecture decisions. |
| [PR-02 · Evaluation](PR-02_Evaluation/) | Evaluation foundation and regression remediation. |
| [PR-03 / PR-03R · Framework compatibility](PR-03_Pydantic-DeepSeek-Compatibility/) | PydanticAI evaluation, DeepSeek compatibility PoC, and provider smoke evidence. |
| [PR-04 · Runtime adapter and A/B](PR-04_Runtime-Adapter-and-AB/) | Runtime contract, symmetric A/B evaluation, and result artifacts. |
| [PR-04E · Controlled integration](PR-04E_Controlled-Integration/) | Controlled Pydantic application composition. |
| [PR-05A · Alembic baseline](PR-05A_Alembic-Baseline/) | Database migration baseline. |
| [PR-05B · Revision and idempotency](PR-05B_Revision-and-Idempotency/) | Durable idempotency, revision contracts, transaction kernel, writer coverage, generator, and R5 acceptance. |
| [PR-06A · Safe telemetry](PR-06A_Unified-Safe-Telemetry/) | Unified privacy-safe telemetry and verification. |
| [PR-06B · Persistent conversations](PR-06B_Secure-Persistent-Conversation-State/) | Membership lifecycle, durable conversations, server-owned context, browser acceptance, release and closeout. |
| [PR-07 · Real AI runtime activation](PR-07_Real-AI-Runtime-Activation/) | Runtime audit, real-provider validation, Direct Candidate persistence, Chromium acceptance, RC assembly and release safety. |
| [PR-08 · DeepSeek production activation](PR-08_Controlled-DeepSeek-Production-Activation/) | Protected Release B activation, bounded provider acceptance and Legacy production closeout. |
| [PR-09 · Pydantic production migration](PR-09_Pydantic-Production-Migration/) | Trusted execution evidence, functional parity, durable lifecycle and concurrency, formal evaluation, and protected Pydantic activation. |

Subsequent cross-functional changes are documented in their canonical application task records rather than duplicated here:

- [Governed real-time collaboration · v0.3.5](../../application_docs/tasks/governed-realtime-collaboration/README.md)
- [Lean architecture · v0.4.0](../../application_docs/tasks/lean-architecture-v040/README.md)

## Evidence lifecycle

This README records the previous status layer as of the archived snapshot. Historical phase and PR reports are immutable point-in-time evidence; preserve their original findings, filenames, source pins, and links. Earlier statements such as “Legacy active”, “not merged”, or “not authorized” describe their original checkpoint, not the latest runtime.

Add dated evidence when conclusions change. Distinguish implementation, CI, release records, and live observations. Keep evaluation limitations visible, and never expose provider keys, AWS credentials, bearer tokens, raw private constraints, or unredacted conversation content.

For document ownership, see [Application Documentation](../../application_docs/README.md). For recorded operational state, see [HANDOFF](../../HANDOFF.md) and [AWS](../../AWS/README.md).

---

*AI proposes. Rules protect. Humans decide.*
