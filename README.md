# Cadensy

![Cadensy — One plan. Every voice. AI-powered group travel coordination.](application_docs/assets/github/brand/hero.webp)

<p align="center">
  <a href="https://app.cadensy.top">Live application</a> ·
  <a href="application_docs/README.md">Documentation</a> ·
  <a href="https://github.com/shnnzdx/Cadensy/releases">Releases</a>
</p>

## Travel together. Plan together.

Cadensy is an AI-powered group travel coordination system that brings individual preferences, shared itineraries, and collaborative decisions into one workspace.

Unlike a conventional itinerary generator, Cadensy helps travelers maintain a living plan together — from the first invitation to the next change of plans. AI helps explore options; travelers remain in control of what changes.

Cadensy began as a graduate capstone project and continues as an independent, pre-launch development project.

## Why Cadensy

| Group travel challenge | Cadensy's approach |
| --- | --- |
| Preferences disappear into group chats. | Keep budgets, interests, and planning constraints connected to the shared itinerary. |
| Plans change as the trip evolves. | Edit together in one workspace, with real-time updates and protection for approved activities. |
| An AI-generated plan is not a group decision. | Ground suggestions in trip context, validate changes through application rules, and keep travelers in control. |

## Capabilities

| Shared planning | AI-assisted adaptation |
| --- | --- |
| Map and daily itinerary in one workspace. Edit activities together and receive real-time updates. | Ask about the current trip, explore grounded alternatives, and review proposed changes before applying them. |
| **Group decisions** | **Personal preferences** |
| Member approvals can protect activities, with explicit rules for protected edits. | Gather budgets, interests, pace, and constraints while respecting private requirements. |

## How It Works

```mermaid
flowchart LR
    A["01 · Create"] --> B["02 · Invite"] --> C["03 · Preferences"] --> D["04 · Plan"] --> E["05 · Collaborate"]
    E -.->|Adapt| D
    classDef step fill:#F1F4F5,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef focus fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    class A,B,C,D step;
    class E focus;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG 01 — Product journey · From trip creation to continuous collaboration.*

Create a trip, invite members or guests, gather preferences, build an itinerary, and adapt it together. Ordinary edits stay lightweight; approved activities receive additional protection through server-owned rules.

## Design Principles

### AI proposes.

AI understands natural-language requests, reads authorized trip context, and returns structured suggestions or clarifications.

### Rules protect.

Deterministic application rules enforce membership, permissions, constraints, booking and approval semantics, and safe state transitions.

### Humans decide.

The assistant does not directly mutate the itinerary. Travelers choose whether to act on suggestions, and the application validates the resulting changes.

## Technical Overview

Cadensy combines a React-based product shell and trip workspace, a FastAPI backend, PostgreSQL persistence, and a PydanticAI chat runtime backed by DeepSeek.

### Platform architecture

```mermaid
flowchart TD
    U["Travelers · Organizers · Guests"]
    L["HTTPS Application Load Balancer"]
    subgraph AWS["AWS · Application Infrastructure"]
        F["React Workspace<br/>ECS Fargate"]
        B["FastAPI Backend<br/>ECS Fargate"]
        G["Domain Services<br/>Planning · Governance · Preferences"]
        A["PydanticAI Chat Runtime"]
        J["Itinerary Planner"]
        D[("Private RDS<br/>PostgreSQL")]
        B --> G
        B --> A
        G --> J
        A -->|Scoped read tools| G
        G --> D
        B -->|Conversation state| D
        D -.->|LISTEN / NOTIFY| B
    end
    M["DeepSeek"]
    P["Geoapify"]
    I["Unsplash"]
    U --> L
    L -->|Web routes| F
    L <-->|API / SSE| B
    A <--> M
    J <--> M
    G --> P
    B --> I
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef application fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    class B primary;
    class F,G,A,J,D application;
    class U,L,M,P,I neutral;
    style AWS fill:none,stroke:#8FAFB9,stroke-width:1px,stroke-dasharray:4 4
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG 02 — Platform architecture · Logical application and deployment boundaries. The browser receives the frontend bundle and accesses the API and SSE through the ALB; the arrows summarize these paths.*

The backend owns authorization and shared state. PostgreSQL `LISTEN/NOTIFY` supports post-commit event delivery through SSE. The application runs on AWS ECS Fargate, with private RDS PostgreSQL and immutable container artifacts in ECR.

### AI agent architecture

```mermaid
flowchart TD
    U["User request"] --> API["Chat API<br/>Trip-scoped authorization"]
    subgraph CTX["01 · Conversation"]
        C["Durable conversation coordinator"] --> H["Server-owned context"]
    end
    subgraph RUN["02 · Agent runtime"]
        A["PydanticAI"] <-->|Inference| M["DeepSeek"]
        A <-->|Tool calls| T["Scoped read tools"]
    end
    subgraph OUT["03 · Structured outcome"]
        O["Reply / clarification / suggested change"]
        O -->|Reply or clarification| Q["User-facing response"]
        O -->|Suggested change| V["Domain preview and validation"]
        V -->|Blocked suggestion| Q
    end
    subgraph ACT["04 · Application"]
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

*FIG 03 — Chat agent architecture · Grounded context, structured outcomes and explicit user action. Clarifications and read-only answers do not require an itinerary write.*

PydanticAI is the single official Chat Runtime. The planner retains its separate generation path. The agent uses server-owned conversation state, scoped read capabilities, typed outcomes and tool-execution evidence. Explicit user actions enter the existing application mutation path rather than granting the model direct write access.

For the current architecture and technical decisions, see the [v0.4.0 architecture retrospective](application_docs/tasks/lean-architecture-v040/01-architecture-decisions.md) and [AI engineering evidence](AI_enhanced/README.md).

### Engineering and evaluation

| Area | Approach |
| --- | --- |
| Collaboration | Revision checks, idempotency, approval protection, and SSE invalidation. |
| Agent reliability | Structured outcomes, scoped tools, privacy-safe telemetry, durable conversation state, and targeted regression evaluation. |
| Engineering Harness | Repository-owned feature discovery, targeted checks, and disposable local browser acceptance. |
| Cloud delivery | CI verification, digest-pinned artifacts, and separately authorized AWS release operations. |

See the [Engineering Harness](harness/README.md) and [production delivery retrospective](application_docs/tasks/lean-architecture-v040/03-production-incident-and-cost.md) for evidence and limitations. Local browser acceptance is distinct from real-provider acceptance and production verification.

## Quick Start

### Try Cadensy

[Open the deployed application](https://app.cadensy.top).

### Develop locally

Requirements: Node.js 22.13+, npm, Python 3.13, and PostgreSQL.

```bash
git clone https://github.com/shnnzdx/Cadensy.git
cd Cadensy
```

Follow the [backend local development guide](backend/LOCAL_DEV.md) to create a virtual environment, install dependencies, configure local runtime and separate disposable test databases, and start FastAPI. Never use production data for local seeding or tests.

Install both frontend applications and build the embedded workspace:

```bash
cd trip
npm install
cd ../frontend
npm install
npm run build:trip-preview
npm run dev
```

With the backend running, open `http://localhost:3000`. The standalone Trip workspace can also be run from `trip/` using `npm run dev`. See the [frontend module guide](frontend/README.md) and [Trip workspace guide](trip/README.md).

From the repository root, discover and validate the Harness map:

```bash
node harness/cli.mjs validate
node harness/cli.mjs list
```

Read [AGENTS.md](AGENTS.md) before changing application boundaries or behavior.

## Explore the Project

| Area | Contents |
| --- | --- |
| [Application documentation](application_docs/README.md) | Product, architecture, delivery records and task history. |
| [AI engineering](AI_enhanced/README.md) | Agent development, evaluation and historical engineering evidence. |
| [AWS](AWS/README.md) | Cloud infrastructure, release operations and deployment history. |
| [Engineering Harness](harness/README.md) | Feature discovery and targeted verification. |
| [Operational handoff](HANDOFF.md) | Recorded development and operational context. |
| [Original capstone documentation](https://github.com/shnnzdx/cap_stone/blob/docs/docs/Cadensy_Full_Stack_System_Documentation.md) | Historical full-stack project submission. |

## Releases

| Version | Milestone |
| --- | --- |
| [v0.4.1](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.1) | Workspace experience, unified product design, and local Harness portability. |
| [v0.4.0](https://github.com/shnnzdx/Cadensy/releases/tag/v0.4.0) | Lean architecture, one official Chat Runtime, and simpler cloud delivery. |
| [v0.3.5](https://github.com/shnnzdx/Cadensy/releases/tag/v0.3.5) | Governed real-time collaboration and direct editing. |
| [v0.3.0](https://github.com/shnnzdx/Cadensy/releases/tag/v0.3.0) | PydanticAI runtime and durable conversations. |

See [all releases](https://github.com/shnnzdx/Cadensy/releases) for exact source, verification and deployment provenance. Repository tags and deployed artifacts may differ.

---

*One plan. Every voice.*
