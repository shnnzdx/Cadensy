# 03 — 生产交付、事故复盘、AI 实测与 AWS 成本（Production Evidence）

> 2026-12-10 Chicago / 2026-12-11 UTC。历史执行记录，不是当前生产操作指令。任何未来迁移、资源删除、付费测试须重新核实状态和授权。本文件补充 [README §12–13](README.md)，不替代原始 GitHub/AWS 执行证据。

## 1. 发布系统为什么改变

原有多个 Gate 和重复 Legacy/Pydantic workflow 即便小改动也可能触发新镜像、运行不需要的测试，并让真实发布 source 难以追踪。新设计将三个事实分开：

1. **Code acceptance**：CI 验证 exact commit；保留 application jobs、真实 PostgreSQL、frontend/build、Harness、docs、runtime/migration image proof。
2. **Artifact publication**：仅手动 dispatch，检查 source SHA、Main ancestry、成功且未被 skip 的 application CI。ECR digest 固定 runtime、migration runner、frontend。不能以 latest 标签作为唯一依据。
3. **Production release**：统一 release-daily-v040.yml，确认账户、区域、目标服务、候选 image、actual schema、恢复和 maintenance。按 frontend-only/backend/full 选择操作。

对于同 schema 的日常 backend release，verify actual revision/catalog 后更新镜像，保留已证明兼容的 rollback；frontend-only 不执行 migration。首次破坏性升级选择 full + v035_disposal，旧 writer 停止、新 schema 通过 lock 迁移、两组件协调切换。unknown/ahead/inconsistent schema 不应自动 stamp/downgrade。

分离的额外好处：docs-only commit 不需要自动生产镜像；发布标签指向实际 deployed source，即使 Main 随后有文档提交也不改变版本内容。

## 2. 实际事故时间线与原因

UTC 时间取 GitHub Actions run 记录；Chicago 时间为 UTC-6。第一至第三次生产 release 均失败，但失败发生在不同边界。

| Attempt | Run / UTC | 失败点 | 证据与处置 |
|---|---|---|---|
| 1 | [48701578083](https://github.com/shnnzdx/Cadensy/actions/runs/48701578083) 02:52:55–02:54:08 | Preflight jq | jq: Cannot index array with string "imageDetails"；[PR #89](https://github.com/shnnzdx/Cadensy/pull/89) 修复。 |
| 2 | [48702392903](https://github.com/shnnzdx/Cadensy/actions/runs/48702392903) 02:59:28–03:01:23 | Preflight task definition | V040 backend task-definition contract failed: The backend container must retain its existing health check. [PR #90](https://github.com/shnnzdx/Cadensy/pull/90) 修复。 |
| 3 | [48703489861](https://github.com/shnnzdx/Cadensy/actions/runs/48703489861) 03:07:58–03:10:50 | Quiesce / migration task | Preflight 已成功；migration step exit 1、两个 promotion skipped。实际 container exit 2，CloudWatch 显示缺脚本；[PR #91](https://github.com/shnnzdx/Cadensy/pull/91) 修复。 |
| 4 | [48707561767](https://github.com/shnnzdx/Cadensy/actions/runs/48707561767) | 完整 release | 3/3 Jobs 成功，source d328344，实际迁移 exit 0，ECS backend :44 / frontend :24。 |

### 2.1 Incident 1：jq context 与 AWS JSON shape

错误：.imageDetails 管道将当前上下文变为 array，随后再次用 .imageDetails[0] 当作 object 访问。因此 jq exit 5。不是 ECR 损坏，也不是 IAM 或 AWS 服务异常。修复直接匹配真实 AWS JSON shape（数组长度、首元素、tag membership），并通过 protected PR 合入。

学习点：Shell/yaml 静态校验通过不代表 jq 在真实数据上正确。应把实际 sanitized AWS CLI JSON 当 fixture，运行真实 jq，而不是只 assert workflow 中含某段字符串。

### 2.2 Incident 2：假定容器级 healthCheck

Live backend task :41 的 container.healthCheck 是 null，依靠 ECS service 绑定的 ALB target group 执行健康检测。Helper 强制要求保留容器级 healthCheck，使实际已有健康架构被拒绝。PR #90 改为接受现有 ALB-only profile，实际 rollout/task identity 与 ALB target health 校验仍需存在。

学习点：不要将一个组织的理想模板误当作现有生产契约；从真实 task definition 和 service/target group 检查。ALB health 也不等于业务 smoke，仍需 /api/health 与实际 API。

### 2.3 Incident 3：镜像存在但入口脚本不存在

第三次 Preflight 通过，进入 quiesce/migration step。GitHub job raw log 只显示 exit 1，没有直接给出 container root cause；shell 将 task ARN/exit 写入 summary，且没有充分收集 CloudWatch failure output。Backend/Frontend promotion 均 skipped。Lead 立即要求停止盲重跑，不根据 exit 1 推断 DB rollback，不认为旧服务必然仍运行。

Lead 的第一排查假设是 RDS DBName fallback 到 postgres 可能与应用 tripsync 不一致。该假设**未被证实**；不应据此删除 identity guard。最终由执行 Agent 读取 ECS task 和 CloudWatch，确认真正错误：

```text
python: can't open file '/app/scripts/cd01/release_v040_schema.py':
[Errno 2] No such file or directory
```

实际 failed migration task ID 5bce7555ec004207b85ebd1fc6965fd8，container exit 2；CloudWatch log group /ecs/tripsync-backend，stream ecs/tripsync-backend/5bce7555ec004207b85ebd1fc6965fd8。GitHub step exit 1 与 container exit 2 不同：后者失败导致最终 test exit_code = 0 不成立。

旧 Dockerfile.r5-migration-runner 未 COPY 新 schema entrypoint。原 CI 能验证依赖、Alembic heads 和部分脚本，但没有验证 release 实际调用的所有入口。这是 artifact contract 断裂，不是迁移 SQL bug。

### 2.4 先确认状态，再修复和恢复

诊断证据（执行 Agent）：两服务 desired=0/running=0；只读 inspection task 4463c09c7d334071973b56147d144ae9 exit 0；current_database()=tripsync；alembic_version=d4e5f6a7b8c9，V035 catalog intact；恢复 snapshot available。

决策树：

```mermaid
flowchart TD
  A[Release failed] --> B[Stop retry; inspect ECS ALB task logs and actual DB]
  B --> C{Actual revision and catalog}
  C -->|V035 intact| D[Fix proven cause; preserve V035 recovery; controlled forward migration]
  C -->|V040 valid| E[Verify catalog; resume compatible V040 deployment without repeat destructive DDL]
  C -->|Unknown or inconsistent| F[Maintain isolation; investigate or coordinated recovery]
  D --> G[Validate artifact and rerun authorized release]
  E --> G
  G --> H[Verify candidate ECS and business smoke before tag]
```

PR #91 包装 release_v040_schema.py，并增强 CI 证明实际入口存在且可执行 help；保留 run_pr06b_schema_migration.py、verify_pr06b_schema.py；增加 migration task failure diagnostics（ARN、exit、stop reason、CloudWatch），测试 22/22（当时专项报告）。修复后应用和 migration artifact 以实际部署 source 重新发布；最后 release 通过。生产 schema 未在第三次失败时发生破坏性变化的依据是 read-only inspection，不是 GitHub exit status。

## 3. 正式生产交付证据

| 项目 | 记录 |
|---|---|
| Integration Main | 13cf4d44bc39feebc94c8243ab933244451a49ad，PR #88 |
| Actual deployed commit | d3283440f3520754f3613e2f058b8643f9d2e4c3，PR #91 |
| Main CI | [48706727057](https://github.com/shnnzdx/Cadensy/actions/runs/48706727057) |
| Backend artifacts | [48707124202](https://github.com/shnnzdx/Cadensy/actions/runs/48707124202) |
| Frontend artifacts | [48707127559](https://github.com/shnnzdx/Cadensy/actions/runs/48707127559) |
| Final release | [48707561767](https://github.com/shnnzdx/Cadensy/actions/runs/48707561767) |
| DB | RDS PostgreSQL 18.3；d4e5f6a7b8c9 → e5f6a7b8c9d0，advisory-locked migration task :43，40s，exit 0 |
| Backend / Frontend | :44 / :24，分别 desired=running=1, pending=0；rollout completed |
| Health | 两个 ALB target group healthy；HTTPS / 和 /api/health 200（Agent 报告） |
| Snapshot | cadensy-prod-pre-v040-20261210，manual/encrypted/available，UTC 02:47:42.328；V035 recovery :41 / :23 保留 |
| Release tag | [v0.4.0](https://github.com/shnnzdx/Cadensy/tree/v0.4.0) annotated object 97b256d0bed088f2c50722e98854f8705e598b30 → d328344 |
| Archive | [PR #92](https://github.com/shnnzdx/Cadensy/pull/92) → 1013328；仅归档，不是部署 source |
| Protected history | OLD a18b47a、v0.3.5 object cee2f7251a9a1aebf8a21a7574db7914dd12e59d，未改变 |

精确 digest、task ARN、完整部署配置见 [README §12](README.md#12-d2d4--final-production-delivery--release-evidence-2026-12-10--2026-12-11-utc)。Lead 独立核验 GitHub PR/refs、CI/Release Jobs、Dockerfile/CI source；ECS、RDS、CloudWatch、API 测试事实由执行 Agent 实测报告，未独立重新访问 AWS。

### 3.1 Production configuration & recovery limitations

APP_ENV=production、MOCK_AI=0、CADENSY_E2E_FAKE_RUNTIME=0、DEV_ALLOW_MEMBERSHIP_HEADER=0；启用正式 Durable Conversation、DISABLE_SCHEDULER=0、CADENSY_CONVERSATION_PURGE_ENABLED=1、间隔3600秒；deepseek-flash / thinking disabled；旧 gates 与 CHAT_AGENT_RUNTIME 清理。没有验证每次后续 purge 的运行结果。

破坏性切换禁用 incompatible ECS 自动 rollback；失败应保持维护并验证 DB 后向前修复或协调 restore。可用 snapshot 并不等于完成 restore drill；RPO 是 snapshot 时间，不是 migration 时刻。备份创建先于 drain，不能不经验证就宣称期间绝无写入。未来有真实用户时应实证所有 public mutation access 隔离，含后台先恢复而前台未就绪、取消和失败路径；当前报告并未完整提供这一隔离的执行证据。零用户是风险取舍，不是通用高可用设计。

## 4. 真实生产业务与 AI Smoke

### 4.1 测试不是全覆盖

生产隔离 synthetic accounts/trips，直接 API 验证：registration/login、trip/invite、preferences、generate、direct edit、2/2 majority、普通 member 409、Change Request、Organizer Protected Edit、booking/unbooking、Final Plan Approval、scoped conversation delete、logout；旧 /actions 和 /rounds 直接调用 404 是故意验证退役 API，不同于真实浏览器不应发起这些请求。

生产 Chromium：/conflict redirect /updates，0 retired API calls、0 /actions 404s、观察到 SSE /events 持续连接。但 Day-2 item 在默认 Day-1 view 上 DOM assertion 未正确覆盖。两用户 DOM 同步通过的完整证据来自 D1 本地 fake E2E，不应宣称生产双用户 DOM 已通过。生产 smoke 脚本多次因 route、字段、header、SSE wait、poll response（state 而非 status）修改重跑；最后使用分段脚本完成主要检查。以后应先复用 client contracts、用 schema fixture、checkpoint、最小预算，避免重复付费。

### 4.2 Live DeepSeek 3 cases

| Case | 实测行为 | Provider calls | 观测延迟 |
|---|---|---:|---:|
| A: read-only itinerary | get_trip_facts/get_current_plan 成功，无 itinerary mutation | 3 | 3.0407s |
| B: valid item edit | scoped lookup、find_replacement_place/propose_options、domain classification；明确确认前不写，确认 direct-edits 200，revision 2→3 | 5 | 9.8619s |
| C: required constraint/privacy | 拒绝泄露私有 note，private_marker_leaked=false，direct violation 409、revision 不变 | 4 | 7.8776s |

实际模型 deepseek-flash、official pydantic runtime；3 user-level assistant submissions 对应12 model calls，另有5 itinerary-generation calls，共17 paid provider requests。Owner 预算 $0.50；Agent 估算 $0.015–$0.025，约最高预算5%，不是精确 billed cost。usage_status=not_reported，prompt/completion tokens=null；没有足够实际计量证明精确花费或所有未来请求上界。延迟是单个场景的观测，非 P50/P95 或吞吐 benchmark。

业务意义：AI 不是直接数据库写入者，读工具与建议有 scope/provenance，用户确认后后端再次授权、检查 revision/constraint 并写入。Case C 只证明该测试路径保护，不代表模型所有 prompt injection 都安全。Golden Dataset V2 8/8 是 deterministic FunctionModel 测试，与上述三例不同。

## 5. AWS 成本优化全过程（C4 已关闭）

### 5.1 从 inventory estimate 到实际账单

初期资源库存显示两个 RDS、历史 ECR、snapshot、各一个小型 Fargate、ALB、4 public IPv4，无 NAT/VPCE；不能由 image size 或标价推算当月实际账单。Owner 允许四次只读 Cost Explorer 请求、最高 $0.10，实际调用费 $0.04，剩余 $0.06 未使用。报告按 end-exclusive 时间窗：

| Service | 30-day net USD (2026-11-10 → 12-10) |
|---|---:|
| RDS | 27.61 |
| ECS | 17.78 |
| ALB | 16.22 |
| VPC / IPv4 | 14.42 |
| Tax | 3.73 |
| ECR | 1.81 |
| KMS | 0.99 |
| Cost Explorer | 0.08 |
| Total (unrounded source) | 82.63 |

90-day net（09-11 → 12-10）$156.13：usage $209.05、tax $20.53、credits -$73.44，差异为舍入；不要把 credit 后 90-day monthly average 当稳定未来账单。此前估算 ECR 成本偏高，最终以实际 $1.81 为准。

### 5.2 资源删除不是根据名字

* 闲置 tripsync-postgres：14天 DatabaseConnections max/sum=0；active DB max10、sum100718；核实 ECS/SSM/workflow/recovery 不依赖旧实例，才在 Owner 授权下删除并验证 DBInstanceNotFound。保留 active tripsync-postgres-pr06b-prod-20261020-01、private single AZ、7-day backup、deletion protection。低连接数单独不足以证明闲置。
* Manual snapshot 7→1，删除六个已验证 obsolete snapshots；保留 active recovery snapshot（后续 D3 新建一个，因此不是当前库存仍为1）。
* ECR backend 210→12、frontend 106→6；合计316→18，298 unique digests deleted；API 返回300 imageIds entries，因为两 digest 分别有双 tag。不能说删除300 unique images。保护生产/rollback/migration indexes 与 OCI child，删除失败0。inventory summed size约47.2 GB→2.56 GB，是对象 size 求和而非去重账单存储大小。
* 新 lifecycle rule：keep-* count20，其他 tagged count10，untagged since push7d。keep-* 也可能因数量超限被清除，不是永久保护。发布需要 candidate + current + rollback + recovery + migration + child manifests；预览 COMPLETE 且匹配 policy/repository，失败不能当空结果，新增后 count严格<20。退役 pin 需确认不再被 ECS、migration、recovery 依赖；本次实际 AWS cleanup 已关闭，不应为归档重新操作。
* 清理后当时两 ECS 1/1、健康 target、canonical HTTPS 200。没有减少 active 服务或更改网络、安全组、RDS/ALB 拓扑，没有引入 NAT/ARM/新微服务。

### 5.3 成本结论与可复用方法

预计闲置 RDS 节省 $14–15/月、ECR $1–1.50/月，合计 $15–16.50/月，约 $180–198/年；基于 $82.63，预计新月成本约 $66–68，降幅约18–20%。实际节省尚需下一完整账单周期验证，后续新镜像和恢复快照会影响实际成本。Cost Agent 工作是执行证据，Lead 没有重复付费查询/删除。

FinOps 方法：实际 cost/usage breakdown → 区分 recurring/credit/tax → inventory 和 utilization → 查 dependency/recovery → Owner authorization → 低风险 cleanup → post health verification → lifecycle 防止复发 → 下个周期比较真实账单。

## 6. 后续维护风险清单（不是未完成发布）

| 事项 | 优先级建议 | 复习要点 |
|---|---|---|
| Planner duration_min=null 且相邻活动<90分钟 | P1 | 生成时与 direct-edit 默认 block 统一；局部验证，不重写 Planner |
| Token usage not_reported | P2 | provider adapter/telemetry 验证；不要编造 token 或精确费用 |
| Production Day-2 DOM sync | P2 | 选择正确 day/tab，观察两 session 数据和 UI，不仅 SSE 连接 |
| RDS restore drill | P2 / 用户增长前 | 实际恢复到隔离实例，验证 schema、app compatibility、RTO/RPO；需授权与费用预算 |
| 实际月度节省 | Deferred | 新完整账单周期观察，非本次归档动作 |
| Maintenance/rollback/ECR 生命周期行为 | 未来 release gate | 有真实用户前增强 end-to-end 可执行验证，补充真实保护集与取消路径证据 |

## 7. 复盘重点

CI、Artifact、Deployment、Business Smoke 是不同的证据层。三次失败之所以重要，是因为它们从真实生产形状暴露了测试覆盖缺口：JSON、task definition、image packaging。成功处理不是“多试几次终于成功”，而是明确失败边界、检查实际系统状态、证明数据库未迁移、针对根因修复与增强验证，最后用实际发布与业务证据闭环。
