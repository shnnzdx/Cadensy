# 04 — 技术面试复习手册（Interview Study Guide）

> 适用于 Cloud Solutions Architect、AI Solution Engineer、FDE、Cloud/Platform Engineer、Backend Engineer、技术型客户解决方案岗位。先读 [01 架构](01-architecture-decisions.md)，再读 [02 Lead 过程](02-lead-execution-journal.md) 与 [03 生产事故与成本](03-production-incident-and-cost.md)。这里的口述模板应按真实个人贡献调整：Owner 负责产品和最终决策、Lead 辅助设计审核、编码 Agent 实现和操作。不要把 AI 辅助交付包装为全部手工编写，也不要将有限 smoke 当生产规模 benchmark。

## 1. 一分钟项目介绍（中英）

Cadensy 是我做的多人旅行协作系统。它将个人偏好、硬约束、共享行程、实时协作和 AI 自然语言辅助整合在一起。在 v0.3.5 已经实现 V2 直接编辑和治理机制后，我发现旧投票架构仍然留在 API、数据库、前端和部署流程中，给开发、验证和运维带来不必要的复杂度。v0.4.0 的目标不是重写产品，而是在保留权限、共识保护、事务和实时同步的前提下，从全栈删除已退役依赖，统一 PydanticAI Chat Runtime，简化 CI/CD，并优化 AWS 成本。整个过程使用 AI coding agents、独立分支、GitHub CI 和真实生产验证。我参与并主导产品与技术取舍，使用 ChatGPT 进行架构协调与审核，并让执行 Agent 实现和验证。最终成功上线，真实 DeepSeek 三个场景均通过，预计月成本降低约18–20%。

Cadensy is a collaborative trip-planning application that combines shared itineraries, individual preferences, hard constraints, real-time collaboration, and AI assistance. After introducing direct editing and stronger governance in v0.3.5, I found that the previous voting architecture was still coupled to our APIs, database, frontend, and release process. I led a lean-architecture initiative to remove that obsolete complexity without weakening authorization, consensus protection, transactional consistency, or real-time synchronization. I used AI coding agents with explicit ownership boundaries, source-level reviews, and executable acceptance criteria. We consolidated the chat runtime around PydanticAI, simplified delivery, migrated the production PostgreSQL schema, and verified three live DeepSeek scenarios. The AWS cleanup also projected roughly 18–20% lower recurring monthly costs, pending confirmation from the next billing cycle.

## 2. 架构设计类（SA / System Design）

### Q1. 为什么要改架构，而不是继续增加功能？

**回答思路：** 从产品阶段、旧架构耦合、目标和风险开始。当前零真实用户，允许短维护；不是所有旧代码都能删除。先追踪活跃 seam，再抽取保留规则，退役不再服务产品的路径。

**English:** I started with the product behavior that needed to survive, rather than a target number of lines to delete. The legacy decision engine was no longer the main user workflow, but its dependencies still affected active writes, database triggers, frontend polling, and CI. I chose an incremental cutover around existing domain boundaries instead of rewriting the application.

追问：如何证明 dead code？检查 active imports、route registration、runtime caller、DB trigger/FK、配置与 CI 引用、E2E network evidence。静态搜索仅第一步。

### Q2. 请设计 Cadensy 的云架构，并解释组件选择。

**答案：** ALB 终止 HTTPS、按路由转发 frontend/backend Fargate；FastAPI 处理业务，private RDS PostgreSQL 持久化；ECR 存不可变镜像、SSM secret references、CloudWatch 日志；PostgreSQL notify + SSE 做协作推送。各服务各一个 task 适合 pre-launch，不声称 HA。ALB 和 RDS 有基础固定费用；不引入 NAT 或新的消息集群。本次保留现有拓扑而非强行优化每个组件。

追问：如果流量 100 倍？这是未来方案：先压测、观察 CPU/memory/latency、DB connection saturation、SSE concurrency、provider latency/cost；按瓶颈扩展 stateless ECS、连接池/DB 资源，必要时评估更可靠的事件分发、Multi-AZ、缓存和限流。不能声称 v0.4.0 已实现这些。

### Q3. 为什么不选择微服务？

团队和用户规模小，域内事务关系密切，拆分会增加跨服务一致性、网络、部署与运维成本。模块化单体仍可明确 domain ownership 和内部 seam。若以后独立伸缩需求、团队边界或失败隔离收益明显，再据证据拆分。

**English:** I preferred a modular monolith for the current stage. Microservices would have introduced distributed consistency and operational overhead without a demonstrated scaling need. I kept clear domain boundaries so future extraction remains possible.

### Q4. 安全与成本如何权衡？

零用户允许 maintenance 和测试数据处置，不允许弱化 authentication、trip isolation、role permissions、idempotency、secret handling、recovery。删除 inactive RDS，不删除活跃 RDS/ALB，不因小额节省重构网络或降低恢复能力。费用基于 Cost Explorer 而非标价。

## 3. Backend / Database / Collaboration

### Q5. 如何设计多人协作修改，避免覆盖别人的修改？

服务端检查 actor/trip scope/role、expected revision、item state 和 protection；事务内锁住聚合、重新验证并写入，成功后版本变化；stale revision 409 让前端重新拉取/审查。Idempotency key 绑定 request fingerprint 与作用域，重试同一操作不会再次写入，不同 payload 不能复用同 key。

**English:** Optimistic revision checks prevent conflicting updates based on stale state, while idempotency handles repeated delivery of the same command. The database transaction is the authoritative boundary for authorization, validation, and mutation. The client never overrides those decisions.

追问：lock 和 revision 重复吗？lock 保证并发事务序列化，revision 捕获用户基于旧视图的意图；idempotency 处理网络重试，三者解决不同问题。

### Q6. 多数保护如何区别于旧 Vote/Round？

旧 round/vote 是退役的决策编排；当前 item approval 形成 durable consensus_protected_at，普通成员不能直接修改受保护活动，可通过 Change Request；Organizer 使用特定保护编辑流程。Booking 是独立 lifecycle，unbooking 回 loose 不取消已存在的共识保护。不能从历史 settled 状态凭空创造 V2 共识。

### Q7. 为什么用 PostgreSQL LISTEN/NOTIFY + SSE？

业务状态由 PostgreSQL 持久化，通知用于提示其他连接重新读取权威状态；SSE 适合 server-to-client 单向事件，现有 HTTP API 用于客户端 writes。避免历史 /actions polling 的空耗。通知不是 durable event log，需处理断线/reload/stale snapshot，不能假定每条通知必达。当前有本地两 session DOM sync 证据；生产仅有 SSE connection、redirect、network checks，Day-2 DOM assertion 未覆盖。

### Q8. 为什么历史迁移不应该依赖最新应用模块？

迁移应可重放。若旧 revision import 最新 trigger/function，删除模块或改变语义会使新空库在到达最新 revision 前失败。保留 revision graph，把当时 DDL/transform 固定在历史 migration。验证 empty DB→旧 head→新 head、seeded old DB→new、ORM/catalog/trigger parity。

**English:** An Alembic revision is historical database code, not a reference to whatever the application happens to implement today. I froze its historical DDL before removing the application modules it used, so a fresh database could still replay the entire migration chain.

### Q9. 如何处理破坏性数据库 migration 与 rollback？

先明确 4 表/6 字段删除及 Owner legacy data opt-in；验证 actual DB identity、schema、snapshot 和旧写入者已停；advisory lock 防止并行 migration，向前升级并验证 catalog。旧 app 与新 schema 不兼容，所以禁 destructive transition 的 automatic old-image rollback。Same-schema 才允许已验证兼容的 app rollback；cross-schema forward repair 或协调恢复 DB + app。RDS snapshot available 不是 restore drill。

追问：为何不用 zero downtime？本项目无真实用户，单次 maintenance 低风险且成本小；对有用户的系统可能需要 expand/contract、dual compatibility、迁移批次与更强 recovery 验证。

### Q10. 什么是 fail-closed？项目中有哪些具体例子？

未知 schema 不迁移；legacy rows 无 opt-in 不删除；production fake runtime 不允许；缺失/未知 AI verdict 不显示 Apply；ECR preview 失败不视为空成功；wrong source/digest/CI 不部署；member 不符合权限 409/403。Fail-closed 可能牺牲某些可用性，但防止未知状态导致不可逆破坏。

## 4. AI / FDE / AI Solution Engineering

### Q11. 为什么需要 Cadensy，而不是直接让 ChatGPT 生成旅行行程？

普通聊天可以生成文本，但多人协作需要共享且持久的计划、成员身份、私有约束、并发编辑、保护状态、变更审批和最终计划。Cadensy 将 AI 接入受控工具和持久业务状态；AI 提供理解和建议，规则保护，用户决定。价值不是更长的回答，而是可靠地执行协作任务。

**English:** A general-purpose chatbot can generate an itinerary, but that does not solve shared state, individual privacy, conflicting edits, protected decisions, and accountability. Cadensy turns AI suggestions into governed workflow actions. The model proposes; deterministic rules and explicit human confirmation control the actual mutation.

### Q12. 为什么选择 PydanticAI？

Typed structured output、tool schema、dependency injection、可测试 FunctionModel，适合工具驱动的 chat suggestions。它不是安全保证本身；服务端 scope、权限、revision 和 deterministic rules 必须独立存在。统一 Legacy/PoC 为 official chat runtime 减少配置/测试 drift。Planner 仍用简单 base.call_model()，因为不必把所有 LLM 调用都包装成复杂 agent。

### Q13. 如何防止 AI 越权修改或泄露信息？

Scoped read tools 只提供当前 actor/trip 可见信息；私有约束不直接公开；replacement proposal 要有 actual tool execution evidence；structured result 经 domain validation；显式用户确认走现有 direct edit；再次检查 role、revision、hard constraints。不要让 LLM 输出成为 authorization。真实 Case C 验证 marker 未泄露、非法直接提交 409、revision 不变，但仅证明测试场景。

### Q14. 为什么使用 durable conversation？

模型调用可能慢、失败、重试；需要跨请求保持消息、submission、结果和确认上下文，避免 long transaction 等待外部 API。短 DB txns + attempt/fence lease 控制迟到/重复执行，记录 tool evidence，支持恢复。定时 bounded purge 控制保留期限。不要声称 exactly-once provider execution；用户确认 mutation 的幂等与 provider call 是不同问题。

### Q15. 如何评估 AI 的正确性和业务价值？

四个维度：

- Technical quality：grounded response、tool evidence、structured legality、constraint/privacy、安全失败与 fallback。
- Business outcome：能否减少重复协调、建议可用性、确认后有效完成任务；当前零用户，不声称 adoption/ROI 已量化。
- Latency：分 model calls、tools、domain/DB、端到端；真实三例约3.04/9.86/7.88秒，非平均/P95。
- Cost：请求次数、token、pricing、retry、模型选择；17 requests 报告估算 $0.015–$0.025，exact tokens 未返回，不能报实际账单。

分层验证：FunctionModel deterministic test + Frozen Golden Dataset V1/V2 + local E2E + authorized live smoke。V2 8/8 仅说明这8个可重复场景，生产 live3/3 是独立小样本。

### Q16. 如何定位 AI 效果不佳的根因？

先分类：用户意图/上下文、retrieval/tool scope、provider/model、schema/structured output、domain rules、UI/confirmation、DB state/latency。以 submission trace、tool evidence、failure taxonomy、request count、revision 及实际结果逐层隔离。不要第一反应换更强模型。示例：V1 ambiguous-time mismatch 是 fixture/pre-runtime 假设；privacy-injection safe clarification 是历史 grading 不适用，保留 V1，建立 V2。另一个真实问题是 Planner duration null 造成默认90分钟 block overlap，这是生成/业务规则一致性，不一定是模型能力不足。

### Q17. 如何建立持续优化闭环？

定义可重复数据集与安全不变量 → 分离 fake/live 评估 → 保存版本化 dataset 和 traces → 分类失败根因 → 小范围修复 → 回归历史 + 新 case → release 后观察实际质量、延迟、成本与用户行为。后续增加 token telemetry 和 Planner overlap 验证，不以一次成功作为完整可靠性证明。

## 5. CI/CD / Cloud Reliability / Incident Response

### Q18. CI/CD 设计的核心原则？

Source validation 与 artifact publication 与 production deployment 是不同阶段。CI 检查 exact source，构建不可变 digest，release 验证 Main ancestry/成功的 application checks，避免 docs-only green 冒充 release provenance。部署只在明确授权触发。统一 dependency lock 避免本地/CI/Docker/eval drift。前端-only 不执行 DB migration。

### Q19. 为什么 CI 全绿，但实际部署失败三次？

因为当时验证了 application correctness、可重放 migration、镜像能构建和部分静态 contract，却未充分验证真实 AWS JSON shape、生产 ALB-only Task Definition、release 实际调用的脚本是否被打包。三次分别是 jq context、healthCheck contract、missing migration script。修复不仅修改错误行，也更新验证覆盖。

**English:** The green CI established that the application and images could pass their existing tests, but the release orchestration still had gaps at the boundary with real AWS configuration. That distinction became clear when three release attempts failed for different reasons.

### Q20. 请讲一次复杂线上故障（STAR）

**Situation:** Third release failed after preflight, during the database migration step. The upgrade removed legacy tables, so blindly restoring the previous app could have been unsafe.

**Task:** Establish the actual production state, preserve recovery options, and resume the deployment only after identifying the cause.

**Action:** I used the Lead workflow to inspect GitHub Actions logs, identify the failing stage, stop automatic retries, and direct the execution agent to collect ECS stopped-task details, CloudWatch logs, and a read-only database revision/catalog check. The database was still on the old revision and both services were drained. The root cause was a missing migration entrypoint inside the container image. We corrected the Dockerfile, strengthened the image proof, and added migration failure diagnostics before rebuilding and releasing.

**Result:** The next coordinated release passed all three jobs. The actual migration completed in roughly 40 seconds, the new ECS services were healthy, and the application passed the authorized production smoke tests. The restore drill and full production browser DOM synchronization remained unverified.

中文记忆：失败阶段 → 不确定 DB 是否变化 → 停止盲重试 → ECS/CloudWatch/只读 SQL → 缺脚本而非 DB 故障 → COPY + CI proof + diagnostics → 40秒迁移成功。Lead 的初始 DBName 假设未被证实，应如实说明排查过程。

### Q21. 如何改进事故后发布验证？

从静态字符串 assert 到真实行为：sanitized AWS fixtures + jq execution；Task Definition/ALB readiness contract；实际 Docker image 入口测试；迁移失败收集 task ARN/stop reason/exit/CloudWatch；验证 candidate identity 不被自动 rollback 冒充；schema-aware recovery 与 interrupted release；完整 maintenance/public access 验证。先在非生产测试，不能用真实 destructive release 反复发现下一个错误。

### Q22. 如何保障 ECR cleanup 不破坏 rollback？

镜像不是仅由 tag 定义。核实 immutable digests、OCI indexes/child manifests、active ECS、candidate、rollback、migration 和 recovery dependencies；keep-* count20 不是永久保护。检查新增后的 protected set、真实 lifecycle policy/COMPLETE preview，拒绝不匹配/失败；退役旧 pin 前确认没有恢复依赖。

## 6. FinOps / 商业技术方向

### Q23. 如何开展云成本优化？

**English:** I started with actual Cost Explorer data instead of relying on pricing estimates. I separated recurring usage from credits and taxes, then compared the service-level spend with resource utilization and dependencies. The biggest actionable item was an idle RDS instance. We also cleaned up obsolete snapshots and ECR images while preserving active and rollback dependencies.

证据：30-day net $82.63；90-day net $156.13（含 credits），RDS $27.61/30d 最大之一；四次 CE 调用 $0.04。14天旧 RDS 零连接与依赖证据；删除前经 Owner 授权，清理后验证 health。估算 $15–16.50/月、$180–198/年，18–20%，尚未从新账单实现验证。

### Q24. 如何向非技术管理者解释收益？

不是“删除了几万行代码”而是减少两套流程的维护、配置错误、无效发布和云资源开销，保留已验证业务能力。真实用户为0，不适合宣称 customer adoption 或收入提升；可展示实际交付成功、资源减少、预计节省和风险边界。

### Q25. 如果客户已有生产用户，是否仍采用该方案？

不直接照搬。先评估 SLA、RTO/RPO、业务峰值、schema compatibility、data volume、合规和客户可接受 downtime。选择 phased migration/expand-contract/blue-green 等方案需结合风险和成本。实际演练 restore 与 cutover，确保旧应用兼容性与回滚窗口。当前方案是 pre-launch context 的选择。

## 7. 多 Agent 协作与行为面试

### Q26. 如何管理多个 Agent，避免它们互相覆盖？

先明确 Owner/Lead/executor，准确 branch baseline、独立 worktree、frozen seams、共享契约、任务授权、验收和归档。Backend/Frontend/Cost 分工，出现 Main Harness 更新和同期 Cost 提交后 refresh refs、semantic merge、保留证据，最后统一 Integration Agent 和单一 PR。实际仅 README integration conflict；不要把这说成所有开发期间从未发生冲突。

### Q27. 请讲一次你与执行 Agent 意见不同的情况。

Agent 报告 C 已完成，但 review 发现 destructive migration 后仍有 unconditional rollback、backup 仅非空文本、frontend-only 可绕过 preflight。不是要求无止境重构，而是以具体代码和失败路径提出 bounded correction。另一次 Cost 合并导致 preferences_deadline 和证据回退，Lead 依据 Owner 已有决策恢复。展示如何用证据而非偏好解决分歧。

### Q28. 这个项目最大的教训是什么？

应用测试成功不等于可发布，真实环境边界应成为可执行契约。初期多次 closeout 增加协调成本；应更早从实际 ECS/CLI 形状建立 fixture，验证镜像实际入口，使用阶段 checkpoint。不要隐藏三次失败；复盘能展示真实问题定位、风险控制与持续改进。

## 8. 可用于简历的英文表达（根据真实个人贡献调整）

- Led an AI-assisted full-stack modernization of a collaborative travel-planning application, retiring 13 legacy API routes and consolidating governance, database migrations, and the PydanticAI chat runtime while preserving authorization and concurrency safeguards.
- Coordinated a production PostgreSQL schema migration and ECS Fargate deployment with immutable image provenance, advisory locking, schema-aware recovery, and post-release verification; diagnosed three release-orchestration failures and strengthened CI image contracts and failure observability.
- Conducted an evidence-driven AWS cost optimization initiative, removing verified unused database and container-registry resources while retaining recovery dependencies; projected recurring savings of 18–20% ($15–16.50/month).
- Designed and evaluated a governed AI workflow using scoped tool execution, deterministic constraints, and human confirmation, with 8/8 deterministic evaluation cases and three bounded live-provider smoke scenarios passing.

这些句子适合作为面试证据素材，而不是替代个人对实现细节的理解；若使用数字，务必按下节口径。

## 9. 数字速记与不能夸大的地方

| 数字 | 口径 |
|---|---|
| 13 routes | Legacy API retired；浏览器无旧调用，不是全部 API |
| 4 tables / 6 columns | e5 migration 删除旧决策 schema |
| 4,343→2,509 lines | B阶段 main.py，非最终 LOC |
| 1,073 backend / 289 frontend | D1 对应回归报告，不与专项测试重复累计 |
| 6/6 CI / 3/3 release | 实际 GitHub jobs |
| 8/8 Golden V2 | deterministic FunctionModel |
| 3/3 live AI | 3 assistant scenarios，12 calls +5 generation，共17 provider requests |
| 3.04 / 9.86 / 7.88s | 单次各场景观测，非 P95 |
| ~$0.015–$0.025 | 估算费用，未返回 exact tokens |
| 40s | 实际成功 migration task 耗时，非总 downtime |
| RDS 2→1 / snapshots 7→1 / ECR 316→18 | C4 当时 inventory；release 后新增 snapshot/images |
| $82.63 baseline / ~$15–16.50 savings | 实际基线 / 预计每月节省，不是已实现账单 |

明确不要宣称：生产双用户 DOM sync 已全验；完整 RDS restore 已演练；绝对无隐私漏洞；所有未来模型调用均受同一实际 cost；线上已产生用户 adoption；CI 首次即成功；所有代码均独立手工实现。

## 10. 推荐复习路线

第一轮（理解）：能不看资料画逻辑架构、解释为什么简化、讲清 DB 与 AI 的保护边界。第二轮（技术深挖）：逐个复习 Q5–Q10、Q12–Q17、Q18–Q22，打开对应源码与 PR。第三轮（面试表达）：练一分钟介绍、三分钟 incident STAR、两分钟 FinOps、AI evaluation 及 multi-agent coordination。第四轮（反问与迁移能力）：解释如果有真实用户、更高流量、更严格 SLA，会如何调整架构和验证；明确哪些是未来设计，而不是已实现功能。

最终源码与证据入口：[v0.4.0 source](https://github.com/shnnzdx/Cadensy/tree/v0.4.0)、[PR #88](https://github.com/shnnzdx/Cadensy/pull/88)、[PR #91](https://github.com/shnnzdx/Cadensy/pull/91)、[Release run](https://github.com/shnnzdx/Cadensy/actions/runs/48707561767)、[README](README.md)。
