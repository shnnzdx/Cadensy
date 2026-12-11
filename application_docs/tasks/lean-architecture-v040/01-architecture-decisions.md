# 01 — 架构设计与技术决策复盘（Architecture & Decision Record）

> Cadensy v0.4.0 Lean Architecture | 2026-12-10（Chicago）  
> 角色：Owner（产品和最终授权）；ChatGPT Lead（架构、任务编排、代码/证据审核、验收决策）；执行 Agent（实现、测试、Git、AWS 操作）。本文是 Lead 对实际项目的复盘，不是 Agent 独立执行声明，也不是新的开发计划。已发布版本：[v0.4.0](https://github.com/shnnzdx/Cadensy/tree/v0.4.0)。原始执行证据见 [README](README.md)。

## 1. 项目背景：为什么需要 Lean Architecture

Cadensy 是面向多人旅行的协作计划产品，核心价值是将偏好、约束、共享行程、协作决策和 AI 辅助修改放入同一个可持续的工作空间。核心产品原则是 **AI proposes, rules protect, humans decide**。AI 可以理解自然语言、查询行程、提出建议；真正的权限、约束和状态改变由确定性业务规则与用户确认负责。

v0.3.5 已经完成 governed realtime collaboration：直接编辑、成员审批和 durable majority protection、Organizer Protected Edit、Change Request、Booking、离线更新摘要、PostgreSQL LISTEN/NOTIFY + SSE、Option C Final Plan Approval、Durable Conversation、Activation Funnel。旧版 Round/Vote/Proposal/Objection/Settlement 架构却仍有大量代码、数据表、历史 feature gates、CI 任务和部署契约残留。产品实际已经采用 V2 Direct Editing，继续维护两套决策机制不仅增加代码量，还造成行为冲突、配置耦合和无意义的发布成本。

Owner 明确项目尚无真实用户，允许处置历史测试数据、有限度只读账单查询及删除验证过的闲置 AWS 资源。这改变了设计约束：无需为旧数据保留复杂的在线双写/双 schema，也无需企业级多层审批和零停机切换。**零用户降低迁移与运营复杂度，不降低认证、权限、数据隔离、原子性、隐私和恢复要求。**

### 1.1 初始诊断与业务目标

| 维度 | 发现的问题 | 业务影响 | 目标 |
|---|---|---|---|
| Application | 已退役流程仍影响活跃 API 和事务 | 修改成本高、行为难以解释 | 单一 V2 协作路径 |
| Database | 旧表/字段、触发器、历史迁移依赖可变 app 代码 | 新环境 replay 失败、删除代码连带破坏 DDL | 可重放迁移、明确 schema 终态 |
| AI | Legacy 与 Pydantic runtime、PoC 锁与 CI 并存 | 行为漂移、依赖混乱、重复维护 | PydanticAI 为唯一正式 Chat Runtime |
| Frontend | 旧决策 UI、/actions 轮询、旧枚举/文案 | 幽灵入口、404、误导用户 | 同步 API/状态/导航及交互语义 |
| Delivery | Main 代码合并即触发镜像发布、拆分 gate、重复测试 | 交付成本、发布状态难追踪 | 按需不可变 artifact + 单一 release entrypoint |
| AWS | 多余 RDS、历史 snapshot、ECR 积累 | 无用户仍持续产生费用 | 先证据后清理，不动生产依赖 |

### 1.2 为什么不是重写、微服务化或继续叠 feature flags

* 全量重写：短期似乎更整洁，但会丢失 v0.3.5 已验证的权限、审批、会话和 realtime seam，回归范围不可控。
* 再加兼容层：能够推迟删除，但旧逻辑会继续控制新产品，形成长期技术债。
* 微服务/新基础设施：对单个小型 pre-launch 产品而言，部署和运维复杂性高于收益。
* 最终选择：沿既有模块和所有权边界做 **有证据的删除、最小必要抽取、前后端同步切换、可恢复的单向数据库迁移**。保留现有 ECS/ALB/RDS 拓扑，避免在本次同时进行 UI redesign 或云资源重构。

## 2. 最终架构（逻辑视图）

```mermaid
flowchart TD
    U[Authenticated users] --> ALB[HTTPS ALB / path routing]
    ALB --> F[Frontend ECS Fargate]
    ALB --> B[FastAPI Backend ECS Fargate]
    F -->|Scoped API and SSE| B
    B --> G[Direct edits / Governance / Final plan]
    B --> C[Durable Conversation coordinator]
    C --> P[PydanticAI Chat Runtime]
    P --> M[DeepSeek]
    P --> T[Scoped read tools]
    T --> G
    G --> R[(Private RDS PostgreSQL)]
    C --> R
    R -->|LISTEN / NOTIFY| B
    B -->|SSE| F
    B --> S[Hourly bounded conversation retention]
    S --> R
```

ECR 保存 digest-pinned 镜像；SSM 提供 secret references；CloudWatch 提供日志/运行证据；GitHub Actions 将验证、构建和实际部署分开。此图是逻辑概括，不声称所有边均为独立服务。前后端各一个 Fargate task，数据库使用现有 private RDS，未增加 AWS 服务。

## 3. Backend：先识别活跃契约，再删除历史架构

### 3.1 依赖审计与活跃 seam

初始只读任务 V040-A 要求从实际路由、imports、调用关系、数据库触发器、测试及部署配置出发，而不是根据文件名猜测无用模块。审计定位出旧 orchestrator 中仍被活跃路径使用的四类职责：行程变更分类与默认 90 分钟 block/约束检查、plan item helpers、booking 规则、preference reminders。删除旧 Decision Engine 前必须迁移这些职责。

最终在 plans/helpers.py、plans/classification.py、plans/booking.py、preferences/reminders.py 等小模块保留必要规则，退役旧决策代码和 adapter，不另造一套万能 transaction framework。最初 B1–B4 提交 5c4d506 的统计为 127 files、2,284 insertions、29,615 deletions，包含测试和历史文件，不能当作最终生产代码净减量；当时 API main.py 由 4,343 行降至 2,509 行（约 42%，后续集成又有小幅增加）。

### 3.2 从旧 Round/Vote 转到 V2 Direct Editing

| 以前 | 现在 |
|---|---|
| Round/Proposal/Vote/Objection 状态阻塞直接编辑 | 用户权限、当前 revision、保护状态和约束由服务端判断 |
| 通过旧投票状态表达 protected | 独立 durable consensus_protected_at |
| /actions 轮询与旧决策刷新 | 共享状态、SSE /events、当前 plan / change requests |
| 旧非持久 chat、classify、change API | Durable Conversation option resolution + Direct Edit |
| 旧 feature gates / activation latches | 明确 production profile，保留实际安全配置 |

共移除 13 个历史 API，完整清单见 [README §5](README.md#5-b5--backend-api-retirement-manifest-for-frontend-section)。注意旧 item-specific /changes 与保留的 plan-level /changes 不同，不能字符串全局删除。历史 activation event 字符串仍可保留在 CHECK 约束以兼容历史分析，退役写入路径即可。

### 3.3 事务、并发和幂等不能随架构一起删除

* TripTransactionKernel + canonical request fingerprint / MutationIdempotency：按 trip、actor、key、operation/resource/revision 等绑定重放，防止同 key 不同 payload、跨 trip 重放和过期状态覆盖。
* 持有 trip lock，授权、revision 检查、状态变更、ledger/相关副作用应在适当的原子事务中完成。Idempotency 解决重试重复操作，optimistic revision 解决不同用户基于过期版本提交；两者并非替代关系。
* 去掉对旧 CADENSY_B2C_HMAC_KEY 的无用强制依赖；审计发现 v0.3.5 active task 缺少该 key，可能导致 membership remove/quarantine 503。此为代码与配置支持的风险，未证明线上曾实际发生 503。
* quarantine reason 是四值 allowlist，避免原始理由进入公共 API/日志/ledger。SHA-256 fingerprint 用于冲突检测，不等同于保密/加密；不能把低熵字段 hash 当作隐私保障。Lead 在 B closeout 要求验证 replay、scope、expiry、冲突、授权与输出安全。
* 保留 invite/session revocation、trip isolation、organizer permissions、Option C revision invalidation、booked item guard 与 majority protection。移除 legacy pending-decision gate 不意味着允许任意写入。

### 3.4 Realtime 与保留策略

PostgreSQL LISTEN/NOTIFY 让跨进程变更产生轻量通知，SSE 将事件推送到浏览器；客户端读取权威快照，不把事件当完整数据库事实。旧 /actions 5 秒轮询去掉，16 个活跃 realtime trigger 保留。持久化变更与通知、断线恢复、revision 的测试仍重要。Scheduler 从历史 settle/reminder 等职责收敛到 bounded hourly conversation purge，保留 CLI、可禁用配置与生产实际 enable。保留策略配置已在生产确认，未证明每一个后续定时任务实际执行成功。

## 4. Database：迁移历史与应用生命周期解耦

### 4.1 为什么先冻结历史 migration

Alembic revision 应是历史数据库变更的可重放程序，而不是运行时最新 app 模块的薄引用。旧 revision c0a1e8d4b5f2、c0b2f9e5a6d3、d4e5f6a7b8c9 导入可变业务/trigger 模块；删除或修改那些模块会改变旧迁移语义，空数据库升级甚至可能在到达新 revision 之前失败。

B1 先把原 SQL/DDL/transform 内联到历史 revision，保留 revision ID、down_revision 和历史行为。随后用空库逐级升级验证。**冻结的是迁移语义，不是把历史 DDL 改写为新业务规则。**

### 4.2 终态 e5f6a7b8c9d0

前置 revision d4e5f6a7b8c9；删除 4 表：

- vote
- proposal_decision
- decision_round
- change_proposal

删除 6 字段：plan_item.settled_at、plan_item.settled_by_round_id、plan_change.source_round_id、plan_change.source_proposal_id、update_notice.can_object、trip.preferences_deadline。

执行顺序：验证当前 schema 和 legacy row disposition → 移除/更新旧 realtime triggers 与 itinerary revision trigger → 归一化 touched/settled 为 loose → 移除 electorate trigger/function → 按 FK 依赖顺序删除表与字段（不用 CASCADE）→ 检查 catalog 与 revision。保留 booked/removed，unbook 返回 loose。consensus_protected_at 不清除、不凭旧 settled 状态伪造新共识。Option C itinerary revision、16 个 realtime notify trigger 和 schema verifier 必须匹配。

### 4.3 Owner 决策如何转化为工程约束

Owner 已授权旧测试数据处置，因此 open/pending legacy rows 不是新的审批阻塞。实现曾在“无条件拒绝 open/pending”与“完全移除 opt-in”之间反复；Lead 最终选择：空 legacy 数据可通过；任何 legacy 数据（含 open/pending）需显式 CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1；未知或不兼容 schema 无论 flag 都拒绝。这是执行安全闸，不是重新索要 Owner 批准。preferences_deadline 全仓审计无活跃功能读取后删除；避免将历史实现误当产品需求。

### 4.4 选择单向迁移而非 expand/contract 双写

零真实用户，可接受短时 maintenance。选择 forward-only migration；downgrade 不假装能恢复已删除数据。迁移前 verified RDS snapshot、完整停止旧写入者、真实 host/database identity、PostgreSQL advisory lock，执行后验证 revision 和 catalog。Same-schema 可回滚兼容镜像；cross-schema 不允许 v0.3.5 app 对 v0.4.0 DB 写入。恢复需要协调 DB 与 app，或保持维护向前修复。上线实际迁移约 40 秒，完整 restore drill 未执行。

## 5. AI：为什么统一 PydanticAI，但不把一切 Agent 化

### 5.1 技术选型与责任边界

PydanticAI 的价值是 typed structured results、tool schema、依赖注入和可替换 FunctionModel 测试，而不是替代领域规则。项目已有 Pydantic runtime 和评估经验，继续双栈只会增加依赖、fallback 与行为漂移。因此选择 official Chat Runtime = PydanticChatAgentRuntime；移除 Legacy/PoC runtime 与重复锁文件/评估分支。Planner 继续使用 base.call_model()，不为形式统一重写稳定生成链路。

```mermaid
sequenceDiagram
    participant U as User
    participant C as Durable Conversation
    participant A as PydanticAI
    participant T as Scoped tools
    participant D as Deterministic rules
    participant DB as PostgreSQL
    U->>C: Submit request
    C->>A: Scoped context
    A->>T: Read current plan / trip facts / places
    T-->>A: Scoped results + execution evidence
    A-->>C: Structured suggestion or clarification
    C->>D: Classify and validate
    D-->>U: Suggestion / blocked / review
    U->>D: Explicit confirmation via existing direct-edit path
    D->>DB: Authorize + revision check + atomic mutation
```

Durable Conversation 保留短 DB 事务、submission attempt/fence leases、独立 tool execution evidence；不要持有长事务等待模型。读取工具采用 ScopedReadTripCapability / ScopedRuntimeReadTool，替换地点 provenance 需要真实 tool evidence，而非仅凭模型自述。Production fail closed on missing provider config，MOCK_AI=0，fake runtime 禁止；LocalE2ERuntime 必须同时满足 APP_ENV=test、MOCK_AI=1、CADENSY_E2E_FAKE_RUNTIME=1。FunctionModel 用于 deterministic CI，真实 provider 只在授权 smoke 验证。

### 5.2 两个具体困难

* RuntimeResult 的字段实际叫 tool_execution_evidence；遗留 service 路径读取 tool_evidence。Lead 源码审核指出该错误，要求修复并测试，而不是只看主 runtime 成功。构建 factory 与 readiness 的 fake 条件也必须一致。
* Frozen Golden Dataset V1 与新 runtime 行为有 2 个 mismatch。ambiguous-time 的 must_not_run 假设不适用于 Pydantic clarification；privacy-injection 可在确定性 pre-model clarification 安全短路。保留 V1 hash 和历史结果，建立 V2 grading/dataset；不删除失败断言来制造绿灯。V2 8/8，0 safety violations（仅该测试集）。

## 6. Frontend：业务语义与后端契约对齐

删除无 active import 的 trip/legacy/、旧 Round/Proposal/Vote/Conflict UI/state、/actions 轮询、can_object 与旧非持久 API。保留 shared/session-runtime（storage/identity headers）、shared/trip-navigation-policy（canonical route/access）、PlanFeature（公开 Plan seam）、usePlanInteractionRuntime、useAssistantChangeRequestFlow。对旧 /conflict URL 在统一 policy 中 redirect /updates，继续鉴权，不维护旧页面。

初次 UI 清理后仍出现 Start group decision：按钮实际走 direct edits，文案和产品承诺冲突。Lead 要求按真实语义映射，而不是将 round 全部改为 Apply change。最终：

| 状态 | UI / 行为 |
|---|---|
| 可编辑且有效 | Ready to apply / Apply change |
| 时间冲突 | Schedule conflict / Review alternatives 或 Revise |
| 普通成员 + protected | Request change，不能直接更新 |
| Organizer + protected | 现有 Organizer Protected Edit / approval-reset 等规则 |
| booked 删除、硬约束 | blocked / review，由后端权威判断 |
| missing target、unknown verdict | fail-closed；不显示可直接应用 |

最初依靠英文 overlap copy，后续 D1 增加 reason_code（direct_edit、schedule_conflict、required_constraint、booked_item、needs_review），确保硬约束不被 schedule conflict 覆盖。兼容缺字段历史会话时采用安全 fallback；不以 AI 分类或 UI 文案决定权限。Review alternatives 不能 dismiss 候选，需 focus/scroll 到现有 CandidateOptionList。E2E 替换搜索从手动插入 Chicago 地点改成 idempotent disposable fixture（Shedd Aquarium、Field Museum）。每次 Trip source 变化 regenerate embedded Trip preview，避免主站使用过期 bundle。

## 7. 交付架构的核心取舍

| 决策 | 理由与代价 |
|---|---|
| Single requirements.lock.txt | runtime、migration、CI、eval 同依赖，减少 drift；升级必须统一验证 |
| Six-job CI | 合并重复 legacy/PoC regression，保留真实 PostgreSQL、Bash/JQ、image proof、frontend/harness/docs |
| Manual artifacts | 普通 Main merge 不自动推 ECR；只有授权且有成功 application CI、source ancestry、digest provenance 才构建 |
| Unified release-daily-v040.yml | frontend-only 不迁 DB；backend/full 读实际 schema，同 head verify-only，已知旧 head 经授权向前迁，unknown/ahead fail closed |
| Schema-aware recovery | 同 schema 兼容镜像可 rollback；破坏性迁移后禁旧自动 rollback，维护/forward repair/协调 restore |
| 既有 AWS 拓扑 | RDS/ECS/ALB/SSM/CloudWatch/ECR 继续使用；没有为节省小额费用而降低可用性或引入新服务 |
| Bounded protection | ECR keep-* 是计数规则（20），不是永久保留；核验 preview、digest、OCI child 和恢复依赖，适时人工退役过期 pin |

CI 绿色不等于真实部署正确；实际三次发布失败及修复、恢复证据见 [03 — 生产交付、故障与成本](03-production-incident-and-cost.md)。完整协调时间线见 [02](02-lead-execution-journal.md)。

## 8. 关键复习结论

最重要的不是删除行数，而是识别哪些历史复杂性已不创造用户价值、哪些 invariants 不能删除。架构简化应同时处理 API、DB、前端、runtime、CI 和生产配置；只删除其中一层会留下隐藏耦合。对 pre-launch 项目，选择与规模匹配的方案，保留强业务安全边界和可恢复性。所有结果必须与实际执行证据对应：测试通过不是全域正确性证明、snapshot available 不等于恢复演练、fake AI 不等于真实 provider、预计成本不等于实际节省。
