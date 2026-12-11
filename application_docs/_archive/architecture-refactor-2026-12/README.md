# Cadensy 架构审计、整改与测试基线稳定化｜历史归档

**日期：2026-12-11**
**Status: HISTORICAL / ARCHIVED — 不是当前部署或生产环境证明**

本档案整理一次完整的架构工作周期：前端 Candidate 1–3、后端 Candidate 4–5、Backend Test Baseline Stabilization 两阶段，以及最后决定不继续做 Candidate 6 的理由。

## 目录

1. [方法、背景与过程时间线](01-method-timeline.md)
2. [Frontend Candidate 1–3：导航、会话、Plan feature](02-frontend-c1-c3.md)
3. [Backend Candidate 4：行程生成 workflow 统一（Phase 1–8）](03-backend-c4-generation.md)
4. [Backend Candidate 5：Trip-scoped authorization（Phase 1–8）](04-backend-c5-access.md)
5. [Test Baseline Stabilization：UTF-8、seed、DB 安全（Phase 1–2）](05-test-stabilization.md)
6. [验收台账、取舍与未来复查提示](06-gates-decisions.md)

## 一句话总结

- **C1** `shared/trip-navigation-policy` 拥有页面目的地规则，route 模块只编码 URL。
- **C2** `shared/session-runtime` 独占技术 session、raw `tripsync:*` keys、bearer/header、logout/invalidation。
- **C3** `PlanFeature` 是唯一公开 Plan UI feature，interaction 和 assistant change-flow 由各自 hook 管理。
- **C4** `/plans/generate` + `domain/plans/generator.py` 是唯一初始行程生成 workflow；按天 AI planner + 一次修复 + generator rules fallback；删除第二套 `generate-draft`。
- **C5** `current_membership` 识别身份、`TripScope` 校验 trip 归属、feature service 判断业务资格；修复 public reads、cross-trip mutations、ignored trip path。
- **Tests** Windows/PostgreSQL UTF-8、demo seed 和 disposable test DB guard 修复，最终本地报告 `pytest -q`: **230 passed, 1 warning**。

## 来源和证据等级

本文基于此轮对话的需求、Codex 阶段报告和逐阶段验收整理。数字是阶段执行者报告的**本地**结果，归档者未重新执行这些测试；不能据此宣称生产环境已经部署或完成数据库迁移。前端 C1–3 的少量早期逐字消息不完整，本档案保留了已知的接口、修正、阶段顺序与结果，不伪造缺失 transcript。GitHub 上的主干随时可能变化，历史文件路径仅为当时证据。

当前合同以 [`application_docs/README.md`](../../README.md)、[`architecture/frontend-architecture.md`](../../architecture/frontend-architecture.md)、[`architecture/backend-architecture.md`](../../architecture/backend-architecture.md) 和仓库根 `AGENTS.md` 为准。

**保密：** 不包含 `.env` 内容、数据库密码、bearer/invite tokens 或个人用户数据。此历史快照不能替代部署/CI 证明。
