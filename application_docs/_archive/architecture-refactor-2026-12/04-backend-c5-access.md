# 04｜Backend Candidate 5：Trip-scoped trust boundary（Phase 1–8）

## 审计结论：真实 authorization 缺口，不是单纯重构

原先 `current_membership()`（API；bearer + `X-Trip-Id`，开发环境可 fallback `X-Membership-Id`）只回答 **当前是谁**。某些 route 依赖它但不比对资源所属 trip；某些 route 自己写 `_same_trip`；某些把检查埋在 `trips/service`, `chat/service`, `decisions/orchestrator`；另一些完全 public。C4 结束后重新排序认为 C5 比 `main.py` 减肥更值得做，因为它是 correctness/security 问题。

### 发现的原始漏洞矩阵（CURRENT before Candidate 5）

| 资源 / 路由 | 当时实际行为 | 应当改变成 |
| --- | --- | --- |
| `GET /api/trips/{trip_id}` | 无 membership/public trip detail | 401 / foreign explicit path 403 |
| `GET /api/trips/{trip_id}/plans/current` | public current plan read | 401 / foreign path 403 |
| `GET /api/trips/{trip_id}/comments` | `_same_trip` 已保护 | 统一从 TripScope 进入 |
| `GET /api/trips/{trip_id}/updates` | 有 membership 但没 same-trip，可读其他 trip notices | foreign path 403 |
| `GET /api/trips/{trip_id}/actions` | route inline same-trip | 统一从 TripScope 进入 |
| `POST /api/trips/{trip_id}/chat` | chat service same-trip | API 先授权；保留 service defensive |
| `POST /api/trips/{trip_id}/plans/generate` | generator organizer+trip gate | API 先授权；保留 feature gate |
| `GET/PUT /api/trips/{trip_id}/preferences/me` | path id 被忽略，返回或修改 caller 自己 trip 的 preferences | foreign explicit 403 |
| `POST /api/trips/{trip_id}/constraints` | path id 被忽略，修改 caller 自己 trip | foreign explicit 403 |
| `GET /api/trips/{trip_id}/members` | `_same_trip` 已保护 | 统一从 TripScope 进入 |
| `POST /api/trips/{trip_id}/invite` | trip service organizer+trip gate 已保护 | API 统一进入，再执行 feature policy |
| `GET /api/plans/{plan_id}/changes` | public audit log read | 401 / foreign opaque 404 |
| `POST /api/plans/items/{item_id}/classify` | membership 但无 same-trip，可跨 trip classify | foreign opaque 404, zero side effects |
| `POST /api/plans/items/{item_id}/changes` | 可跨 trip 创建 change/proposal | foreign opaque 404, zero side effects |
| `POST /api/plans/items/{item_id}/comments` | `_same_trip` 已保护 | scoped loader 统一入口 |
| `PATCH /api/plans/items/{item_id}/booking` | orchestrator 保护 same-trip | scoped loader 统一入口，保留 defensive `WrongTrip` |
| `POST /api/updates/{notice_id}/object` | 无 same-trip，跨 trip objection/mutation | 404 |
| `GET /api/rounds/{round_id}` | public；可选裸 `X-Membership-Id` 仅填 my_vote | 401 / foreign opaque 404，移除 optional raw read |
| `POST /api/rounds/{round_id}/votes` | membership 但未校验 round trip | foreign opaque 404 |
| `POST /api/rounds/{round_id}/settle` | **完全 public mutation** | 401 / scoped 404 |
| `POST /api/rounds/{round_id}/extend` | organizer role 但未校验 round trip | foreign opaque 404 |
| `GET /api/proposals/{proposal_id}` | public | 401 / foreign opaque 404 |
| `POST /api/proposals/{proposal_id}/decisions` | 跨 trip 可能软失败 200/False | foreign opaque 404 |
| `POST /api/proposals/{proposal_id}/escalate` | 无 same-trip | foreign opaque 404 |
| `POST /api/proposals/{proposal_id}/deadlock` | organizer role 但未校验 proposal trip | foreign opaque 404 |
| `POST /api/trips/{trip_id}/members/{membership_id}/remind` | service 只比对 organizer 和 target membership，忽略 path trip | 三方 trip invariant |
| `POST /api/invites/{invite_id}/revoke` | service 已保证 organizer + trip | 统一 scoped invite 入口 |
| `GET /api/invites/{token}` / `POST .../join` | 有意 public preview/join | **保持 public exception** |

以上是当时审计出来的漏洞与行为，不是复现脚本；不包含真实外部攻击验证数据。

## Frozen interface：认证 ≠ resource access ≠ feature policy

- **Authentication：** `domain/auth.py` + `current_membership()`，负责 bearer/session/dev fallback、未认证 401；不负责某 resource 属哪个 trip。
- **Access：** `backend/app/domain/access/trip_scope.py`（纯 Python，不 import FastAPI），`TripScope(db, membership)` 与 `for_membership`；负责 trip-owned resource 的 owning trip 解析和 scoped loading。
- **Feature policy：** organizer-only、投票条件/round 状态、proposal、invite、generation、guest 约束仍留在原有 domain owner。
- **HTTP：** `main.py` 小的 mapper 将 `ForeignTripAccess→403`, `ScopedResourceNotFound→404`，并负责 payload/exception/commit；TripScope 不 raise `HTTPException`、不 commit、不发 token。

### 冻结的 401/403/404

**Explicit `/trips/{trip_id}`:** 未认证 401；`path trip_id != membership.trip_id` 直接 403，**不查询 foreign path 是否存在**；只有 authorized/scoped target 真实缺失才 404。

**Opaque `item_id/plan_id/round_id/notice_id/proposal_id/invite_id`:** 未认证 401；ID 不存在 404；ID 在另一个 trip 也 404（避免确认 foreign-resource existence）。

**Mixed path `{trip_id}+{membership_id}`:** `current membership trip == path trip_id == nested resource trip`；path mismatch 403；authorized path 下 nested missing/foreign 404。不能出现 URL 写 Trip B 实际操作 Trip A。

### Frozen loaders

```python
@dataclass(frozen=True)  # 设计草案；最终实现可有不同 dataclass flags
class TripScope:
    db: Session
    membership: TripMembership

# factory: for_membership(db, membership)
# explicit
require_trip(trip_id)
# opaque
require_plan(plan_id)
require_plan_item(item_id)
require_notice(notice_id)
require_round(round_id)
require_proposal(proposal_id)
require_invite(invite_id)
# mixed actual route
require_membership_in_trip(membership_id, trip_id)
```

**接口修正记录：** 最早曾提出 `require_trip_comments_trip`, `require_trip_updates_trip`, `require_trip_actions_trip`, `require_plan_for_trip` 等 endpoint-shaped loaders；被否决为浅 wrapper。改为仅资源导向 `require_trip`，feature 的 comments/updates/actions 查询仍由各自 controller/service 完成。最终 GitHub 上的 dataclass 实作与初始纸面 `frozen=True` 不完全一样，重要合约是 ownership 与异常语义，而非 decorator 字样。

### 需要保留在外的东西

`current_membership`, `auth.user_for_token`, `auth.membership_for_trip`；公开 invite preview/join；`trips/service` invite rules；`plans/generator` generation；`decisions/orchestrator` votes/change/booking；`decisions/organizer` remind/extend/deadlock；`chat/service` defensive；`_out` serialization；HTTP error mapping 与 `db.commit()`。

## 八阶段迁移实录

### Phase 1 — Authorization characterization（PASS）

仅 audit/route matrix，**无 runtime 变更，甚至无测试文件修改**。明确区分 CURRENT（包括漏洞）和 TARGET（安全收紧），绝不把 insecure 行为当 compatibility。检查 frontend 调用：`TripAppState.requestJson(...)` 已通过 `shared/session-runtime` 携带 bearer + `X-Trip-Id`（guest compat `X-Membership-Id`）；`GET trip`, `GET plan/current`, `GET round`, `GET proposal` 均已兼容收紧；`POST round settle` 无活跃 UI caller，仅 `trip/BACKEND.md` 描述。

定向 backend **78 passed, 6 failed**；6 个 `test_paths.py` 已知 Windows/Postgres cp1252 失败，后续需严格跟踪相同失败集合；full pytest 两个 collection blockers；frontend **7 passed**、trip build passed，frontend build 发生 `EBUSY`。Phase 1 以行为矩阵和 client 兼容结论通过。

### Phase 2 — Isolated TripScope（PASS）

新增 `backend/app/domain/access/{trip_scope.py,__init__.py}`，`backend/tests/test_trip_scope.py`。`require_trip` 先检查 membership/path；Plan/PlanItem/Notice/Round/Proposal/Invite 解析 owning trip；mixed `require_membership_in_trip` 先检查 path 再用 `(membership_id, trip_id)` scoped query；不带 HTTP/token/commit/organizer/vote。新测试覆盖各 chain、foreign-as-404、missing-as-404、403-vs-404。

当地工作区没有 `backend/.env`，原 Postgres test 失败 `fe_sendauth: no password supplied`；临时 SQLite harness 下 isolated **26 passed** + trips/invites/chat **32 passed, 1 warning**。生成的未跟踪 `.pytest-candidate5-phase2.db` 后续删除。因为是未接 HTTP 的 isolated seam，这个暂时接受；要求 Phase 3 前恢复 PostgreSQL。

### Phase 3 — Explicit trip paths（PASS）

恢复专用本地 PostgreSQL 环境、`tripsync_test`、运行时数据库；删除临时 SQLite DB；检查依赖 files 未改，`backend/.env` 被 `backend/.gitignore` 忽略。`main.py` 通过 `_require_scoped_trip(...)` 调 `TripScope.require_trip` 并做 HTTP mapping。迁移 trip detail/current plan/comments/updates/actions/chat/preferences GET+PUT/constraints/members/invite/plan generate（12 条）。特意把 public reads→auth，foreign updates/preferences/constraints→403；保留 feature gates，旧 `_same_trip` 暂保留。针对 API matrix 添测试。

PostgreSQL targeted **83 passed, 1 warning**。

### Phase 4 — Opaque resource reads（PASS）

`GET /plans/{plan_id}/changes`→`require_plan`，`GET /rounds/{round_id}`→`require_round`，`GET /proposals/{proposal_id}`→`require_proposal`。从 round GET 移除原 optional/raw membership header 读取；same-trip audit-log、`my_vote/tally/responded/total_members`、匿名 proposal status/privacy note response shape 不变。每条测 401/same-trip/foreign 404/missing 404。

Postgres targeted **89 passed, 1 warning**；decision `test_paths.py` 仍 **28 passed, 6 failed**，6 个历史失败身份未变。

### Phase 5 — PlanItem/Notice opaque mutations（PASS）

先 scoped load 再进现有业务：item classify、changes、comments、booking；notice object。API adapter 调 `require_plan_item` / `require_notice`；orchestrator 继续拥有 propose/classify/booking/objection。早期 `_same_trip` comments 和 booking `WrongTrip` 刻意保留，Phase 7 才考虑删。测试覆盖 401/success/foreign 404/missing 404 和拒绝后不发生数据库/领域副作用。

Postgres targeted **94 passed, 1 warning**；`test_paths.py` 基线 **28 passed, 6 failed** 未改变。

### Phase 6 — Decision/organizer/invite mutations（PASS）

迁移 8 条：round vote/settle/extend → `require_round`；proposal decision/escalate/deadlock → `require_proposal`；remind → `require_membership_in_trip`；invite revoke → `require_invite`。增加 API adapters `_require_scoped_invite`, `_require_scoped_membership_in_trip`。**`/rounds/{round_id}/settle` 从完全 public mutation 收紧为 authenticated + scoped。** Feature organizer rules 留在 `decisions/organizer`；vote/settle/proposal 留 orchestrator；invite revoke 留 trips service。拒绝后 round 不被 settle、proposal 不更改、invite 不 revoke、remind 不新增 notice。新增 6 个 access matrix 测试。

Postgres targeted **75 passed, 1 warning**；organizer **15 passed**；`test_paths.py` **28 passed, 6 failed** 且失败身份相同。

### Phase 7 — 删除重复通用 access checks（PASS）

在 `main.py` 只删已经被 TripScope 覆盖的 API-level `_same_trip` helper 与 comments/actions/item-comments/members 的直接比较；不改授权语义。Grep `_same_trip`/route generic `me.trip_id` 比较零命中。保留 `booking`→`orch.WrongTrip` mapping、`chat/service` same-trip、generator organizer/trip、trips invite、decisions feature defensive checks，因为未来非 HTTP caller 仍可能直接调用领域服务，不能让防御性不变量消失。

测试 targeted **75 passed**、organizer **15 passed**；schema **8 passed/1 failed**、jobs **4 passed/2 failed**、paths **28 passed/6 failed**；已知 cp1252 baseline，没有 Candidate 5 新 regression。

### Phase 8 — Final security/deletion closeout（COMPLETE）

仅删死 helper `_round_payload()`（旧 round optional membership identity 残影）。保留 `current_membership` 开发 `X-Membership-Id` fallback，因属于 C2 兼容 seam；保留 feature defensive invariants、constraint patch/delete 自己的 `preferences/service.py::NotYours` ownership policy。确认：

- explicit trip 路由（trip, plan-current, comments, updates, actions, chat, invite, generate, preferences, constraints, members）先 `TripScope.require_trip`；
- opaque route（round/plan changes/invite revoke/items/notice/proposal/decision）先 scoped loader；
- mixed remind enforce 三方 invariant；
- 唯一 public exceptions：invite token preview、join；
- `_same_trip`, `_round_payload`、route 内泛用 trip id 比较、旧 optional round raw identity、ignored path 均无残留；
- 审计到的 `db.get(TripMembership, ...)` 用于 auth/comment response shaping，`db.get(PlanItem,...)` 用于 round response shaping，`_plan_out` 查询仅在已 scoped 调用后，未见作为入口 bypass。

Test: Candidate 5 targeted **75 passed, 1 warning**；organizer **15 passed**；engine **22 passed**；jobs **4/2 failed**、schema **8/1 failed**、paths **28/6 failed**（旧 encoding）；full pytest 当时仅 `DEMO_END` collection error；trip build 和 frontend `build:trip-preview` 通过。**Candidate 5: COMPLETE**。

## 经验和局限

- 一条 route 有 `current_membership()` 不代表它真的校验了目标 resource ownership。
- 能否访问 trip-owned resource 与 organizer/round 状态等业务规则要正交，否则新的大 service 会制造更大耦合。
- 明确 explicit path 的 403 和 opaque ID 的 404：防止泄漏 foreign opaque ID 是否存在。
- 强制 authorization 在 feature mutation 前执行，并测试 rejected foreign access 的零副作用。
- 一些 domain trip checks 看似重复，但保留它们是为了 service direct caller 的 defensive guarantee。删除的是第二套 API generic owner，不是删除一切 trip 比较。
- 此档案不是渗透测试或部署证据；这里只记录 route-level 源码审计、自动化测试与阶段回报。
