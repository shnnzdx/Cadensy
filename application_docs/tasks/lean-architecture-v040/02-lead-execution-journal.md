# 02 — Lead 执行日志、协调过程与复盘（Execution Journal）

> 本文记录 ChatGPT 作为 Backend Engineering Lead & Technical Coordinator 的实际可观察贡献：方案、任务分解、接口契约、审核、纠错、授权和验收。执行 Agent 负责实际代码、测试和 AWS 操作；Owner 决定产品方向与高风险操作。不是私人思维记录，也不是所有 Agent 聊天逐字转录。技术方案见 [01](01-architecture-decisions.md)，原始执行证据见 [README](README.md)。

## 1. 组织模型与任务设计

Owner 选择 Direct-lead Mode（不启用 Grok 多 Agent DD）。ChatGPT 阅读 backend-agent、grok-multi-agent-orchestration、github-evidence-harness skills，基于仓库 AGENTS.md 和当前 source 做设计与验收；Codex/Cursor 执行。Owner 保留产品、重大架构、费用、合并、生产和破坏性操作的最后决定权。设计原则：给小项目使用最少有效流程，不为了形式增加审批或反复 audit。

| 角色 | 负责 | 不应混淆 |
|---|---|---|
| Owner | 产品范围、风险接受、历史数据处置、预算、生产授权 | 不是每条测试的执行者 |
| Lead | 审计任务、方案和取舍、prompt、契约、源码/CI 审核、阶段验收、协调冲突、事故诊断 | 不宣称亲自执行 Codex/AWS 测试 |
| Backend Agent | B1–B4、C1–C3、后续集成 | 不覆盖 Frontend/Cost 证据 |
| Frontend Agent | B5 独立分支、UI/API/状态清理、浏览器验证 | 不独立改 backend/shared CI |
| Cost Agent | C4 账单、资源依赖检查、已授权闲置资源清理 | 不修改活跃生产架构 |
| Integration Agent | D1 统一分支、前后端契约和发布收尾，D2–D4 实际交付 | 不因绿 CI 直接宣称真实生产验证 |

任务授权按风险递进：G0 只读；G1 本地实现/验证；G2 commit/push/PR；G3 Main merge；G4 artifacts；G5 生产。Owner 可以一次授权有明确边界的连续阶段。生产授权不取消 fail-closed、保护规则或恢复前置条件。

每份 Lead handoff 应包含：角色和 repo/准确 baseline SHA；先读的规则/源码；任务目标与非目标；必须保留的业务不变量；实际测试与失败退出；文档/证据更新；本轮允许操作；最终交付格式。证据词汇：VERIFIED（独立核验对象）；EXECUTED-PASS/FAIL（实际执行结果）；REPORTED（其他执行者报告、未独立重跑）；NOT RUN（未执行）；UNKNOWN（未知）；DEFERRED（明确延后）。

## 2. 项目执行时间线（关键检查点，不是每条命令）

以下提交与 Run 可在 GitHub 中按 SHA/ID 查询；旧阶段统计均按当时口径，不与最终测试叠加。

| 阶段 | 关键证据 | Lead 行动及决策 |
|---|---|---|
| A：冻结旧版本 | a18b47a，v0.3.5 应用 be949887 | 对比发布源码与后续 docs-only 提交；固定 OLD 与 annotated v0.3.5。第一次尝试更新 OLD 因受保护未成功，后由执行 Agent 完成并核验；不再重写归档。 |
| A：只读审计 | V040-A local report | 要求逐层追踪路由、imports、DDL、触发器、runtime、scheduler、前端调用、CI、AWS inventory；不把 inventory 当账单。识别活跃 seam、无用户可接受单向迁移、成本仅证实闲置后清理。 |
| B：核心实现 | 5c4d506 | 4 个 backend 子任务：历史 migration 解耦、旧决策退役、Pydantic 统一、schema cleanup；B5 单独交前端。初步测试 1,044 pass/2 fail，不能验收全绿。 |
| B/C：Owner 补充决策 | 419101d | 接受历史测试数据处置、只读 Cost Explorer 预算 $0.10、闲置资源清理；检查 preferences_deadline 无功能读取。C4 证据须保留，最终 opt-in 保留作执行闸。 |
| C：Harness 整合 | Main #87 0386394，core b54e8f2 | Main 独立加入 Harness v1，要求安全合入 core、不覆盖 Cost 分支；识别合并曾回退 preferences_deadline 与 Cost 证据。恢复 6 字段删除和完整历史记录。 |
| B5：前端并行 | 6965a37 → 74ea6e7 | 更新任务 baseline 至 b54e8f2；独立 Worktree；281 → 288 tests。批准统一 policy 旧 /conflict redirect；纠正 Conversation CTA，禁止恢复旧业务流程。 |
| C：交付第一版 | 9565e9c | 1,052 pass/1 fail（Windows jq/Bash）、实际 CI Run 48673859779 失败。源码审核发现 cross-schema rollback 等安全缺陷；要求一次收尾，不新增架构阶段。 |
| C：交付收尾 | de2c156，CI 48691572045 | 6/6 jobs green；接受 C 主体，仍保留实际 release 和 cross-layer 检查。结束独立 Backend/Frontend/Cost workstream，合并职责到 Integration Agent。 |
| D1：集成 | f0c3ee6，934bdbd → 771d398 | 以 de2c156 为 base 合入 74ea6e7；仅 README 冲突，语义保留最新 backend/cost + frontend §9。修 reason_code、缺失 item、候选列表、fixture、Golden V2；PR #88 统一提交。 |
| D1：最后收尾 | 02731d8，CI 48698604321 | 修 ECR preview fail-closed、drain/health、提交可重复 E2E runner；明确浏览器 4 项与直接 API 6 项。CI 6/6，D1 结项。 |
| D2：Main & artifact | PR #88 → 13cf4d44，CI 48699718986 | Owner 一次授权 D2–D4（含 $0.50 AI）；保留 Main strict/admin 保护，退役旧 status checks，按需构建 runtime、migration、frontend。 |
| D3：生产故障及恢复 | PR #89 #90 #91；最终 d328344 | 三次 release 失败；Lead 读取真实日志，停止盲重跑，要求先查数据库/服务状态，再按已确认根因修复。第四次成功。详见 [03](03-production-incident-and-cost.md)。 |
| D4：正式结项 | v0.4.0 → d328344，PR #92 → 1013328 | 独立核验 CI、release 3/3、tag、archive merge；接受发布且保留 telemetry、DOM、restore、cost 局限。OLD/v0.3.5 不变。 |

## 3. 关键 review 过程：Lead 具体发现了什么

### 3.1 B 阶段：不接受仅靠报告的「开发完成」

Backend Agent 初次推送 5c4d506。Lead 独立读 migration、membership transaction、chat runtime、scheduler、README、依赖等源码：

* 发现 RuntimeResult.tool_execution_evidence 与旧 service.tool_evidence 字段错用；明确区分是否是 active path，不夸大为所有 AI 都失败。
* build fake runtime 与 readiness 条件不一致；要求测试 APP_ENV=test + MOCK_AI=1 且 fake flag。
* 新 membership helper 需要证明 replay/conflict/expiry/foreign scope、revision/authorization/atomicity 与输出安全；不恢复整套无用 adapter。
* migration 初版仍拒绝已授权的 open rounds/pending proposals；最终保持 explicit flag 同时允许这些 legacy rows，保留 V2 consensus。
* preferences_deadline 的删除曾因并行 merge 被恢复；Lead 重申真实功能无读取且应删除，最终 4 表/6 列。
* 初次 pytest 的 82% 停滞未充分证明解决；isolated realtime 7 pass 不代表同一次全量 green。最终 Linux 全量验证才是闭环。

这体现了从“读执行摘要”到“读实际源码/执行结果”的验收差异。

### 3.2 C 阶段：Release 安全是独立于应用功能的工程问题

在 9565e9c 上发现具体问题：

1. destructive migration 后 unconditional shell rollback + ECS circuit breaker rollback=true 可能恢复旧镜像到新 DB。要求区分 same-schema 与 cross-schema。
2. maintenance/backup 仅非空字符串，没有证明实际资源；要求停止旧 writers、真实 snapshot、advisory lock、数据库 identity。
3. frontend-only job 的 always() 条件可能绕过 preflight；明确依赖 success。
4. 两条 CI 仍引用已删除 PoC test，Golden Dataset runner 失败；统一 official runtime 和 dependency lock，保留 meaningful coverage。
5. keep-* count 检查在新增标签前执行，不能保护新增后全集；要求验证 live/candidate/rollback/migration/OCI dependencies、完整 preview。
6. Task Definition helper 保留旧生产 latch/disable scheduler；要求新 V040 profile 保留实际秘密和安全配置，启用 retention，迁移 profile 与 runtime 分离。

de2c156 green 后仍检查运行契约：数据库名参数缺失、snapshot 时间、ECR rollback/child 集合、frontend 未就绪的维护区间、same-schema compatibility。D1 进一步收尾；02731d8 的 preview fallback 问题解决，但 public mutation access 在两组件之间是否完全阻断需实际运营证据。最终发布报告确认服务部署成功，不应将报告中没有明确验证的维护隔离当作已经完全证明。

### 3.3 Frontend：不是删除 UI 就完成切换

审核 6965a37 时发现旧 Start group decision 按钮实际调用 direct edits；Path.ROUND 仍可代表 schedule conflict。Lead 给出四类行为（普通修改、冲突、受保护 member、受保护 organizer），并要求硬约束由服务端判断。

74ea6e7 收尾后又发现英文文案识别冲突、missing item 默认 canEdit、未知 classification 在 organizer 分支可能可应用、Review alternatives dismiss 候选。与其再开独立前端任务，全部放到 D1 统一契约修复。最终新增机器可读 reason_code，安全 fallback 与可重复 Chicago fixture。这是一个典型的“跨层 contract drift”案例，而不是纯 CSS 文案调整。

### 3.4 Golden Dataset：避免为绿 CI 改写历史

接受 V2 8/8 前要求逐项说明 V1 6/8 mismatch。V1 hash 仍固定；V2 明确允许符合新 runtime 的 clarification 行为，继续检查 privacy、未预期写入、tool provenance。CI 的一次 activation test 失败源于随机 UUID 恰含 "125"，断言应检查 event_metadata 的敏感数值而非把 UUID 片段误判为数据泄露；仍保留 raw token/email 的相关检查。修测试应解释为什么语义更正确，而不是放宽所有隐私检查。

### 3.5 Cost Agent：证据与归档不可相互覆盖

最初预算估算与 Cost Explorer 实际结果不同，以账单为准。Cost Agent 独立证实闲置 RDS 无连接且无依赖才删除；ECR 删除 298 unique digests 与 300 imageIds 的差值来自双 tag 对同 digest，要求 reconcile 计数。保护规则 keep-* 不是永久 pin，交给 release 实现检查。

C4 的 419101d 合并后曾出现 README 旧授权描述、Cost Explorer NOT RUN、偏好截止字段保留等矛盾。Lead 指定保留真实成本记录并纠正当前状态；后端不能把 Cost Agent 的 AWS 执行当自身证据，也不能为“验证”重复花费或删除。最终只有一个 living README，前端 §9 与后端/成本 §1–8 语义合并。

## 4. 测试与验收的分层过程

| 证据层 | 证明什么 | 不能证明什么 |
|---|---|---|
| Static review / harness map | 路径/owner/契约、显式风险 | runtime 和生产行为 |
| Local unit/contract | 确定性规则、数据形状、关键分支 | 全部跨进程/真实云 |
| Disposable PostgreSQL | 迁移、FK、locks、revision、realtime | 生产 catalog 一致或可恢复 |
| Linux CI | 完整 regression、镜像 proof、构建 | 真实 ECS 与 AWS CLI 执行 |
| Local full-stack fake E2E | 浏览器/实际 API+DB/SSE、fake AI flow | 真实模型效果 |
| Production release | 实际 artifact、migration、ECS/ALB | 用户完整 journey 或全部安全场景 |
| Production business/AI smoke | 指定业务场景和真实模型 | 全面性能统计、所有角色/约束、账单 |

历史数字：B 1,044/1,046（split）；C 1,052/1,053 本地（Windows jq），之后 Linux 6 job green；D1 full regression 1,073/1,073、frontend 289/289、Golden 8/8、Harness 4/4 + context 16/16、local E2E browser 4/4 + API 6/6。D1 新 commit 的 runner 仅 syntax-check，未重跑先前浏览器 evidence。最终 release source CI 成功，但不要把 D1 具体 test count 当最终每次 CI 的精确数。

## 5. 我们是如何控制多 Agent 的复杂度

最初独立工作线能并行进行 backend/CI、frontend 和 AWS；精确 baseline SHA、独立 worktree、每个目录所有权减少冲突。实际仍遇到 Main Harness 更新、远端同期提交、文档冲突、API 语义跨层问题。解决方法是及时刷新 GitHub、保留已接受 commit，不使用 force reset；当两方主体完成后停止独立任务，统一 integration branch 和一个 PR。

不依赖 Agent 自报完成；优先远端 SHA、实际 CI Job/Step、失败 raw logs、源码。必要时直接否决“已完成”的部分并给出明确的窄修复 prompt。授权由 Owner 负责，Lead 不自行扩大删除或费用范围。D2–D4 合并授权避免每步都询问，但失败仍然停在安全状态。最终角色贡献区分：Owner 提出并批准改造、约束和风险；ChatGPT Lead 提供设计、审查和任务指令；Agent 实际落地。

## 6. Lead 自身复盘：哪些地方做得不足

1. 初期 B/C 多次传递 prompt、review 和最后 closeout，重复成本偏高。下一次应在 A 先形成更完整的 release contract、live task definition fixture 和可执行验收矩阵。
2. 虽然提前发现 cross-schema rollback、preflight bypass 和 ECR fallback，但未在 D1 CI 中覆盖真实 jq pipeline、生产 ALB-only task definition、migration image 实际入口。结果三次生产失败。这是 Lead 验收标准的缺口，不应归咎于云服务或单一 Agent。
3. 本地 E2E 与生产 smoke runner 反复改字段/headers/route，说明应先从 API schema 和已有 client helper 构造测试、分段执行并保存 checkpoint，避免因测试脚本失败重复生成行程和花费。
4. “所有业务通过”容易混淆 browser、直接 API 与 fake/runtime，故最终把浏览器 Day-2 DOM 漏验、未执行 restore、token usage 缺失、估算成本明确列为限制。
5. CI 和 release workflow 的验证应优先行为测试而不是只检字符串；包括失败后诊断、实际任务退出状态、部分切换状态、维护结束、保护图像和 recovery。对以后生产有用户的系统，先实证完整 maintenance/恢复路径，而不是沿用零用户风险假设。

## 7. 可复用的 Lead 方法（下一次从这里开始）

- 定义产品不变量、业务成功标准及 Owner 风险边界。
- 建立受保护的准确 baseline；先读 source、tests、production metadata，列出活跃依赖、删除和保留清单。
- 将任务按有意义的 seam 拆分，明确合同、非目标、权限、证据与 stop condition。
- 定向测试 → full regression → image proof → fake E2E → production artifact 与实际 smoke，不颠倒顺序。
- 以实际日志定位故障；先确认状态再决定 rollback/forward；不要盲重跑 destructive migration。
- 用单一 task home 保存分阶段证据、失败和纠错；完成后 immutable tag 指向实际 deployed source，文档可以后续合入 Main。
- 用事实复盘，不制造零风险、全覆盖、精确成本或全手工实现的叙事。

下一步复习：先看 [01](01-architecture-decisions.md) 理解设计，再看 [03](03-production-incident-and-cost.md) 学上线故障和成本，最后用 [04](04-interview-study-guide.md) 做双语口述练习。
