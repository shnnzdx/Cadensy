# Cadensy v0.3.5 — Interview Evidence Bank / 面试内容提取

**Source:** [Backend & coordination retrospective](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md), [original delivery evidence](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/application_docs/tasks/governed-realtime-collaboration/README.md).  
Use this as factual material for SA / cloud / FDE / backend / SRE / technical sales interviews. Answers are drafts for adaptation, not claims of personal manual implementation. Explain the real AI-assisted collaboration: I owned product/architecture decisions and delivery coordination, used coding agents for scoped implementation, reviewed evidence and authorized releases. Say what you personally did; distinguish team/agent execution. No real users.

## 1. 60–90 second project overview (English)

Cadensy is an AI-assisted group travel planning workspace. In version 0.3.5, I focused on transforming it from a relatively heavy decision workflow into a governed real-time collaboration product. We let members edit ordinary activities directly, introduced versioned item approvals and majority protection, and separated actual booking status from group consensus.

On the technical side, I chose to keep REST as the authoritative interface and PostgreSQL as the source of truth. We used revision checks, idempotency keys and short transactions to prevent stale or duplicate writes. For live synchronization across backend processes, we added PostgreSQL LISTEN/NOTIFY and Server-Sent Events rather than introducing a new messaging service. I coordinated the backend and frontend around explicit API contracts, investigated regression failures and updated the deployment tooling for two new database migrations.

The final main CI passed 1,537 backend tests and 282 frontend tests. In controlled local browser testing, two SSE-triggered changes became visible in about 337 and 348 milliseconds, compared with about 3.9 seconds when polling was the fallback. We deployed the version through immutable ECR images, a verified RDS migration and ECS releases. These are engineering and controlled-test results, not actual customer adoption metrics.

## 2. 中文概述

Cadensy 是一个 AI 团体旅行规划与决策系统。v0.3.5 重点解决的是多人协作中的编辑成本、状态一致性与共识保护。旧版每次修改都可能需要较复杂的决策流程，我们将普通编辑收敛到 Direct Editing API，把认可、预订和最终行程批准分开。后端通过权限、约束、事务、版本和幂等保护数据，使用 PostgreSQL LISTEN/NOTIFY + SSE 通知其他成员刷新权威 REST 状态，减少轮询造成的延迟。我的重点是产品与技术方案、接口设计、任务拆解、前后端协调、回归问题定位和最终 AWS 发布。具体实现与测试由编码 agent 和前端角色执行，并通过实际源码及 CI 审查验收。

## 3. STAR stories — 逐项提取

### S1. Product decision / architecture selection

S: 旧决策流程有 Notice、Round、Reopened、Confirm，普通拖动也可能需要过重的协调；小团队无真实用户。  
T: 降低协作摩擦，又不能牺牲约束、共识、预订与权限。  
A: 将业务影响与操作字段区分；普通编辑无 AI/正式投票；严格多数 item approval + organizer protected edit + change request；AI 只建议；明确保留 final approval。比较 polling、SSE、WebSocket、Redis/managed service、CRDT 的适用性；选择现有 FastAPI + PostgreSQL。  
R: 单一权威 Plan，实际四成员与双浏览器联调通过；没有增加常驻消息服务。未测真实用户业务收益。  
追问: Why SSE rather than WebSocket? Why no Redis? Why not CRDT? Why keep backend governance? [A0–B](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md#3-系统设计把四类问题分开).

### S2. Concurrency / idempotency / distributed correctness

S: 两人同时编辑，网络超时可能在 DB commit 后才丢失响应，轮询可能返回旧状态。  
T: 避免 lost update、重复修改、部分批量成功和错误的成功反馈。  
A: conditional Plan.revision + short ordered row locks + request fingerprint and stable Idempotency-Key; exact replay first, stale different attempt 409; validate final batch and commit audit+ledger atomically; on client separate unknown retry vs known ACK/GET failure; preserve draft and explicit reapply with latest revision. Use per-item content_version for approvals, itinerary_revision for Option C.  
R: real PostgreSQL concurrency/idempotency tests and browser recovery; avoid duplicate mutation on failed refresh; no fabricated success.  
追问: 两个用户都读 revision 7？重试 key 相同但 payload 改了？两个活动交换为什么不能逐个校验？为什么普通点赞不必推进 plan revision？  
证据: [PR #76](https://github.com/shnnzdx/Cadensy/pull/76), [PR #77](https://github.com/shnnzdx/Cadensy/pull/77), delivery README.

### S3. Difficult regression / troubleshooting

S: A1 stacked CI had 60 backend failures even though frontend had not modified backend code.  
T: Determine whether real regression, legacy contract drift or test isolation.  
A: Compared failure sets at both pinned heads; investigated count drift and committed data via independent Sessions, not rolled back by normal fixtures. Added disposable-root snapshot and FK-aware cleanup; adjusted obsolete payload/gate assertions to actual contract. For separate constraint HTTP 500 after delete, identified removed historical PlanItems entering active scan, fixed narrow predicate and added two HTTP PostgreSQL regressions.  
R: backend 1508/1510 passing at respective closure. No production data deleted.  
追问: 为什么不能直接删失败测试？transaction rollback fixture 为什么没覆盖独立 Session？soft delete 为何影响读路径？  
证据: [CI 48413590085](https://github.com/shnnzdx/Cadensy/actions/runs/48413590085), [fix 676df2f](https://github.com/shnnzdx/Cadensy/commit/676df2f5d71daf24af64ea338c0c814c3deee1d1).

### S4. Governance / business rules and edge cases

S: strict majority could disappear when membership changed; booking/approval confused; old routes might bypass new behavior.  
T: Durable and privacy-safe consensus.  
A: versioned per-item desired-state approvals; threshold floor(N/2)+1 of eligible members (N>1); stored protection after majority including member departure, no silent unlock after join; Organizer-only booked management; organizer material edit clears affected approval and emits notice, booking stays protected; protect removed items; freeze legacy paths; lightweight open/handled requests scoped to requester/organizer; no extra votes.  
R: four-member joint test 2/4 editable, 3/4 lock, Organizer material edit resets only selected item, member blocked, booked retained.  
追问: four members 2/4 then one leaves? Why don't you automatically unlock? If Organizer edits booked activity, does external reservation change? Handled vs approved?  
证据: [PR #79](https://github.com/shnnzdx/Cadensy/pull/79), [PR #80](https://github.com/shnnzdx/Cadensy/pull/80), [CI 48441292299](https://github.com/shnnzdx/Cadensy/actions/runs/48441292299).

### S5. Realtime architecture / cost-aware solution

S: Multiple backend processes, old 5s polling, no shared in-memory state.  
T: Near-real-time experience without expensive infrastructure or rewriting REST.  
A: transactional PostgreSQL triggers emit trip-only invalidation after commit; one LISTEN thread/connection per process, bounded dirty queue per subscriber; fetch stream with existing auth headers; heartbeat + reauthorization; REST refresh, abort/reconnect, retained polling and dirty coalescing; reject cross-trip, no private data payload.  
R: two-uvicorn PostgreSQL test and dual Chromium acceptance 25/25; local write-response-to-visible 337/348ms vs 3943ms fallback. No extra message broker.  
追问: What if NOTIFY is lost? Why use triggers? Why not one listener per browser? How do you handle slow clients? What if member is removed? How do you prove SSE rather than polling? How would you scale with real users?  
证据: [#82](https://github.com/shnnzdx/Cadensy/pull/82), [#83](https://github.com/shnnzdx/Cadensy/pull/83), [realtime tests](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/backend/tests/test_realtime_collaboration.py).

### S6. AI reliability / FDE

S: natural language suggestion is useful but AI may be stale, invalid or outside user permissions.  
T: Make AI output actionable without delegating authority.  
A: capture trip/plan/membership/revision/item-version binding on review; Apply through same direct-edit policy with stable retry identity; explicit rejection vs unknown vs refresh-only classification; no hallucinated successful result; no automatic Round/Confirm.  
R: browser stored deterministic suggestion applied to actual DB and visible at 4 PM; stale suggestion rejected, Navy Pier unchanged. This tests Apply path, not live LLM quality.  
追问: 为什么不用 AI 直接写数据库？为什么既有 AI 还需 Cadensy？如何评价 AI correctness/cost/latency? Answer latter as proposed evaluation (grounded/valid/actionable rate, reject/fallback, latency/token cost, user review), not measured figures.  
证据: [four-member A2 scenario](README.md#four-member-representative-scenario-2026-12-10-local).

### S7. Release engineering / AWS migration safety

S: CI green, but deployment tools still pinned to Option C schema; RDS private and backup proof missing.  
T: Safely publish two new migrations and coordinated ECS release without opening DB access or extra long-lived resources.  
A: verified old constants, aligned image runner/Gate M/verifier/evidence through #84; disposable migration test retained historical rows; Owner-approved one-off ECS read-only revision + isolated encrypted RDS snapshot restore and read-only query, then delete restore instance. Immutable digests match source; Gate M before backend/front; initial backend preflight 503 stopped promotion, subsequent run succeeded. No automatic downgrade.  
R: schema migration and both release workflows succeeded; final CI 1537/282. Actual detailed production smoke/provider/P0-V evidence not supplied to reviewer.  
追问: Why separate artifacts and release? Why can't a snapshot ID prove recoverability? Why is RDS private? What does rollback mean after DB schema changes? Is restore drill needed every release?  
证据: [#84](https://github.com/shnnzdx/Cadensy/pull/84), [Gate M](https://github.com/shnnzdx/Cadensy/actions/runs/48614176328), [first failed release](https://github.com/shnnzdx/Cadensy/actions/runs/48617734105), [successful backend](https://github.com/shnnzdx/Cadensy/actions/runs/48618192022), [frontend](https://github.com/shnnzdx/Cadensy/actions/runs/48619513560). Do not claim 503 RCA beyond observed failure and subsequent success.

### S8. Leadership / stakeholder communication

S: Multiple roles, inherited heavy procedures, frontend and backend evolving at different SHAs.  
T: Deliver a coherent product without unnecessary phases, conflicts or uncontrolled cloud changes.  
A: owner-directed small-team policy; one living doc; split into vertical slices; contract-first handoff, stacked PRs, explicit accepted SHA, scope discipline, compare actual failure sets before attributing ownership, joint tests only for real integration, defer intermediate ECR and deploy once; keep Owner merge/spend/production control.  
R: #76/#77, #79/#80, #82/#83, #84 merged; release source pinned. Evidence-based tradeoffs; no adoption claim.  
追问: How did you handle competing priorities? How did you deal with AI agents making mistakes? What did you do when CI failed? What would you simplify now?  

## 4. 高频技术追问与回答要点

| Question | Answer points |
| --- | --- |
| Why REST + SSE instead of WebSocket? | REST commands already exist; only server-to-client invalidation needed; SSE is simpler; auth header fetch stream and reconnect. |
| Why PostgreSQL instead of Redis? | Existing transactional DB; NOTIFY after commit; one connection/process; no broker cost; ephemeral by design; REST is truth. |
| Is SSE reliable? | Not durable delivery; authoritative refresh on ready/reconnect and poll fallback; durable notices/audit in DB. |
| Is the system real-time? | Near-real-time local representative measurements, not production SLA, not guaranteed under all load. |
| What about security? | Scoped member identity, server authority, per-send/heartbeat short DB reauth, private constraint redaction, no token URL. |
| Why a version and an idempotency key? | Separate stale intent from retry of same logical command; one key is not concurrency policy. |
| How avoid lost update? | Expected Plan revision, short locks, atomic final-state validation; return 409, keep intent, review/reapply. |
| Why distinguish three versions? | Plan mutation, final approval epoch, item-specific endorsement have different invalidation scopes. |
| How does booking differ from majority? | Both protect, but actual reservation truth independent; change notice doesn't imply external booking update. |
| How handle offline updates? | Durable changes after per-member boundary, first-visit initialize, exact presented server through, monotonic ack. |
| What if last vote and edit race? | Shared lock/transaction and content version; one valid outcome, stale/protected rejected. |
| How detect frontend stale responses? | Scope by Trip/Plan/membership and sequence; same-revision newer approval state may apply; ACK distinct from snapshot. |
| What if backend dies after commit? | Retry exact command using ledger; SSE ephemeral, REST reconciles; no false saved. |
| Why immutable Docker digest? | Reproducible promotion, exact source binding and rollback; no mutable latest. |
| Why did CI not prevent migration blocker? | Code tests != deployment workflow head compatibility or live schema; verify release tools too. |
| Why not downgrade on deploy failure? | Schema changes can be incompatible/data-destructive; application rollback separate; verify compatibility and restore plan. |
| How measure business value? | Future actual activation/edit/approval/409 metrics; controlled activation rows verified locally, no real users. |
| How keep cloud costs low? | Reuse existing PG instead of broker, one listener/process, avoid per-phase artifacts, temp restore cleanup; actual AWS bill reduction not measured. |

## 5. Resume evidence and wording

Possible factual bullets (adapt personal role honestly):
- Designed and coordinated a governed collaborative editing architecture for an AI travel planning application, combining versioned REST writes, PostgreSQL transactions, idempotency and server-enforced item-level approval/protection.
- Led adoption of PostgreSQL LISTEN/NOTIFY and authenticated SSE with bounded per-process fan-out and polling recovery, validating cross-process synchronization in local browser tests (337–348 ms representative write-response-to-visible vs 3.9 s fallback).
- Coordinated schema migration and digest-pinned AWS ECS/ECR deployment, resolving release-tool/schema mismatch and verifying a temporary RDS restore path; final CI passed 1,537 backend and 282 frontend tests.

Do not claim reduction by 90% as generalized production benchmark; only two SSE samples versus one fallback. Do not claim measured customer satisfaction, user count, revenue, P95, commit timestamps, live AI quality or actual cost savings. If asked for exact actions, identify Owner's own decisions and agent execution; no unsupported individual code ownership.

## 6. Lessons / what I would do differently

- Product development: simplify default collaboration earlier, avoid long retention of two workflows after transition.
- Engineering: align write semantics, DB schema and deployment tools at the same time; put release-readiness checks against current Alembic target in CI.
- Testing: isolate commits across test sessions, keep real PG tests for transactional behavior, distinguish deterministic fixtures and live AI.
- Operation: avoid deploying each development increment. Simplify Gate M for unchanged schema, require appropriate actual recovery evidence only when needed; use verified schema checks and conditional migration, not repeated forced migrations.
- Cost: review actual AWS bill before changes, protect current/rollback images in lifecycle policy, choose smallest sufficient resources and avoid idle temporary resources.
- Leadership: clear API contract and one coordination record are more useful than repeated process; keep essential correctness and evidence, remove speculative gates.

## 7. Evidence map

See [retrospective](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md) for technical narrative, source links, all PR/CI/release pins, backup evidence limits and v0.4.0 boundary. See original [decision history](DECISION-HISTORY-2026-11-23.md) for historical alternatives and business tradeoffs; [frontend record](FRONTEND-DESIGN-RECORD.md) for interaction choices. Use exact source links when preparing interviews. The archive is based on accessible decisions and records, not a transcript or independently rerun tests.
