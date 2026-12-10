# Cadensy v0.3.5 — Backend & Overall Coordination Retrospective

**Version:** v0.3.5 — Governed Real-Time Collaboration  
**Closeout:** 2026-12-10 (America/Chicago)  
**Released application source:** [`be94988705327bffd0ccfe18302bd447700e5b0e`](https://github.com/shnnzdx/Cadensy/commit/be94988705327bffd0ccfe18302bd447700e5b0e)  
**Status:** A0–C completed; Owner declares product task complete; production migration and both deployments independently verified in GitHub Actions. Detailed post-release browser/provider/activation-persistence results were not supplied to the archival reviewer. Git tag creation is separate from this documentation.

本文是面向未来面试、简历证据提取和技术复盘的历史记录，不是新的需求、开发 Gate 或生产操作授权。原始 [November decision history](DECISION-HISTORY-2026-11-23.md)、[Frontend design record](FRONTEND-DESIGN-RECORD.md) 和 [delivery README at release source](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/application_docs/tasks/governed-realtime-collaboration/README.md) 保留原始上下文与细节。面试素材见 [INTERVIEW-EVIDENCE-v0.3.5.md](INTERVIEW-EVIDENCE-v0.3.5.md)。

## 1. 项目背景、目标与角色

Cadensy 是面向团体旅行的 AI-assisted decision workspace。早期架构使用 Notice / Round / Reopened Round / Confirm 处理变更，能够保护复杂约束，但把普通的时间调整、移动活动等低风险操作也置于过重的协商流程中。多人使用时，基于轮询的状态刷新、多个写入入口和隐含的决策状态使体验及一致性都难以保证。项目当时是小型预上线团队，没有真实用户，不能假设真实转化、留存、吞吐量或生产负载。

产品方向：**Edit freely. Approve easily. Sync instantly. Protect consensus. AI proposes, rules protect, humans decide.** 一份权威 Current Plan，普通成员直接编辑；严格多数认可后保护该项；Organizer 可在规则约束内调整，通知成员；预订真实性独立；AI 生成/建议，服务端决定写入是否合法；SSE 及时告知已提交变化。

职责（如实归因）：Human Owner 决定产品规则、工程取舍、费用、合并与生产操作；ChatGPT 作为 Backend Engineering Lead / 总协调人，制定任务、选择架构、拆解 API、审查源码/CI、发现和关闭问题、协调前端及验收发布；Codex 负责本地实现、测试、PR、获授权的 AWS 操作；Frontend Section 负责交互设计、客户端实现与浏览器验收；PM 提供业务反馈。早期 Grok DD 协调角色在 12-09 已被 Owner 取消，不能将早期 DD 流程说成最终执行方式。面试时可说明 AI-assisted development，不能声称亲手编写所有代码或亲自执行未做的云操作。

## 2. 从重流程到小团队交付

11-23 的初始决策日志比较过轮询、SSE、WebSocket、托管实时服务、跨实例消息分发、并发控制；那时属于设计而非上线。12-09 Owner 明确要求避免过度工程化：无真实用户，不需要每一阶段单独部署、独立 QA、重复 A0、长期向后兼容、规模化压测或新付费服务。保留权限、Trip 隔离、约束隐私、事务、版本冲突、幂等、真实数据恢复这些基本正确性。

调整后用一份 living README，A0 bounded assessment → A1 direct editing → A2 approval/protection → B real-time → C integrated release。每阶段先一个实际 vertical slice，再扩展必要范围；前端可在 API 合同稳定后并行，不等待完整后端重构。采用 stacked PR 保持前后端边界，确认后端 SHA 后在同一前端 PR 同步，避免新建无意义分支；联合验收通过后 Owner 合并。开发期仅 CI，不发布 A1/A2/B 中间镜像，最终统一部署。G0 read / G1 local / G2 PR / G3 merge / G4 artifact / G5 production 区分授权范围，不将绿 CI 等同生产发布。

| 阶段 | 主要交付 | 证据 |
| --- | --- | --- |
| A0/PM | 实际写入链路、状态与业务风险评估，精简任务 | [#73](https://github.com/shnnzdx/Cadensy/pull/73), [#74](https://github.com/shnnzdx/Cadensy/pull/74), [#75](https://github.com/shnnzdx/Cadensy/pull/75) |
| A1 | typed direct edits、revision/idempotency、canvas、空 Day、恢复 | [#76](https://github.com/shnnzdx/Cadensy/pull/76), [#77](https://github.com/shnnzdx/Cadensy/pull/77), main [f559e95](https://github.com/shnnzdx/Cadensy/commit/f559e95cc05f9741bd1ed1782d8ed22be65075b9) |
| A2 | versioned item approvals、durable consensus、requests、offline seen、AI Apply | [#79](https://github.com/shnnzdx/Cadensy/pull/79), [#80](https://github.com/shnnzdx/Cadensy/pull/80), main [9d4017b](https://github.com/shnnzdx/Cadensy/commit/9d4017b88bfbf83c96c86c21cc0e0dda568676d2) |
| B | PostgreSQL LISTEN/NOTIFY + SSE + REST refresh | [#82](https://github.com/shnnzdx/Cadensy/pull/82), [#83](https://github.com/shnnzdx/Cadensy/pull/83), main [aa816ed](https://github.com/shnnzdx/Cadensy/commit/aa816ed95aa46952c344536cbbbfb7690624c81a) |
| C | migration tooling、P0-V、统一生产发布 | [#84](https://github.com/shnnzdx/Cadensy/pull/84), release source above |

## 3. 系统设计：把四类问题分开

```mermaid
flowchart TD
    U[Organizer / Participant / Guest] --> F[Vinext + React Trip workspace]
    F -->|typed REST writes + identity + revision + idempotency| A[FastAPI]
    AI[PydanticAI / DeepSeek suggestion] -->|human reviewed Apply| F
    A --> P[Authorization / constraints / protection]
    P --> T[Short PostgreSQL transaction + audit]
    T --> D[(PostgreSQL / RDS)]
    D -->|post-commit NOTIFY| L[One LISTEN connection per backend process]
    L --> H[Bounded trip-scoped SSE hub]
    H -->|invalidation only| F
    F -->|authorized REST refresh / poll fallback| A
```

1. Transport：SSE 解决服务端向浏览器通知；写入继续 REST，不把业务规则塞进消息层。
2. Distribution：PostgreSQL LISTEN/NOTIFY 跨 ECS/uvicorn 进程；不是单实例内存 Event Bus，也不是持久化队列。
3. Concurrency：行锁 + expected revision + idempotency + 原子事务，SSE 不能解决写冲突。
4. Governance：角色、约束、版本化认可、预订和历史决策保护，由后端负责；客户端仅消费 server permissions。

为什么不用 WebSocket：当前实时需求主要是 server-to-client invalidation，REST 已能满足写入，双向长连接协议和额外状态管理没有必要。为什么不用 Redis Pub/Sub/Kafka/AppSync：已经使用 PostgreSQL，提交后通知和简单恢复足够，无新增常驻服务成本。为什么不用 CRDT/OT：结构化行程及约束需要权威校验，不是无冲突文本共同编辑；冲突后保留意图、刷新并复核即可。轮询仍有价值但不能提供稳定低延迟，因此保留 5s 作为恢复/安全路径。未来存在真实容量/可靠性瓶颈，再测量并决定是否升级，而非声称当前方案可无限扩展。

## 4. A0 — 先理解现有系统再动手

实际发现：旧 Manual Add 直接插入，可能绕开分类/审计/pending protection；旧 structured change 路径默认不使用 revision/idempotency；protected kernel 只覆盖部分 writer，需要专用签名配置，不能简单把所有历史 B2C/B3 gate 打开。旧 Current Plan 轮询缺少完整 version/response-ordering，可能出现旧响应覆盖。Option C 已有独立 itinerary_revision trigger 和 final-plan approval，必须不被新的 item approval 混淆。

保留已有 SQLAlchemy、FastAPI、RDS、PlanChange、约束引擎、transaction/ledger primitives、session/navigation boundaries 和 PlanFeature；不建设另一套决策平台，不引入新 secret 或复用 invite secret 来实现普通编辑。评估证据见 [README A0](README.md#3-a0--current-state-assessment-accepted)，以及 [original baseline](https://github.com/shnnzdx/Cadensy/commit/62d7886fb3fb71ace48cab10d5ef2faddbc1122c)。

## 5. A1 — Direct Editing: 让用户直接修改而不经过 AI

### 5.1 核心设计

- Current Plan returns plan_revision; POST /api/plans/{plan_id}/direct-edits accepts typed update/add/delete; Manual Add /api/plans/{plan_id}/items delegates to same authority. Required Idempotency-Key + X-Expected-Plan-Revision.
- Short transaction: verify Trip/member and lock relevant state (Trip → membership → Plan → active items); check exact idempotency replay before rejecting stale revision; fingerprint request (SHA-256 for retry identity, not authentication); validate final combined schedule and affected constraints; commit plan changes, audit and ledger together. Identical retry returns prior result; reused key with different payload is rejected. No partial batch commit.
- Validate final state rather than sequential intermediate overlap: a swap may momentarily overlap during the first operation yet be legal after both operations. Real overlaps, hard conflicts, cross-trip/unauthorized requests or incompatible pending decisions fail without mutation. No AI call for ordinary edits.
- Day representation uses explicit date window with empty items, not another Day table; explicit Manual Add day_date/start_hour/duration_min supports empty day, before/between/after. Dates/times and overlap boundaries server validated.
- Replacement semantics: normalize place/title/coordinates/photo/tags/dietary provenance and price on server; preserve time/meal intent where appropriate. Do not inherit stale location or price, do not synthesize coordinates/verified source/free price; unknown price is null. Hard budget uses known subtotal, unknown cost remains unknown rather than zero. A1 no new migration.

### 5.2 Three revisions — one of the best interview topics

| Token | Meaning | Example |
| --- | --- | --- |
| Plan.revision | conditional write / stale protection | two editors read r7; one commits r8; other gets 409 and reviews |
| Plan.itinerary_revision | Option C final-plan approval epoch | material itinerary change invalidates outdated final approval; closed invite remains closed |
| PlanItem.content_version (A2) | version of one activity that a member endorses | changing activity invalidates that activity's approvals only |

Ordinary approval count can change without Plan.revision advancing, so front end must accept newer authoritative equal-revision snapshots. Do not use a single counter for all concepts.

### 5.3 Difficulties and solutions

**A1-D1 — 60 old Backend CI failures.** Compared same failure set on backend and stacked frontend runs ([48387290773](https://github.com/shnnzdx/Cadensy/actions/runs/48387290773), [48402495128](https://github.com/shnnzdx/Cadensy/actions/runs/48402495128)). Identified cross-session committed rows bypassing normal rollback fixtures (recorded 57/60 related to pollution; +12 ledger and +51 PlanItem counts), and obsolete route/literal assertions plus intentional changes in booking revision, explicit-placement payload and empty days. Added snapshot_root_ids / purge_roots_created_since in test harness and autouse cleanup scoped to newly created disposable roots, including on failure. Updated obsolete assertions to validate actual new contract rather than weakening tests. No production data purge. [CI 48413590085](https://github.com/shnnzdx/Cadensy/actions/runs/48413590085) 1508 passed / 0 failed. Failure categories in original record overlap; don't sum them mechanically.

**A1-D2 — constraint API 500 after delete.** Direct edit retains removed historical items; constraint conflict scan attempted to interpret removed settledness as an active enum. Backend lead reviewed and committed a narrow filter excluding removed items (not deleting history), with two HTTP/PostgreSQL regressions after deletion and all-items-removed. Exact [fix 676df2f](https://github.com/shnnzdx/Cadensy/commit/676df2f5d71daf24af64ea338c0c814c3deee1d1); [CI 48423089074](https://github.com/shnnzdx/Cadensy/actions/runs/48423089074), [joint CI 48424413287](https://github.com/shnnzdx/Cadensy/actions/runs/48424413287). Full backend 1510 passed. Lesson: soft deletion changes read semantics in every active-domain consumer, not only write path.

**A1-D3 — UI acknowledgement vs authoritative snapshot.** A response may be lost after commit; a GET may fail after definite successful POST. Treat these differently: unknown mutation retry same key/payload/revision/identity; acknowledged write with GET failure refresh-only, no second POST; stale 409 preserve draft, review latest, explicit reapply with new key/revision; rejected write never saved. Freeze gesture snapshot; abort on pointercancel/Escape/workspace change. Block new write while unresolved. Ignore stale GET and previous trip/plan identity, including late 404; ack floor scoped to current plan. Multi-item move atomic. Empty-day date cannot derive from items[0]. Replacement unknown price never zero. Frontend F01–F13 and closure recorded in [README](README.md); 247 frontend tests at A1 closure, real browser evidence reported by Frontend Section.

Source: [direct_edits.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/app/domain/plans/direct_edits.py), [transaction kernel](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/app/domain/transactions/kernel.py), [test_direct_plan_edits.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/tests/test_direct_plan_edits.py).

## 6. A2 — Approval, protection, request and offline semantics

Migration a2c1e7d9f204 adds content_version and consensus_protected_at to PlanItem, and item_approval, plan_item_change_request, trip_plan_change_seen. One approval per eligible membership per item/content version, explicit desired state PUT instead of toggle. Strict majority floor(N/2)+1 of eligible members, N>1 for group consensus. All members equal weight; no vote is not opposition. 2/4 editable, 3/4 protected. No self-consensus on solo trip. Partial vote withdrawal allowed before lock. Distinguish majority_consensus, actual_booking, settled_item.

**A2-D1 — membership changes and durable protection.** Initially recomputation could show a majority after departure without saving protection; later join raised denominator and silently unlocked. Persist protection timestamp in membership transaction when strict majority is achieved; already formed consensus survives join/leave. Recompute current counts for unprotected items, server owns effective permissions. No extra revision for same membership transaction. Two-session last approval vs edit requires shared lock/atomic transition; stale item version returns 409. Do not claim every possible deadlock interleaving was proven.

**A2-D2 — booking and old paths.** Reviewed booking could let wrong role mutate or resurrect removed item. Enforce Organizer-only booking via shared actor policy; reject removed items; unbook maps to settled, still protected under retained legacy contract. Ordinary delete of booked item blocked even for Organizer until allowed workflow. Freeze routine old /changes to typed direct-edit adapter with both headers regardless of old B2C/B3 values; legacy /updates/{notice_id}/object returns 410. Preserve already-pending historical settlement paths and Option C, not new Round/Confirm for routine edits. This was intentional temporary compatibility, v0.4.0 cleanup candidate.

**A2-D3 — material edit vs approvals and notifications.** Organizer may change protected activity subject to hard constraints/access/pending decisions; clear that item's votes and protection timestamp, increment content_version, keep actual booked flag if booked. Other items unaffected. Persist one anonymous group-visible notice naming activity and safe changed field(s), linked to committed change, no private constraint wording. No-op, rollback, replay don't create a false change notice. Approval is not a reservation; organizer edit does not change external booking.

**A2-D4 — lightweight request and privacy.** POST /api/plan-items/{item_id}/change-requests body for non-organizer on protected activity; Organizer sees all trip requests, participants/guests only own; status open/handled; PATCH /api/change-requests/{request_id} handled:true organizer-only, idempotent, no change to plan/content version. Handled does not mean accepted or applied. Explicit API errors maintain scope and avoid leaking unrelated data.

**A2-D5 — offline first visit and acknowledgement races.** GET offline-change-summary returns initialized:false,count:0,through latest committed boundary or null on first visit. Initialize only after actual Current Plan presented; no false historical banner. Later return count unseen changes; ack exact server boundary displayed, monotonic under membership/seen-row locks, null allowed for empty initial baseline. Do not acknowledge client clock or newer unrendered changes. Example display through A, concurrent B remains unseen after acknowledging A.

**A2-D6 — AI Apply correctness.** AI produces reviewed suggestion; application routes through exact direct-edit attempt with trip/plan/member/revision/item-version identity, not LLM authority or written reason/round. Rejected mutation plus failed GET cannot show saved. Confirmed commit/replay plus applied snapshot required for UI Applied. Unknown keeps retry identity. Real browser + actual PostgreSQL Apply 4:00 PM succeeded from stored deterministic option; stale revision rejected and Navy Pier unchanged. No real LLM delivery in this fixture; never use this as evidence of provider-level quality.

Accepted backend [eb3d7c3](https://github.com/shnnzdx/Cadensy/commit/eb3d7c3144706ac10bbfb9b3ddc09b1ddfb1d53b), [CI 48441292299](https://github.com/shnnzdx/Cadensy/actions/runs/48441292299) 1525 passed. Four-member browser/API run demonstrated 2/4 vs 3/4, Organizer reset, unaffected approval retained, booking, requests, offline and old-route freeze (see [README](README.md#four-member-representative-scenario-2026-12-10-local)). Historical pending decision not seeded in that browser run. Source [item_approvals.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/app/domain/plans/item_approvals.py), [test_a2_item_approvals.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/tests/test_a2_item_approvals.py).

## 7. Phase B — Realtime with existing infrastructure

### 7.1 Architecture and implementation

Migration d4e5f6a7b8c9 installs cadensy_notify_trip_change() + row triggers across plan/item, approvals, booking, request/comment, membership/invite/final approval, preferences/constraints and retained old settlement/notice writers. pg_notify('cadensy_trip_change', JSON with trip_id and scopes:['trip']) delivered after commit; rolled-back writes silent. Coarse Trip invalidation rather than event-specific payload/replay system; repeated events coalesced. No raw itinerary, actor, private constraints, token or request body broadcast.

Every FastAPI process starts one blocking psycopg LISTEN connection in dedicated thread (works on Windows Proactor); publishes to async event loop, per-Trip subscriber queues capacity 1, dirty coalescing. Reconnect publishes generic invalidation for subscribed Trips. Unsubscribe/disconnect cleanup and lifespan shutdown; no per-browser DB LISTEN or long-held request transaction. REST remains usable independent of listener health.

GET /api/trips/{trip_id}/events with Authorization Bearer and X-Trip-Id matching path. Fetch streaming rather than native EventSource for header-based auth. Events ready (listener_connected), invalidate, heartbeat and terminal access_revoked; retry:3000, ~15s heartbeat/reauth and check before event. Actual heartbeat/revoked payload contains trip_id only. Short session auth before stream and each event. No bearer query string, cross-trip isolation. Client abort on session/trip/logout/unmount, re-read resources on ready/invalidate/reconnect, dirty-during-refresh ensures no missed latest state; 5s polling retained because a healthy HTTP stream is not proof of healthy PostgreSQL listener. SSE is never a mutation ACK. Fragmented UTF-8/event frames parsed incrementally; stale Trip A responses cannot overwrite Trip B; unsaved preferences/group notes kept. Avoid automatic acknowledgement loops because seen-row writes can themselves invalidate.

### 7.2 Why database triggers?

Different existing writer paths including A1, A2, AI/generation and retained old settlement made application callback coverage risky. Transactional trigger gives uniform notification with commit/rollback correctness. Tradeoff: coarse refresh can overfetch and triggers add work per mutation; queue and client coalescing reduce bursts. NOTIFY not durable, reconnect + REST/poll recovers current truth; not suitable for guaranteed business delivery, which stays in PostgreSQL. Keep no extra paid service. Source [notifications.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/app/realtime/notifications.py), [runtime.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/app/realtime/runtime.py), [test_realtime_collaboration.py](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/tests/test_realtime_collaboration.py).

### 7.3 Actual difficulties/evidence

Backend CI initially found migration head assertions and test pollution in realtime fixtures; targeted fixes preserved isolation, 74 local focused regression, 7 actual realtime tests including two independent uvicorn processes on same disposable PostgreSQL. Backend accepted [19ceaa3](https://github.com/shnnzdx/Cadensy/commit/19ceaa3b8776559cb315901e1943f397b6b4cd7f), [CI 48473906956](https://github.com/shnnzdx/Cadensy/actions/runs/48473906956) 1532 passed/7 checks. Frontend acceptance found late Trip/current user/actions responses and dirty Preferences reset, fixed source identity guards and dirty-form preservation. Actual dual Chromium/dual backend joint acceptance 25/25 as recorded in README: ordinary edit, equal-revision likes, 3/4 consensus, protected edit, booking/request, blocked stream fallback, restored SSE, trip switch/logout/revoked membership, offline ack without loop.

| Path | Local write-response-to-visible |
| --- | ---: |
| SSE edit | 337 ms |
| SSE restored | 348 ms |
| SSE blocked, polling | 3943 ms |

These are two representative SSE samples and one fallback sample, not P95 or true database-commit latency; track_commit_timestamp was not enabled. First SSE update was observed with invalidate while next 5s poll was still several seconds away. Production ALB/multi-task latency and high-scale throughput not inferred. [Joint CI 48479886893](https://github.com/shnnzdx/Cadensy/actions/runs/48479886893); [B main CI](https://github.com/shnnzdx/Cadensy/actions/runs/48575227366) 1532 backend/282 frontend. Browser evidence is executor-reported and retained in the living record; reviewer independently verified CI and code.

## 8. Phase C — Integration, deployment and recovery

No extra major development. One coordinated release, no per-phase AWS spend. Focused local integrated smoke 89 PostgreSQL/SSE tests and embedded build passed; not a newly repeated whole browser journey. P0-V controlled-account HTTP test checked trip_created, invite_created, invite_opened, member_joined, preferences_submitted, dedup keys and privacy; first-plan event covered existing suite, not part of that exact flow; first_decision_completed definition preserved for formal legacy terminal decisions, not redefined as A2 likes. 264 activation/release-tool tests passed (1 deselected); migration preservation test passed. No real adoption metrics. Live AI provider smoke not run at C1; local Docker daemon unavailable but GitHub image jobs passed.

**C-D1 — release tool mismatch despite green Main CI.** At aa816ed, artifact workflow BUILD_ALEMBIC_HEAD, Gate M PR06B_ALEMBIC_HEAD and release APPROVED_ALEMBIC_HEAD were pinned to c0b2f9e5a6d3; verifier refused any other head. Updating app migrations alone did not update deployment tooling. #84 aligned artifact, Gate M inputs (normal V2 start c0b2, recovery mode), runner, catalog verifier, bound evidence and tests. Proved disposable PG upgrade c0b2f9e5a6d3 → a2c1e7d9f204 → d4e5f6a7b8c9 preserves representative history, content_version=1, no artificial consensus; verifies A2 catalog and realtime triggers. Kept immutable digest/source provenance and existing approval/rollback. [PR #84](https://github.com/shnnzdx/Cadensy/pull/84), [CI 48582498908](https://github.com/shnnzdx/Cadensy/actions/runs/48582498908). Lesson: CI green is necessary but not sufficient; release tooling and live schema are separate contracts.

**C-D2 — private RDS and missing restore evidence.** Codex reported private encrypted PostgreSQL 18.3 db.t4g.micro, Single-AZ, deletion protection, 7-day backups/PITR, existing ChargedBackupUsage; local DB read denied, ECS Exec disabled; no verified restore rehearsal. Snapshot alone or status available does not prove SQL recovery. Owner authorized bounded temporary restore/one-off ECS query (target incremental cost <$1, not guaranteed). Executor reported production read-only revision c0b2, manual snapshot cadensy-v2-gatem-preflight-20261210-1710, isolated private encrypted restore cadensy-v2-gatem-restore-20261210-1750, revision and four core table counts readable, both tasks exit 0, temporary RDS deleted skip-final-snapshot. No production write/config changes; snapshot retained through smoke, final disposition unknown. Restore evidence ref cadensy-v2-gatem-preflight-20261210. No secret or private row contents archived. This is REPORTED by Codex, not independently queried by ChatGPT; Gate M success is separate independent workflow evidence. Cost estimate not actual invoice.

**C-D3 — initial backend deploy preflight fails after Gate M.** [48617734105](https://github.com/shnnzdx/Cadensy/actions/runs/48617734105) failed in Verify provenance, Pydantic baseline, and bound Gate M evidence with curl HTTP 503, exit 22. The workflow contains a public /api/health baseline probe. It failed before promotion; same source was later promoted by [48618192022](https://github.com/shnnzdx/Cadensy/actions/runs/48618192022). GitHub logs support failure/retry, but not the precise 503 cause or actual recovery actions (e.g. ALB maintenance-rule change is a hypothesis, not proven). Do not manufacture an incident RCA. Lesson: separate database migration state, application health, maintenance routing and deployment preflight; do not rerun a successful migration just because backend deploy preflight failed. Future workflow should avoid self-conflicting maintenance/probe policies.

### 8.1 Actual release evidence

| Stage | Result |
| --- | --- |
| Main CI | [48586140213](https://github.com/shnnzdx/Cadensy/actions/runs/48586140213) 7/7; backend 1537 passed, 10 warnings; frontend 282 passed, 0 failed |
| Backend artifacts | [48586764339](https://github.com/shnnzdx/Cadensy/actions/runs/48586764339) success |
| Frontend artifact | [48594230678](https://github.com/shnnzdx/Cadensy/actions/runs/48594230678) success |
| Gate M | [48614176328](https://github.com/shnnzdx/Cadensy/actions/runs/48614176328) success; job log MIGRATION_STATUS=verified-pr06b-head |
| Backend | [48618192022](https://github.com/shnnzdx/Cadensy/actions/runs/48618192022) success, source/digest matched; bound Gate M and schema verifier |
| Frontend | [48619513560](https://github.com/shnnzdx/Cadensy/actions/runs/48619513560) success |
| Owner completion | Owner confirmed product task completed, 2026-12-10 |
| Full production smoke / real provider / production P0-V / live multi-task SSE | exact evidence not supplied to archival reviewer; do not infer from successful release workflows |

Immutable digests independently matched artifact/release logs:
- Backend runtime: sha256:4bd5e0fdcec40b5ce0f9ecc1ea81d13fb3499e93c0346de51682ea90d5fbf287
- Migration runner / verifier: sha256:75e7da381d59a7f57608d7cfd86301d396b9a582ba63a45aa36448e3b5445040
- Frontend: sha256:3b0ab8764c40bd26fbb84bb800520ee19f58a28f7a6046dfde24dc14fbcc2092

Version tag should identify exact released application commit, not later documentation commit. Do not move an existing tag silently. GitHub Release/Tag creation is separate; this archive itself does not create a tag, rebuild images or touch AWS.

## 9. Coordination & leadership decisions (interview-ready)

- Translate product intent into enforceable API rather than UI-only behavior: agree strict majority, booking truth, stale edit, no automatic consensus unlock, requester visibility and first-visit baseline; handoff actual pinned source and response contracts to frontend.
- Scope containment: frontend visual ownership, backend permission ownership; no new Round/Confirm; preserve Option C. Remove Grok intermediary; use one living document and one meaningful authorization. No speculative Redis/CRDT, no expensive separate stages.
- Evidence-based defect triage: compare failing test sets between stacked branches; attribute old baseline rather than blaming frontend; update tests for changed contracts; retain genuine assertions and add focused real-PG HTTP reproductions.
- Quality ownership: accepted backend SHA, frontend code/head distinction, actual CI job logs, not just agent saying “PASS”; freeze API for joint integration, repair concrete bugs only; distinguish ACK from applied state and local from production evidence.
- Release ownership: postpone artifacts to final version; inspect actual workflow pins; refuse fake backup evidence; use authorized short-lived resources and existing network; stop on failed preflight, then verify successful redeployment. Retain Owner final approvals.
- What could improve: initial inherited Gate M policies were too rigid for zero-user project; exact source/digest evidence binding even for unchanged schema, legacy runtime/decision branches, outdated docs and high operational cost. We spent effort in release-tool adjustment and restoration instead of feature value. v0.4.0 should simplify safely, not claim these improvements already shipped.

## 10. Next version boundary: v0.4.0 (proposed, not implemented)

Owner wants Lean Architecture: remove unused legacy decision/frontend/AI paths after dependency and data audit, keep modern Pydantic runtime and V2 semantics, retain historical Alembic chain and audit/Option C, simplify CI and release with manual on-demand artifact publication and conditional schema checks/migration, retain rollback/immutable evidence, audit actual 30/90-day AWS spend, prune ECR with protected current/rollback digests, review RDS backup, ECS sizing, ALB/NAT/IPv4/log retention and optional standby. Do not promise percentage savings without measured costs. No further production action authorized by this archive.

## 11. Evidence discipline and limitations

VERIFIED = pinned repository/code or actual GitHub log inspected; EXECUTED-PASS = named executor ran test; REPORTED = Codex/Frontend/Owner report, not independently reproduced; NOT RUN/UNKNOWN = no supporting result. This retrospective synthesizes accessible conversation and repository records, not a verbatim complete transcript or hidden reasoning. It preserves user-facing decision rationale, implementation contracts, actual observed failures and limits. No application code change, AWS mutation, or production testing was performed in the archival pass. Avoid publishing credentials, account-specific private data, unredacted logs or confidential constraints. The final production tag and any subsequent smoke evidence may be attached in a small follow-up record without changing historical facts.
