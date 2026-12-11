# 06｜逐阶段验收总账、保留与删除、后续决策

> 所有数据来自当时的本地执行回报。测试计数随 legacy tests 删除/新增而变化，不能把 53→45→39 误读为 regression。部分完整 pytest 失败发生于环境/collection，最终在独立 stabilization 阶段清理。

## Candidate 1–3

| 里程碑 | 回报结果 | 结论 |
| --- | --- | --- |
| C1 导航 policy/route、旧 wrapper deletion | navigation 相关 64 passed（后续回归验证） | COMPLETE |
| C2 session runtime 十阶段 closeout | C1+C2 targeted 114/114；frontend 7/7；builds passed | COMPLETE |
| C3 PlanFeature 六阶段 closeout | targeted 126/126；frontend 7/7；builds passed | COMPLETE |
| C4 P5 对 C1/2/3 回归 | 64 / 50 / 12 passed | 不因 C4 frontend 删除破坏旧 seam |

## Candidate 4

| Phase | 变化摘要 | 报告的 targeted backend 结果 | 状态 |
| --- | --- | --- | --- |
| 1 | 仅 characterization，保留两条当前路径的事实 | 43 passed, 1 warning | PASS |
| 2 | day-level AI adapter、once-repair、rules fallback | 49 passed, 1 warning；planner 11 passed | PASS |
| 3 | mixed/generated_by/used_ai/planner_note API | 52 passed, 1 warning（重建 stale schema 后） | PASS |
| 4 | valuable legacy AI retry/persistence test 迁移 | 53 passed, 1 warning | PASS |
| 5 | 删 frontend `generateDraftPlan` | 53 passed, 1 warning | PASS |
| 6 | 删 legacy HTTP endpoint + 仅该 route tests | 45 passed, 1 warning | PASS |
| 7 | 删 planning service/whole-trip planner code | 39 passed, 1 warning | PASS |
| 8 | 删死 `SCHEMA`/空 package；deletion closeout | 39 passed, 1 warning | COMPLETE |

## Candidate 5

| Phase | 变化摘要 | 报告的结果 | 状态 |
| --- | --- | --- | --- |
| 1 | 不动 runtime，全面安全矩阵 + frontend auth compatibility | targeted 78 passed, 6 failed（已知 paths baseline） | PASS |
| 2 | 独立 `TripScope` + unit tests，无 HTTP 接线 | 临时 SQLite：26 passed + 32 passed, 1 warning；Postgres 因缺密码不可用 | PASS，Phase 3 前恢复 Postgres |
| 3 | explicit `/trips/{trip_id}` routes scoped | Postgres 83 passed, 1 warning | PASS |
| 4 | opaque plan/round/proposal reads scoped | Postgres 89 passed, 1 warning；paths 28/6 | PASS |
| 5 | item/notice mutations scoped、拒绝零副作用 | Postgres 94 passed, 1 warning；paths 28/6 | PASS |
| 6 | round/proposal/organizer/invite scoped，settle 不再 public | Postgres 75 passed, 1 warning；organizer 15 passed；paths 28/6 | PASS |
| 7 | 删 API `_same_trip`、重复直接 trip 比较 | 75 passed；organizer 15；paths 28/6；jobs 4/2；schema 8/1 | PASS |
| 8 | 删 `_round_payload`；最终 all-route audit | 75 passed, 1 warning；organizer 15；engine 22；paths 28/6；trip/preview builds passed | COMPLETE |

注：上表 `paths 28/6` 的六个相同旧失败是 `test_silence_is_never_counted_as_agreement`, `test_settling_twice_changes_nothing`, `test_reopening_with_a_reason_opens_a_high_bar_round`, `test_a_minority_cannot_overturn_a_settled_decision`, `test_a_clear_majority_can_overturn_a_settled_decision`, `test_once_the_round_closes_the_block_is_free_again`，归因 Windows/Postgres cp1252，后来在 stabilization 清零。

## Test Baseline Stabilization

| Phase | 核心行为 | Full pytest | 结论 |
| --- | --- | --- | --- |
| 1 | Postgres server/client UTF-8；DEMO_START/END constants | 222 passed, 2 failed, 1 warning（此时 seed archived_at drift） | PASS，目标达成 |
| 2 | 删 stale `Trip.archived_at`；test DB destructive naming guard | **230 passed, 1 warning** | PASS，后端 baseline green |

## 特别有意义的过程修正

1. **C2 Phase 4/5：** 不允许通过反向剥离 `Authorization: Bearer ...` 来重建 raw token；“可运行”不代表 owner 边界对。
2. **C4 Phase 4：** 不是原封不动迁移旧测试，而是区分有价值 AI 行为与只记录 whole-trip mock/catalog 旧实现的用例。
3. **C4 Phase 6–7：** 先证实无活跃 frontend caller、再删 HTTP endpoint、最后删 domain workflow；防止削减测试覆盖后不知道旧行为已失去谁来验证。
4. **C5 interface correction：** 去掉 comments/updates/actions 专用访问 helper，保持 resource-oriented loaders，而非浅的 per-route wrappers。
5. **C5 explicit 403 语义：** foreign path 无论是否真实存在都 403；否则 403/404 会无意泄漏 namespace 信息。
6. **C5 Phase 1 client check：** 安全收紧前先验证 TripAppState 的 request identity transport，避免“后端更安全但 UI 全坏”。
7. **C5 Phase 2 DB 恢复：** SQLite isolated tests 有临时价值，但影响真实 API/postgres 的迁移必须在受控 PostgreSQL baseline 上验证。
8. **C5 Phase 7：** 不盲删 domain defensive checks；HTTP trust-boundary owner 唯一，不意味着非 HTTP service caller 可不受保护。
9. **Test P1→P2：** UTF-8 自动重建 DB 需要先有 destructive safety guard，否则测试稳定性修复会引入更严重的数据风险。
10. **停止 Candidate 6：** `main.py` response formatting / privacy / transaction / exception mapping 虽然集中，但并不存在已经证明的新双 owner；重构的回归风险大于当前价值。

## 冻结后的最终 ownership map

```text
Frontend UI
  ├─ navigation destination → shared/trip-navigation-policy
  ├─ route/path grammar     → shared/trip-navigation-route
  ├─ technical session     → shared/session-runtime
  ├─ route mount/composition → FinalApp
  ├─ Plan feature          → PlanFeature
  │   ├─ local interaction → usePlanInteractionRuntime
  │   └─ change/drawer AI  → useAssistantChangeRequestFlow
  └─ API/hydration         → TripAppState

Backend HTTP
  ├─ identity: current_membership / domain/auth
  ├─ generic trip resource boundary: domain/access/trip_scope
  ├─ feature-specific policy: domain/{plans,decisions,trips,preferences,chat}
  ├─ initial generation workflow: domain/plans/generator
  │   └─ day AI adapter: agents/planner.plan_day
  └─ HTTP payload/error mapping + commit composition: api/main.py (maintained as-is)
```

## 保留的未来维护债（不等于当前任务未完成）

- Backend `api/main.py` serialization/DTO/read model、exception mapping、per-route `db.commit()` 聚集；除非反复发生 contract drift 或出现第二 API surface，不启动新 architecture candidate。
- Frontend build/preview generated artifact 偶发 Windows `EEXIST`/`EBUSY`；视出现频率评估 retry/backoff，暂不混改。
- 如开发新 product UX：C1 Phase 13 exact return route intent、C1 Phase 14 invite URL legacy cleanup 仍需单独论证。
- 旧手递文档（例如某些交接文件）可能仍描述中间态，不能用来反推当前部署。

## 对将来开发 Agent 的建议

开始新功能时先读当前 `AGENTS.md`、`application_docs/README.md`、当前 architecture contract，以及本归档只用于理解历史**为什么这样决定**。每次真实改动都以 source + targeted tests + repo-wide gate 为准；部署、merge、CI、browser evidence 分别记录，不得互相代替。
