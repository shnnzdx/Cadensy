# Cadensy Backend Architecture

Status: current repository architecture map  
Source baseline: `ed2fbd282b5b1d6c3a24e2e443a0fd96f4d4fca5` (Option C merged via PR #66)  
Last reviewed: 2026-12-08

Python/FastAPI serves HTTP APIs, SQLAlchemy handles persistence and PostgreSQL is the authoritative data store. Repository state is not a claim about the live database or ECS deployment.

## 1. Main layers

| Source | Responsibility |
| --- | --- |
| [api/main.py](../../backend/app/api/main.py) | HTTP parsing, identity dependencies and response/error translation. |
| [domain/](../../backend/app/domain/) | Trips, membership, preferences, constraints, planning, decisions, chat, places and analytics. |
| [db/](../../backend/app/db/) | SQLAlchemy models, sessions, schema and seed helpers. |
| [alembic/](../../backend/alembic/) | Versioned migrations; existing databases use approved Alembic upgrades. |
| [jobs/](../../backend/app/jobs/) | Scheduler and scheduled application tasks. |
| [agents/](../../backend/app/agents/) | AI runtime boundary. |
| [tests/](../../backend/tests/) | Unit, integration, authorization and PostgreSQL regression tests. |

Dependency direction is API to domain to persistence. Keep business policy out of arbitrary HTTP/UI handlers.

## 2. Product rules and integrity

Collaborative Workspace V2's live contract and slice evidence are in the [single CW task home](../tasks/collaborative-workspace-v2/README.md); the earlier [governed collaboration record](../tasks/governed-realtime-collaboration/README.md) remains milestone history. CW-01 provides independent TimeCard/ActivityCard storage and projection. CW-02 adds the authenticated workspace snapshot and semantic card-operation runtime, card-level optimistic concurrency, server ordering, projection-based protection checks and advisory schedule conflicts. The existing Direct Edit API and Current Plan/Chat reads remain compatibility surfaces over the same card rows. CW-03 still owns the frontend state/API cutover; scoped invalidation, presence and final validation/export are later slices.

The [product contract](../product/PRODUCT.md) defines one living Current Plan. Deterministic classification and decision orchestration own Notice, Round, Reopened Round and Confirm. AI proposes and explains; validated changes go through authoritative decision paths.

PostgreSQL is the workspace business authority. Card commands lock Trip/Plan, recheck current membership and card versions, project before and after changes, and commit the batch atomically. `Plan.revision`, `PlanItem.card_version`, `PlanItem.content_version` and `Plan.itinerary_revision` retain separate responsibilities. Ordinary overlap is returned as a current-data warning; protected or booked projected schedule changes remain enforced. Legacy writers are compatibility paths and must preserve these same protection and projection rules. Keep private raw wording separate from decision-safe facts.

CW-06 extends PostgreSQL `LISTEN/NOTIFY` and authenticated SSE with the canonical invalidation scopes `workspace`, `members`, `approvals`, `comments`, `changes`, `change_requests`, `updates`, and `presence`; `trip` remains the safe broad fallback. Notifications carry only Trip ID and scope names. The per-process hub uses bounded subscriber queues and unions pending scopes per Trip; unknown scopes and listener reconnects recover broadly. Clients invalidate and then re-read authorized REST resources. A new versioned Alembic migration owns the scoped trigger function; historical migration DDL remains frozen for replay from an empty database.

`workspace_presence` stores advisory per-tab card activity with composite Trip/Membership/Plan foreign keys, server-owned 30-second expiry, and bounded opportunity cleanup. Authenticated APIs derive Membership from the current session and expose only active authorized members and live cards. Presence is not authorization, a lock, business state or a plan revision. Heartbeats use the separate `presence` scope and do not change card or plan versions. See the [CW task evidence](../tasks/collaborative-workspace-v2/README.md) for implementation and runtime verification; repository state does not imply production migration or deployment.

## 3. AI and durable state

The server-owned conversation lifecycle handles context, persistence, idempotency and recovery. Runtime selection is explicit; Pydantic and Legacy use the framework-neutral runtime boundary. A local default is not the production profile. See [AI implementation map](../../backend/app/agents/AI_AGENT_SUMMARY.md), [AI engineering index](../../AI_enhanced/README.md) and [HANDOFF](../../HANDOFF.md) for details and evidence.

## 4. Option C and analytics

The merged repository implements HMAC invite recovery, one unrevoked invite per trip, a fixed 180-day window anchored at first HMAC invite creation, explicit replacement, and approval against a dedicated itinerary revision. Early invite closure is terminal. See the [Option C design and addendum](../designs/option-c-invite/README.md).

Schema revisions c0a1e8d4b5f2 and c0b2f9e5a6d3 require an authorized maintenance window; repository head does not demonstrate a production migration. See [AWS cleanup runbook](../../AWS/runbooks/option-c-invite/CLEANUP-RUNBOOK.md). Never expose invite tokens in logs or analytics.

The [activation funnel](../analytics/activation-funnel.md) owns event definitions, deduplication and metric boundaries. Revocation does not delete historical activation rows.

## 5. Development and operations

- [Backend README](../../backend/README.md): module contracts and local commands.
- [Local development](../../backend/LOCAL_DEV.md): disposable PostgreSQL setup.
- [Trip backend contract](../../trip/BACKEND.md): decision and API details.
- [AWS operator index](../../AWS/README.md) and [workflow inventory](../../.github/workflows/README.md): CI, artifacts, migration and deployment gates.
- Tests use a disposable database distinct from runtime. Real PostgreSQL is required for lock/trigger/migration evidence.

[.github/scripts/cd01](../../.github/scripts/cd01/README.md) contains release tooling, not business code. Backend in-container migration scripts remain under backend/scripts/cd01. See [frontend architecture](frontend-architecture.md) for client ownership.
