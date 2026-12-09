# TripSync / Cadensy AWS 部署会话归档：完整决策、操作、故障与证据（2026-12-09 整理）

> **文档类型：历史会话详尽重建（非逐字原始聊天导出、非实时 AWS 状态证明、非可执行生产 Runbook）**。本档案专门记录一次 ChatGPT ↔ 项目负责人关于 TripSync AWS 从账号/IAM 到 Phase 9 E2E、Phase 10 暂停的对话。每个重大决定、指令、缺陷、数字、路径、审批边界均尽量保留；相关原始代码、长篇 Master Context、每个阶段 plan/result 另有原件，以链接交叉索引而不篡改原件。
>
> **归档目的地**：\`shnnzdx/Cadensy/AWS/archive/\`。**原历史工作仓库**：\`shnnzdx/cap_stone\`；后续内容迁移/承接于 \`shnnzdx/Cadensy\`。
>
> **历史时点与现状必须分开**：本次对话结束时，Human Owner 选择 **Phase 0–9 完成，Phase 10 因无自定义域名/Route 53 hosted zone 而暂停**。此后，Cadensy 仓库记录 **2026-08-15 通过阿里云 DNS 手动完成 \`https://app.cadensy.top\` HTTPS**，2026-11 的 \`AWS/README.md\` 也确认原 Route 53 Phase 10 workflow 已归档、从未执行。不要将“当时的暂停”当成“今天仍然没有 HTTPS”，亦不可拿本档案作为恢复旧 Phase 10 的授权。
>
> **证据标签**：\`USER-REPORTED\` 是用户/Codex 在聊天中的报告；\`REPO-VERIFIED\` 是核对 GitHub 文档/代码；\`RUN-VERIFIED\` 是读取过 Actions run/job/log；\`HISTORICAL PLAN\` 是已讨论但当时未执行的设计。任何上述类别都不能自动等于“2026-12 的实时 AWS 资源已核实”。本档案不包含真实 AWS Secret Access Key、数据库密码、OpenAI key 或完整带密码 DATABASE_URL。

---

## 1. 会话背景和最初的问题

项目初始目标：把 TripSync Capstone monorepo 以可控费用、保留回滚路径和逐关批准的方式部署到 \`us-east-1\`。用户希望先讨论架构、权限、预算与每阶段成本，再逐步让 Codex 准备代码和 GitHub Actions，最后由用户本人确认每次可能计费的 AWS 变更。原架构：

\`\`\`text
shnnzdx/cap_stone
├── frontend/       主前端 Vinext / Next.js 16.x
├── trip/           独立 React + Vite 应用
├── backend/        FastAPI + SQLAlchemy + PostgreSQL
├── AWS/            主上下文与各 Phase plan/result
└── .github/workflows/
\`\`\`

关键集成契约：\`trip/\` 独立构建为 \`trip/dist/\`，再同步至 \`frontend/public/trip-app/\`，主前端 \`/trip\` 以 iframe 嵌入；\`trip\` **不是另一个独立部署单元**。早期 Integration Stage A（路由/嵌入契约）和 Stage B（共享 demo 数据抽取）已做，Stage C（深度 runtime merge）暂时搁置。这里的 Integration Stage 与 AWS Phase 0–10 **不是同一套编号**。

后端已有 \`GET /api/health\` → HTTP 200、\`{"ok":true}\`；未来 ALB 健康检查必须用 \`/api/health\`，不新增重复 \`/health\`。

## 2. Master Context 冻结与准确版本管理

对话先处理 \`TRIPSYNC_AWS_MASTER_CONTEXT(2).md\` 的 v1.1 版，生成 \`TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md\`（当时生成于 \`/mnt/data/TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md\`，后进入项目 AWS 目录）。这是工程运行约束的“冻结”，**不代表当时已部署**。后来主文件在 Cadensy 继续演化，旧的 2026-08-09 冻结版本与新版本需要区分。

当时 final 修订内容逐项包括：

1. **身份目标固定**：Root 是 account owner / recovery，不是三个日常项目管理员的一员；\`ProjectOwnerAdmin\`（Human Admin 1）、Carina、Dixon 各自独立登录，均属于 \`Capstone-Admins\`，通过该 Group 继承相同的 \`AdministratorAccess\`。Root 与 IAM 用户不能声称是“同一身份等级”。
2. 改写 Master §6.4：在建立 IAM 账号前 Owner 可临时用 Root，创建并验证后日常使用 \`ProjectOwnerAdmin\`，Root 只留作特殊账户操作。
3. 新增 §9.2.1 GitHub credential cleanup：\`Main\` environment 是权威 secrets/region 所在；repo-level 的 \`AWS_ACCESS_KEY\`、重复 \`AWS_SECRET_ACCESS_KEY\` 和 \`AWS_REGION\` 是历史重复候选，**先确认无引用才能删除**，不可盲删。
4. 新增 §16.2.1 不允许直接进入 ECS：Fargate public IP 为避免 NAT 的**出站访问**，不准开放 backend 8000 到 \`0.0.0.0/0\` / \`::/0\`；只能 \`Internet -> ALB -> ECS:8000\` 且 backend SG 来源为 ALB SG。
5. Phase 0 provisioning blocker：STS authentication 成功 **不意味着** IAM authorization 足以建 ECS/RDS/ECR；必须审计机器 IAM managed policies、inline policies、permissions boundary、Active access key 和目标最小权限。
6. 身份关系图区分当时 Root + 两个已有 IAM 人员与目标 Root + 三个人类 IAM Admin + 独立机器用户。
7. Public repo hygiene：AWS Account ID、ARN 是运维标识，不是授权 secret；公开副本可以使用 \`<CAPSTONE_AWS_ACCOUNT_ID>\`，绝不写真实 AWS Secret Access Key。
8. 将官方参考资料和一句政策总结固定于文末，要求所有下一轮 Codex sessions 先读 Master Context。

历史账号：AWS Account ID \`448678332746\`、Region \`us-east-1\`；当时 STS 曾返回机器 ARN \`arn:aws:iam::448678332746:user/github-actions-deploy\`。这是历史身份标识，**不保证现在 IAM 策略仍相同**。

## 3. AWS Account / Free Plan / IAM / GitHub 身份模型

### 3.1 账户和 Free Plan 的原始约束

当时选择一个 standalone AWS Free Plan account。明令不创建/加入 AWS Organizations，不启用 organization IAM Identity Center、Control Tower，不未经批准升级计划。这些限制是为防止破坏当时 Free Plan、credits、成本方案；未来如计划已改变需重新核实，不可把 2026-08 政策当作今天有效承诺。

### 3.2 人类 IAM 和 Root 的实际手动指导

用户要求分步骤手动完成 \`ProjectOwnerAdmin + MFA + github-actions-deploy IAM audit + Budget\`。顾问给出的操作为：

\`\`\`text
AWS Console → IAM → Users → Create user
Username: ProjectOwnerAdmin
Enable AWS Management Console access
Add to existing group: Capstone-Admins
IAM → User groups → Capstone-Admins → Permissions
Verify AdministratorAccess
Log out Root → sign in ProjectOwnerAdmin → verify IAM/ECS/RDS Console
\`\`\`

日常人类身份目标：

\`\`\`text
Root                 account-owner/recovery only; MFA; no Root access keys
ProjectOwnerAdmin    Capstone-Admins → AdministratorAccess; MFA
Carina               Capstone-Admins → AdministratorAccess; MFA
Dixon                Capstone-Admins → AdministratorAccess; MFA
\`\`\`

每个 IAM 人员通过 \`IAM → Users → [user] → Security credentials → Assign MFA device\` 单独绑定 passkey/security key 或 authenticator；不共用 MFA；不顺手给只使用 Console 的 \`ProjectOwnerAdmin\` 创建 Access Key。Root 在右上角 Account → Security credentials 核对 MFA 和不存在 Root API key。

Billing 特例：带有 \`AdministratorAccess\` 的 IAM 用户有时仍无法查看 Billing，必须由 Root 到 \`Account → IAM User and Role Access to Billing Information → Edit → Activate IAM Access\` 激活，然后再用 IAM policy 控制访问。

### 3.3 独立的 GitHub machine IAM、身份校验与环境 secrets

机器 IAM user 为 \`github-actions-deploy\`，和三个人类 IAM 管理员分开，使用用户当时明确选择的 **long-lived static AWS key** 而非 OIDC。GitHub Environment：

\`\`\`text
Main:
  Secret AWS_ACCESS_KEY_ID
  Secret AWS_SECRET_ACCESS_KEY
  Variable AWS_REGION=us-east-1
\`\`\`

\`.github/workflows/main.yml\` 原工作流名为 \`AWS Identity Check\`，只 \`workflow_dispatch\`，用 \`permissions: {}\`、\`aws-actions/configure-aws-credentials@v6\` 和 \`aws sts get-caller-identity --output json\` 验证 identity。严禁把其直接改造成 deployment pipeline。所需身份校验：检查存在 secrets 和变量，不输出真实值。

用户手动 IAM Audit 路径：

\`\`\`text
IAM → Users → github-actions-deploy
→ Permissions: groups / attached managed policies / inline policies
→ Permissions boundary: set or not set
→ Security credentials → Access keys → Active
\`\`\`

顾问明确指出：\`aws sts get-caller-identity\` 通过只是 **Authentication**，不是创建 VPC/ECR/ECS/RDS 所需 **Authorization**。也明确要求不要“为方便”直接加 \`AdministratorAccess\`。用户之后在聊天表示以上手动事项全部完成（**USER-REPORTED**）；并没有把完整 machine policy 清单/预算截图发给顾问，因此归档不能声称亲自核对每一条权限。

Codex 曾在 Git 忽略的本地 \`.env\` 读取 key 执行 STS；虽然工作区未跟踪真实 .env，\`.gitignore\` 不足以排除历史泄漏。禁止将完整 key 放在源代码、Docker、GitHub logs、前端 bundle、档案或聊天中。

### 3.4 手动设置 Budget 的具体方案

\`\`\`text
Billing and Cost Management → Budgets → Create budget
Customize (advanced) → Cost budget
Name: TripSync-Monthly-Cost-Guard
Period: Monthly, Recurring, Fixed $20
Measure: Unblended costs（不只看扣掉 credits 后的 net 值）
Alerts:
  Actual 50% = $10
  Actual 80% = $16
  Actual 100% = $20
  Forecasted 100% = predicted over $20
Notify by email only; NO automatic Budget Actions
\`\`\`

\`$20\` 是低阈值预警，不是 AWS 自动断电或账单硬上限。用户报告已配置完成。项目的安全 gate 由此从 Phase 0 向 Phase 1/2 推进，但**没有因此授予无限制创建资源的权限**。

## 4. 最初“多少钱、什么时候可以真正上云”的阶段预算

顾问给出分层成本概念：**资源正常价格** vs **Free Plan credits 抵扣后实际付款**。当时回答：Phase 0 IAM/Budget、Phase 1 本地代码 cloud readiness、Phase 2 GitHub CI 本身都不创建 AWS 资源，AWS 基础设施新增费用 \`$0\`；到 Phase 3 Hosting、Phase 4/6 RDS、Phase 5 ECS/ALB 才开始持续烧 credits。GitHub-hosted Actions 消耗 GitHub runner 配额，不计入 AWS 月费。

最早按较稳定的 backend \`0.5 vCPU/1GiB\` Task + RDS 的预算：

\`\`\`text
Fargate 0.5 vCPU / 1 GiB       ~$18.02/month
Fargate public IPv4            ~$3.65/month
ALB fixed hourly               ~$16.43/month
ALB public IPv4 x2             ~$7.30/month
ECR small storage              ~$0–0.10/month
CloudWatch Logs                ~$0–1/month
RDS small Single-AZ            ~$14–15/month
Overall historical estimate    ~$50–65/month
\`\`\`

后来 Phase 5 *Backend infrastructure first proof* 选择最小 \`0.25 vCPU / 0.5 GiB\`，并**不包含 RDS 和 Frontend ECS**，因此其另一个正确场景的历史成本估算是：

| 资源 | 2026-08 计划预算（730h，未扣 credits） | 备注 |
|---|---:|---|
| Fargate backend 0.25 vCPU/0.5 GiB | ~$9.01/month | desiredCount=1 |
| ALB hourly | ~$16.43/month | LCU 另计 |
| ALB LCU | ~$0–5.84/month | 低流量假设 |
| Public IPv4: 2 ALB + 1 Fargate | ~$10.95/month | 无 NAT 的 public task |
| ECR image storage | ~$0.10–0.50/month | 清理旧 images |
| CloudWatch Logs | ~$0–1/month | 当时 7 天保留 |
| **first-proof total** | **~$37–44/month** | **不含后续 frontend Fargate 和 RDS** |

早期会话讨论过 AWS 初始 \`$100\`、活动最多 \`$200\` credits，Free Plan 最长 6 个月或 credits 先用尽结束等当时政策，**这些只是历史说明**；没有通过此会话查询目前余额。除预算外，仍需对 ALB、两个 Fargate 服务、RDS/storage/backup、Public IPv4、logs、ECR、数据流量、OpenAI token、域名注册/托管单独追踪。不创建 NAT Gateway、WAF、Multi-AZ RDS、provisioned IOPS、未批准的 ECS autoscaling；Free Plan 不是“即使忘记关资源也没成本”。

## 5. Phase 1：Backend Cloud Readiness 具体实施和阻塞

Codex 的第一批代码变更（**USER-REPORTED，并由顾问当时核过相应仓库文件**）：

\`\`\`text
backend/app/api/main.py
backend/.env.example
backend/Dockerfile
backend/.dockerignore
backend/tests/test_api_config.py
AWS/TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md
\`\`\`

细节：

- 用 \`CORS_ORIGINS\` 环境变量替换代码中写死的 localhost CORS，同时保留 \`http://localhost:3000\`、\`http://localhost:5173\` 本地默认。不能提前编入未知 Amplify URL。
- \`backend/.env.example\` 保留并说明 \`DATABASE_URL\`、\`TEST_DATABASE_URL\`、\`OPENAI_API_KEY\`、\`OPENAI_BASE_URL\`、\`OPENAI_MODEL\`、\`MOCK_AI\`、\`SETTLE_TICK_SECONDS\`，补上 \`DISABLE_SCHEDULER\`、\`FRONTEND_BASE_URL\`、\`CORS_ORIGINS\`。
- \`backend/Dockerfile\` 使用 \`python:3.13-slim\`、非 root \`appuser\`，通过 \`uvicorn app.api.main:app --host 0.0.0.0 --port 8000\` 提供服务，no \`--reload\`；保留 \`GET /api/health\`。
- \`backend/.dockerignore\` 排除 \`.env\`、\`.env.*\`、virtualenv、缓存、pytest 文件、\`.git\` 等，防止将本地凭据复制进 image。
- 新增无需 PostgreSQL 的 CORS 解析测试。

首次验证报告：

\`\`\`text
PASS targeted backend config tests
PASS python -m compileall app
PASS git diff --check
PASS no tracked real .env（示例 .env.example 除外）
BLOCKED docker --version：Windows 本机没有 Docker CLI
BLOCKED full backend pytest：
  postgresql+psycopg://localhost/tripsync_test
  fe_sendauth: no password supplied
\`\`\`

顾问确认这两个 blocker 主要是本地环境差异，不应为了本机 Postgres 无密码而修改应用行为，GitHub-hosted Ubuntu runner 已有 Docker，可让 Phase 2 CI 使用 disposable PostgreSQL service container。

**发现并修复的 Dockerfile 设计错误**：第一版 Dockerfile 的 \`ENV\` 曾硬编码 \`DISABLE_SCHEDULER=1\`，意味着生产 ECS 忘记 override 时 scheduler 永远停用。顾问要求仅将 \`PYTHONDONTWRITEBYTECODE=1\`、\`PYTHONUNBUFFERED=1\`、\`PIP_NO_CACHE_DIR=1\` 等保持在镜像中，\`DISABLE_SCHEDULER\` 必须由 CI/runtime/ECS Task Definition 传入。Codex 后续移除了 baked-in scheduler switch。

**数据库安全发现**：\`backend/tests/conftest.py\` 默认 \`TEST_DATABASE_URL=postgresql+psycopg://localhost/tripsync_test\`，fixture 曾执行 \`Base.metadata.drop_all(engine)\` 和 \`Base.metadata.create_all(engine)\`。只允许对一次性测试数据库这么做，绝不能指向 private RDS。原 \`backend/app/db/seed.py\` 也曾包含 destructive reset；后续要建立 guard 和正式版本化 migration（例如 Alembic）。

Phase 1 曾被顾问标记为 \`Implementation complete / Validation pending\`，直到实际 GitHub CI 建好镜像并启动成功才可升格为全通过。

## 6. Phase 2：GitHub Build Validation workflow、报错与修复全过程

最初 Codex prompt 具体要求创建 \`.github/workflows/build-validation.yml\`，不能改 \`.github/workflows/main.yml\`。只允许 \`workflow_dispatch\`，不加 push/pull_request/schedule，不读 AWS credentials、不调用 AWS CLI、不 push ECR、不 deploy ECS/RDS/ALB/Amplify、不修改 IAM。

完整设计：

\`\`\`text
Frontend and Trip Build:
  ubuntu-latest / Node >=22.13 / setup-node Node 22
  trip: npm ci
  frontend: npm ci
  frontend: npm run build:trip-preview
  frontend: npm test
 （如需要，再验证 Vinext build）

Backend Tests:
  Python 3.13
  PostgreSQL 16 service:
    POSTGRES_USER=postgres
    POSTGRES_PASSWORD=postgres   # disposable CI-only，不是生产 secret
    POSTGRES_DB=tripsync_test
    port 5432, pg_isready health
  DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/tripsync_test
  TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/tripsync_test
  DISABLE_SCHEDULER=1, MOCK_AI=1
  python -m pytest -q

Backend Container Health:
  docker build -t tripsync-backend:ci ./backend
  docker run -d ... -p 8000:8000 -e DISABLE_SCHEDULER=1 -e MOCK_AI=1
  retry GET http://127.0.0.1:8000/api/health up to 30 times
  require HTTP 200 and JSON semantics {"ok":true}
  on failure print redacted-safe docker logs, always cleanup
\`\`\`

**关于健康断言的额外 review**：最初 \`curl --fail --silent\` 只验证 HTTP 2xx，不验证 response body。顾问要求在原有 bounded retry loop 上加入 JSON body 的语义校验，避免 \`{"something":"wrong"}\` 却返回 HTTP 200 时 CI 误绿；不要因为 JSON 空格或键序而误报。

Codex 报告本地 \`backend pytest:153 passed,1 warning\`、\`frontend npm test:7 passed\`、\`trip build passed\`，但这和真实 runner green 是不同证据。原 workflow commit \`21bf898 Add AWS phase 2 build validation workflow\`，其后修复 commit \`f9e3a20 Fix backend container validation workflow\`。

**一次确实失败且当时亲自查过 logs 的 GitHub run**：

- URL: https://github.com/shnnzdx/cap_stone/actions/runs/31345413971
- \`head_sha=21bf898429431ab52e961843f905a459d2498bee\`
- \`run_attempt=2\`（旧 commit rerun）
- Jobs: \`Frontend and Trip Build = SUCCESS\`；\`Backend Tests = SUCCESS\`；\`Backend Container Health = FAILURE\`。
- Docker image build SUCCESS；\`docker run\` 返回 container ID；连续 30/30 \`curl\` 健康检查失败，最终 \`docker logs tripsync-backend-ci\` 返回 \`No such container\`。

用户贴出的日志尾部：

\`\`\`text
Waiting for backend container health check, attempt 27/30...
Waiting for backend container health check, attempt 28/30...
Waiting for backend container health check, attempt 29/30...
Waiting for backend container health check, attempt 30/30...
Error: Backend container did not become healthy.
Error response from daemon: No such container: tripsync-backend-ci
Error: Process completed with exit code 1.
\`\`\`

**真正能从日志证实的原因**：旧 \`21bf898\` 使用 \`docker run --rm -d --name tripsync-backend-ci ...\`，容器启动后若迅速退出，\`--rm\` 导致 Docker 自动删除退出容器，致使后续再也无法 \`docker logs\`，故不能从这些日志确定原始 Python/DB startup traceback。正确归因是**诊断日志证据因 --rm 丢失**，不是已经证实 FastAPI health route 写错。

**第二个问题：旧 run 的 \`Re-run failed jobs\` 绑定旧 head SHA**。虽然 \`main\` 已有 \`f9e3a20\` 修复，旧 run attempt 仍执行 \`21bf898\`。顾问明确教导：

\`\`\`text
错误：
GitHub → old failed run → Re-run jobs
→ 旧 head SHA 21bf898，不使用新 main

正确：
GitHub → Actions → Build Validation → Run workflow
→ branch main → Run workflow
→ 创建新 run，使用最新 main（当时 f9e3a20）
\`\`\`

修复版去掉 \`--rm\`，改为：

\`\`\`bash
docker rm -f tripsync-backend-ci >/dev/null 2>&1 || true
docker run -d --name tripsync-backend-ci ...
docker ps -a --filter name=tripsync-backend-ci
# 失败时：
docker logs tripsync-backend-ci
\`\`\`

这样容器退出时留有 \`Exited (1)\` 和 logs；切不可为了“清爽”删除关键诊断证据。此对话后续收到 \`Build Validation: passed\` 报告，但**历史失败 run 31345413971 不应改写为成功**。

## 7. Phase 3：Frontend Hosting Proof，决定不直接上 Amplify

最初候选架构是“主 frontend Amplify、Vite Trip 嵌入、backend Fargate、RDS private”。但实际 \`frontend/\` 使用 Vinext / Next.js 16.x；\`frontend/next.config.ts\` 并无可直接假设的 \`output:export/standalone\`。不得把它当普通 Next 站点，必须先证明 hosting compatibility。

历史 Phase 3 proof 文档 \`AWS/archive/completed-phases/PHASE3_FRONTEND_HOSTING_PROOF.md\` 记录：

\`\`\`text
frontend build -> frontend/dist/client + frontend/dist/server
Embedded Trip -> frontend/dist/client/trip-app/index.html
但 main routes 没有生成普通静态 HTML：
index.html
login/index.html
product/index.html
how-it-works/index.html
trip/index.html
\`\`\`

结论：主前端**不能当纯静态 S3/CloudFront 站点**。讨论三种可能：

- A：证明 Vinext+Next16 兼容的 Amplify SSR adapter/output；
- B：如果产品允许，则改造成真正 static export；
- C：将 SSR runtime 容器化，后续与 backend 同用 ECS/ALB。

后续真实采用 **C：Frontend ECS**，但 \`trip\` 仍内嵌，而非另起一个 ECS/Amplify。最初 Phase 3 本身仅 validation-only，不创建任何 Amplify/S3/CloudFront。原验证命令包括 \`npm run build:trip-preview\`、\`npm run build\`、\`npm run hosting:proof\`。

## 8. Phase 4：Database Readiness 与不可破坏生产数据库规则

历史 Phase 4 文档 \`AWS/archive/completed-phases/PHASE4_DATABASE_READINESS.md\` 记录：

- 真正的未来 DB 候选为 RDS PostgreSQL（保持 PostgreSQL 可移植性）。
- 原 demo seed 会 \`Base.metadata.drop_all(engine)\` / \`Base.metadata.create_all(engine)\` / seed demo rows，只有 disposable local DB 才允许。
- 新增 \`backend/app/db/init_schema.py\`，只用 \`Base.metadata.create_all(engine)\` 对空库起表，不做 drop/delete/seed。
- \`backend/app/db/seed.py\` 的 \`reset_schema()\` 对非本地主机默认拒绝 destructive 操作，除非显式 \`ALLOW_DESTRUCTIVE_SEED=1\`；即使显式覆盖也**不是许可生产清库**。
- \`.github/workflows/database-readiness.yml\` 通过 GitHub Actions disposable PostgreSQL 验证 \`python -m app.db.init_schema\`、\`python -m pytest -q tests/test_db_safety.py\` 和完整 \`pytest\`。
- 真实生产 schema 演进仍需 Alembic 等版本化 migration；\`create_all\` 是首次空库 proof，不是正式 migrations。

因此 \`Database Readiness: passed\` 只代表 code/test gate，**不能推断 RDS 已创建**。RDS 的实际资源属于后来 Phase 6。

## 9. Phase 5：Plan-only 审批、初稿 8.5/10 复核、修订版最终批准

用户拿到 \`AWS Identity Check:passed / Build Validation:passed / Frontend Hosting Proof:passed / Database Readiness:passed\` 的报告，请求是否确认进入 Phase 5 Backend architecture / provisioning plan。顾问**只批准 plan-only**，要求未来 plan 列出资源 inventory、VPC/subnets、ALB routing、ECS task/service、ECR、CloudWatch、SG、execution/task roles、SSM secret flow、RDS 依赖、GitHub Actions 前置条件、CPU/RAM、desiredCount、health、逐资源月费、持续费用、rollback、创建与清理顺序、blockers。严格禁止此时调用 \`aws create/update/delete\`、\`docker push\`、\`terraform apply\`、\`cloudformation deploy\` 或 IAM mutation。

**第一次审查**：用户提供约 364 行 \`PHASE5_BACKEND_DEPLOYMENT_PLAN.md\`；总体架构正确（ECR→Fargate→ALB→health）、\`us-east-1\`、\`awsvpc\`、\`desiredCount=1\`、Fargate public subnet with public IP、RDS private、ALB target type \`ip\`、HTTP port 8000、health matcher 200、\`/api/health\`。顾问给约 **8.5/10**，但**不批准资源创建**，缺六点：

1. 缺精确两 AZ、两 public + 两 private DB subnet、IGW、\`0.0.0.0/0 → IGW\` 路由。
2. Infra first-proof 与需要 RDS/SSM/AI provider 的真实 App 之间的顺序混在一起。
3. \`DISABLE_SCHEDULER=0 or 1\` 未锁死第一次部署策略。
4. 缺 CloudWatch retention、ECR commit-SHA tag 和 lifecycle cleanup。
5. 只有“收费模型”，没有具体每资源数字 Cost Table。
6. Rollback/deletion plan 没真正写，只说以后记录。

**Plan revision 的精确目标**：只修改 MD，保持不创建资源；把第一次部署固定为：

\`\`\`text
GitHub/manual Docker build
→ ECR tripsync-backend
→ ECS Fargate tripsync-backend-service
→ single existing/new ALB path
→ GET /api/health

DISABLE_SCHEDULER=1
MOCK_AI=1
desiredCount=1
cpu=256 (0.25 vCPU)
memory=512 MiB
Fargate public IP enabled
CloudWatch log group /ecs/tripsync-backend, retention 7 days
Image tag = full commit SHA; don't rely only on latest
No NAT Gateway, no WAF, no autoscaling, no RDS yet, no OpenAI secret yet
\`\`\`

具体资源约定：

\`\`\`text
VPC tripsync-vpc
Public A tripsync-public-subnet-a
Public B tripsync-public-subnet-b
Private DB A tripsync-private-db-subnet-a
Private DB B tripsync-private-db-subnet-b
Route table tripsync-public-rt
Private route table tripsync-private-db-rt
Internet gateway tripsync-igw
SG tripsync-alb-sg
SG tripsync-backend-sg
Future SG tripsync-rds-sg
ECR tripsync-backend
ECS cluster tripsync-cluster
ECS service tripsync-backend-service
Task family tripsync-backend
ALB tripsync-backend-alb
Target group tripsync-backend-tg
Execution role tripsync-ecs-execution-role
Task role tripsync-backend-task-role
Logs /ecs/tripsync-backend (7 days)
\`\`\`

ALB SG inbound HTTP 80 initially；backend SG inbound 8000 只允许 ALB SG；ALB target \`HTTP:8000\`、\`/api/health\`、\`200\`。如果 Fargate container exit code 137/memory pressure、启动超时或健康不稳定，再研究 \`cpu=512,memory=1024\`；不用第一次就无限升规格。ECS deployment breaker rollback、\`minimumHealthyPercent=100\`、\`maximumPercent=200\`、60s grace period；保留上一版本 task definition 和 commit-SHA image 才能回退。

**第二次审查**：用户上传扩大至约 639 行的修订版，已补齐拓扑、inventory、成本、回滚、删除顺序、Runtime/Scheduler 决定。顾问给“可以批准”，但批准范围是 **Phase 5 first-proof backend resource creation**，**不是所有 AWS 后续部署的 blanket authorization**。允许创建 VPC/subnets/IGW/routes/SG、ECR/CloudWatch、ECS cluster、最小 execution/task roles、task definition、ALB/TG、单服务和一个 Fargate Task；只证明镜像存在、task running、ALB 转发 /api/health、CloudWatch logs 收到日志。**本次不批准** RDS、DB subnet group、SSM/Secrets Manager、OpenAI 生产秘钥、Amplify、Frontend ECS、GitHub 部署自动化、NAT、WAF、autoscaling、IAM 用户/新 key。

**历史费用**：修订版首次 proof 约 \`$37–44/month\`（详细见前表）。**Rollback**：ECS deployment circuit breaker / 上一次 task definition revision / 上一次 ECR commit SHA；**cleanup order**：先 ECS desiredCount 0、停 Task、删 ECS service，再清 ALB listener/target group/ALB、task definitions/cluster、ECR images/repo、CloudWatch log group、等待 ENI 后删 SG，再 IGW/routes/subnets/VPC；后来 RDS 删除另需 snapshot/保护策略，不可一并粗暴删。

**真实后续证据（REPO-VERIFIED）**：

\`\`\`text
AWS/archive/completed-phases/PHASE5_BACKEND_PROVISION_RESULT.md
2026-08-10
GitHub run: https://github.com/shnnzdx/cap_stone/actions/runs/31349402435
Deployed commit: 9ff14d1fa7f5a4babf4b5a50107287c69fde1d21
ALB: http://tripsync-backend-alb-2124233156.us-east-1.elb.amazonaws.com
/api/health -> {"ok":true}
Runtime: DISABLE_SCHEDULER=1, MOCK_AI=1, desiredCount=1, cpu=256, memory=512 MiB
\`\`\`

这份成功 result 证明当时 first-proof 部署的历史记录，不证明此刻相同 task revision 仍在运行。

## 10. Phase 6：Runtime Secrets Readiness 与真实 RDS/SSM Provision（结果资料）

这里开始的动作不属于上面 Phase 5 first-proof 的初次批准；来自项目后续各独立 workflow 和 archived result：

**Runtime Secrets Readiness**：

\`\`\`text
AWS/archive/completed-phases/PHASE6_RUNTIME_SECRETS_READINESS_RESULT.md
Run: https://github.com/shnnzdx/cap_stone/actions/runs/31349738285
Commit: 9fb73a619b73a311b30459e1a9c8c1936c851889
\`\`\`

当时检查不存在 tracked \`.env\`、没有高置信 secret leakage，文档明确说这个 readiness gate **未创建 SSM/RDS**。

**Runtime provision**：

\`\`\`text
AWS/archive/completed-phases/PHASE6_RUNTIME_PROVISION_RESULT.md
Run: https://github.com/shnnzdx/cap_stone/actions/runs/31350032734
Commit: 3dbc609886eeeaba08b0a1dcaa36c2df96b24275
RDS PostgreSQL instance: tripsync-postgres
RDS DB subnet group: tripsync-private-db-subnet-group
Endpoint: tripsync-postgres.cqv0oqgogc0p.us-east-1.rds.amazonaws.com
SSM SecureString: /tripsync/backend/prod/database-url
ECS Execution Role inline permission: tripsync-read-runtime-parameters
\`\`\`

result 记录 RDS available、ECS one-off schema-init 成功、ECS service 从 SSM \`secrets\` 获得 \`DATABASE_URL\`，ALB health 重新通过。忽略的 \`backend/.env\` 与根 \`.env\` 本地副本同步了 RDS URL，但没有写 Git。此时依然是 \`DISABLE_SCHEDULER=1\`、\`MOCK_AI=1\`，不能说 OpenAI runtime 已接入。

## 11. Phase 7：前后端 URL、CORS、前端 Docker proof

\`AWS/archive/completed-phases/PHASE7_FRONTEND_BACKEND_INTEGRATION_RESULT.md\` 记录：

\`\`\`text
Run: https://github.com/shnnzdx/cap_stone/actions/runs/31352265951
Commit: 59aecdc9c81602bc75f3b660d6f623d4f6bb4f4d
Local frontend/.env.local -> NEXT_PUBLIC_API_BASE_URL
Local trip/.env.local -> VITE_API_BASE_URL
Backend initial FRONTEND_BASE_URL=http://localhost:3000
CORS_ORIGINS=http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173
DEV_ALLOW_MEMBERSHIP_HEADER=0
\`\`\`

保留 ECS 的 SSM \`DATABASE_URL\`，scheduler 禁用、mock AI。后续前端 ECS 有公共入口后，\`FRONTEND_BASE_URL\` / \`CORS_ORIGINS\` 再修改为 ALB HTTP origin 和 localhost 调试 origin；后续 run \`31354040217\`。

前端容器验证：

\`\`\`text
AWS/archive/completed-phases/PHASE7_FRONTEND_CONTAINER_READINESS_RESULT.md
Run: https://github.com/shnnzdx/cap_stone/actions/runs/31353334323
Commit: f4dc8772ae9b373a21cc2cbd1551c1c9ca85488e
docker build -f frontend/Dockerfile .
npm ci trip/frontend; npm run build:trip-preview; npm run build
docker run -p 3000:3000
GET /login -> success (attempt 2)
GET /trip-app/index.html -> success
\`\`\`

该 readiness workflow **没有**创建前端 ECR/ECS/ALB；它只证明可容器化运行。保留 npm audit warnings 待产品正式发布前排查。

## 12. Phase 8：Frontend ECS 真上线，保留同一个 ALB

\`\`\`text
AWS/archive/completed-phases/PHASE8_FRONTEND_ECS_PROVISION_RESULT.md
Run: https://github.com/shnnzdx/cap_stone/actions/runs/31353851142
Deployed commit: fc8487d04fd2f311ef2d573432c5242509e4b5941ee5e9b
Frontend ECR: tripsync-frontend
Frontend CloudWatch: /ecs/tripsync-frontend
Frontend SG: tripsync-frontend-sg
Target group: tripsync-frontend-tg
Task family: tripsync-frontend
ECS service: tripsync-frontend-service
Reuse cluster: tripsync-cluster
Reuse ALB: tripsync-backend-alb
Reuse execution role: tripsync-ecs-execution-role
\`\`\`

\`\`\`text
ALB routing:
/api/*  -> tripsync-backend-tg -> backend ECS:8000
default -> tripsync-frontend-tg -> frontend ECS:3000

Frontend desiredCount=1, cpu=256, memory=512 MiB
Backend  desiredCount=1, cpu=256, memory=512 MiB
\`\`\`

通过同一 ALB 验证 \`GET /login\` 200、\`GET /trip-app/index.html\` 200、\`GET /api/health\` 返回 \`{"ok":true}\`。因新上线 Frontend Task，实际 24/7 全栈消耗不能再只套用 Phase 5 backend-only 的 \`$37–44/month\`。

## 13. Phase 9：真实 Chromium 公网 E2E 及 iframe 404 修复

\`\`\`text
AWS/archive/completed-phases/PHASE9_PUBLIC_E2E_RESULT.md
Date: 2026-08-10
Run: https://github.com/shnnzdx/cap_stone/actions/runs/31355307955
Screenshot artifact: https://github.com/shnnzdx/cap_stone/actions/runs/31355307955/artifacts/9050425261
Original public URL:
http://tripsync-backend-alb-2124233156.us-east-1.elb.amazonaws.com
\`\`\`

真实浏览器验收覆盖：\`GET /\` 首页渲染、\`GET /login\` 登录 UI、\`GET /trip\` iframe shell、\`GET /trip-app/index.html\` 静态入口、hash \`/#/\` 形式下 Trip 未登录态、\`GET /api/health\`、同源 browser requests。

**实际发现的 Bug**：之前 \`/trip\` iframe 用 \`/trip-app/#/\`，在部署后的 Vinext SSR 路由里落到 frontend 404，而非静态 Trip App。修复为 **\`/trip-app/index.html#/\`** 后成功重新部署；对应 run https://github.com/shnnzdx/cap_stone/actions/runs/31354836829 。这是“HTTP 200 ≠ 浏览器功能正确”的工程教训。

**已知非阻塞 console noise**：\`[vinext] RSC prefetch setup error\`。当时 E2E 因主页面、iframe、backend health 均可用而忽略此噪声，不能理解为错误在源头修复；后续如果 client-side navigation 失败需重新调查。真实用户 auth/login 完整流程、npm audit warnings、CORS localhost 保留、成本缩容与 cleanup 仍是另行处理事项。

## 14. Phase 10：Custom Domain / HTTPS 计划，Route 53 空列表与用户暂停决定

2026-08 Codex 报告 commit \`07a42ae Add HTTPS custom domain workflow\`，文件：

\`\`\`text
.github/workflows/phase10-https-custom-domain.yml
AWS/PHASE10_HTTPS_CUSTOM_DOMAIN_PLAN.md
AWS/TRIPSYNC_AWS_URLS.md
AWS/TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md
\`\`\`

**该时间点只写入 workflow，没有运行它，也没有由此创建 DNS/ACM/ALB 443**。Workflow 要求：

\`\`\`text
domain_name=app.<owned-root-domain>
hosted_zone_id=<existing Route53 public zone ID>
keep_localhost_cors=true|false
\`\`\`

期望将已存在 \`tripsync-backend-alb\` 复用，完成 ACM us-east-1 certificate、DNS validation CNAME、Route 53 A Alias、ALB 443 HTTPS、\`/api/*\` backend TG、default frontend TG、HTTP:80 301→HTTPS、更新 frontend HTTPS API Base URL 和 backend \`FRONTEND_BASE_URL\` / \`CORS_ORIGINS\`，然后检验 \`/login\`、\`/trip-app/index.html\`、\`/api/health\`。绝不创建另一套 ALB/VPC/NAT/RDS/新的 IAM 用户。它涉及 live runtime 改动，准备完毕并不等于获准运行。

用户随后上传了 AWS Console Route 53 \`Hosted zones (0)\` 截图。顾问正确区分：**AWS Route 53 当前账户没有 zone** 不等于用户不拥有任何其他注册商的域名。指导用户先看 \`Route 53 → Domains → Registered domains\`。如果有其他注册商域名，可以保留 registrar、把 DNS 委托 Route 53；如想通过 AWS 买域名需按 TLD 付年费，DNS hosted zone另有月费；也可暂不买域名、继续使用既有 ALB HTTP demo。历史讨论过前 25 个 Route 53 hosted zones 约 \`$0.50/zone/month\`、ACM 普通不可导出且关联 ALB 的 public cert 一般无额外证书费；这些数字只是当时参考价格。

**用户最终直接问**：“所以可以暂时停止到9吗”。顾问明确答：可以，Phase 0–9 已有成功结果；Phase 10 暂时 **PAUSED / OPTIONAL**，因为尚未确定 domain 和 hosted zone，绝不为了完成流程强迫买域名、创建 Hosted Zone 或触发 workflow。原始 ALB HTTP URL 仍可供 Capstone demo。

**随后顾问生成的全量 handoff prompt** 固定以下不可跳过的规则：

\`\`\`text
Current historical stop point:
Phase 0–9 COMPLETE
Phase 10 PAUSED
No domain purchased / selected, Route 53 Hosted Zones: 0
Do NOT create zone, buy domain, run Phase10, request ACM,
edit ALB listeners, redeploy frontend/backend for HTTPS.
A future agent must first read Master Context, URL Index, Phase10 plan,
verify actual cloud state, and get new explicit human approval.
\`\`\`

Handoff prompt 还覆盖三个 IAM admins + Root + Github machine；后端 8000 只 ALB SG；RDS private；单 ALB 双路由；Trip 内嵌；CI tests/seed 安全；费用边界；不在未经允许时改 IAM 或 secrets；新会话先输出 current live state / stop point / drift / required approval，然后 STOP。

## 15. **关键后续事实**：Aliyun 手动完成 HTTPS，不是旧 Route 53 workflow

整理归档时发现 Cadensy 当前 \`AWS/README.md\`、\`AWS/CUSTOM_DOMAIN_HTTPS_RESULT.md\`：

\`\`\`text
Recorded date: 2026-08-15
Public HTTPS app: https://app.cadensy.top
Registrar + DNS provider: Alibaba Cloud / Aliyun
Domain: cadensy.top
Nameservers: dns7.hichina.com / dns8.hichina.com
App DNS CNAME: app.cadensy.top → tripsync-backend-alb-2124233156.us-east-1.elb.amazonaws.com
ACM: app.cadensy.top issued in us-east-1
ALB listener: HTTP 80 and HTTPS 443
HTTPS default -> tripsync-frontend-tg
HTTPS /api/* -> tripsync-backend-tg
Private RDS remains backend ECS only
\`\`\`

这项配置是**后来人工完成**，而不是自动执行旧 Route 53 workflow。GitHub 现把该历史 workflow 放在 \`AWS/archive/workflows/completed-setup/phase10-https-custom-domain.yml\`，\`AWS/archive/workflows/README.md\` 标记 **Never dispatched**；现在不能直接恢复到 \`.github/workflows/\` 或拿来修改 \`app.cadensy.top\`。

另一个有意义的差异：原 workflow **计划** HTTP 80 强制 301 redirect HTTPS，而实际 2026-08-15 \`CUSTOM_DOMAIN_HTTPS_RESULT.md\` 记录 HTTP 80 当时仍默认 forward 到前端，\`http://.../api/health\` 也可用。因此不能写成“301 必然已部署”。

当下 \`AWS/README.md\` 还记录比此会话更晚的 Pydantic Runtime 发布流程、受保护的 \`main\` 部署入口与历史 workflow 归档。旧 Master Context、Phase 5 task definition、Route 53 plan **不能覆写当前 Pydantic runtime/生产设置**。

## 16. 历史操作红线与不同阶段的“完成”定义

| 操作/主体 | 本会话建立的原则 |
|---|---|
| Root | MFA, no Root access key, owner/recovery |
| Human IAM | ProjectOwnerAdmin/Carina/Dixon，独立登录和 MFA，同一 Admin Group |
| GitHub machine | \`github-actions-deploy\`、\`Main\`；STS auth ≠ authorization |
| GitHub Actions | identity check 与 build-only CI 分离；手动 trigger，不自动 deploy |
| Backend app | \`/api/health\`，Port 8000 只能 ALB SG |
| DB | production RDS 不得 \`drop_all\` / demo reset；CI disposable PostgreSQL 可 drop/recreate |
| Scheduler | Phase 5 first proof \`DISABLE_SCHEDULER=1\`，不是永久 image ENV |
| ECR | commit SHA tag，保留 previous working image，生命周期清理 |
| CloudWatch | 当时 \`/ecs/tripsync-backend\`、7-day retention |
| Networking | 省 NAT 的 public-IP task 仅用于 outbound，不直接公网接受 :8000 |
| ALB | 公网双 AZ，\`/api/*\` → backend，default → frontend |
| Deployment rollback | previous task definition、ECR SHA、ECS breaker |
| Cost | Budget 只警告，不强制封顶；ALB/Fargate/IPv4/RDS 为持续成本 |
| Phase 5 approval | 只允许当时 Backend infrastructure first proof，不自动批准后续 RDS/frontend |
| Phase 10 | 结束时暂停；后续 Aliyun 手动完工；Route53 workflow 仅历史原件 |
| Evidence | 本地 PASS ≠ CI green；CI green ≠ live AWS；HTTP health ≠ browser E2E |

## 17. 关键原始文件、提交、Run 和 Screenshot 索引

| 事项 | 证据（归档时的路径或原始链接） |
|---|---|
| Master context | \`AWS/TRIPSYNC_AWS_MASTER_CONTEXT_FINAL.md\` |
| 当前 AWS 运维入口 | \`AWS/README.md\` |
| 当前 URL Index | \`AWS/TRIPSYNC_AWS_URLS.md\` |
| Phase 1 改动 | \`backend/app/api/main.py\`, \`backend/.env.example\`, \`backend/Dockerfile\`, \`backend/.dockerignore\`, \`backend/tests/test_api_config.py\` |
| Phase 2 初始失败 | [run 31345413971](https://github.com/shnnzdx/cap_stone/actions/runs/31345413971), commit \`21bf898\`, rerun attempt 2 |
| Phase 2 debug 修复 | [commit f9e3a20](https://github.com/shnnzdx/cap_stone/commit/f9e3a20ab838684cb8db0428921a94642e428e45) |
| Phase 3 Vinext proof | \`AWS/archive/completed-phases/PHASE3_FRONTEND_HOSTING_PROOF.md\` |
| Phase 4 DB safety | \`AWS/archive/completed-phases/PHASE4_DATABASE_READINESS.md\` |
| Phase 5 double-review plan | \`AWS/archive/completed-phases/PHASE5_BACKEND_DEPLOYMENT_PLAN.md\` |
| Phase 5 backend result | \`AWS/archive/completed-phases/PHASE5_BACKEND_PROVISION_RESULT.md\`; [run 31349402435](https://github.com/shnnzdx/cap_stone/actions/runs/31349402435) |
| Phase 6 readiness | \`AWS/archive/completed-phases/PHASE6_RUNTIME_SECRETS_READINESS_RESULT.md\`; [run 31349738285](https://github.com/shnnzdx/cap_stone/actions/runs/31349738285) |
| Phase 6 RDS/SSM | \`AWS/archive/completed-phases/PHASE6_RUNTIME_PROVISION_RESULT.md\`; [run 31350032734](https://github.com/shnnzdx/cap_stone/actions/runs/31350032734) |
| Phase 7 backend integration | \`AWS/archive/completed-phases/PHASE7_FRONTEND_BACKEND_INTEGRATION_RESULT.md\`; [run 31352265951](https://github.com/shnnzdx/cap_stone/actions/runs/31352265951) |
| Phase 7 frontend container | \`AWS/archive/completed-phases/PHASE7_FRONTEND_CONTAINER_READINESS_RESULT.md\`; [run 31353334323](https://github.com/shnnzdx/cap_stone/actions/runs/31353334323) |
| Phase 8 frontend ECS | \`AWS/archive/completed-phases/PHASE8_FRONTEND_ECS_PROVISION_RESULT.md\`; [run 31353851142](https://github.com/shnnzdx/cap_stone/actions/runs/31353851142) |
| Phase 8 Trip route redeploy | [run 31354836829](https://github.com/shnnzdx/cap_stone/actions/runs/31354836829) |
| Phase 7 post-deploy CORS update | [run 31354040217](https://github.com/shnnzdx/cap_stone/actions/runs/31354040217) |
| Phase 9 Chromium E2E | \`AWS/archive/completed-phases/PHASE9_PUBLIC_E2E_RESULT.md\`; [run 31355307955](https://github.com/shnnzdx/cap_stone/actions/runs/31355307955) |
| Phase 9 screenshot artifact | [artifact 9050425261](https://github.com/shnnzdx/cap_stone/actions/runs/31355307955/artifacts/9050425261)（可能受 artifact 保存期限制） |
| Phase 10 historical preparation | [commit 07a42ae](https://github.com/shnnzdx/cap_stone/commit/07a42ae); \`AWS/PHASE10_HTTPS_CUSTOM_DOMAIN_PLAN.md\` |
| Phase 10 abandoned/archived workflow | \`AWS/archive/workflows/completed-setup/phase10-https-custom-domain.yml\` |
| Later manual HTTPS reality | \`AWS/CUSTOM_DOMAIN_HTTPS_RESULT.md\`, \`https://app.cadensy.top\` |
| Workflow archive overview | \`AWS/archive/workflows/README.md\` |

## 18. 未来回顾和接手的安全方法

先看 **当前** \`AWS/README.md\`、\`AWS/CUSTOM_DOMAIN_HTTPS_RESULT.md\`、\`AWS/TRIPSYNC_AWS_URLS.md\`，再看本历史档案。每次对外汇报都要分清：用户说做完、Codex 写完代码、GitHub workflow 通过、AWS resource 真运行、浏览器 E2E 通过，五者不是同一个完成层次。排障先 pin \`head_sha\`、\`run_id\`、\`run_attempt\` 和运行时日志，不能只看当前 \`main\`。任何需要改 IAM、ACM、ALB、RDS、SSM、ECS、DNS、provider runtime 的动作，都必须重新描述成本/rollback/风险并取得新的 Human Owner 审批。原来的 Phase 5 first-proof 批准和 Phase 10 暂停决定均为历史记录，不构成继续操作授权。

**档案摘要**：本会话真正建立的是 \`Master Context → human IAM & Budget → Backend Docker/CORS → disposable CI → Docker failure forensic debug → Vinext hosting proof → DB safety → Phase 5 双轮设计审查 → 有限上云批准 → RDS/SSM/front ECS 阶段证据 → Chromium E2E 修复 → Phase 10 暂停并交接\` 的可追溯工程链。后来的 Aliyun HTTPS 已完成，与本次会话的停止时点并存；本文件不覆盖生产现状。
