# 01｜为什么重构、怎么选，以及怎么知道该停止

## 约束与目标

Cadensy 是个人维护、尚无真实用户的 pre-launch AI 协作旅行项目。用户希望在逐步学习 Agent、语言、框架、系统设计的同时，从已有方案提炼精华并逐渐提升，而不是照搬企业级流程。每个架构阶段必须同时回答 **为什么做、谁是 owner、接口在哪里、如何安全切换、能删什么、测试能证明什么**。

## 决策方法（架构深度而非文件长度）

1. **Audit**：先确认活跃调用链、竞争 owner、实际缺口和可复现证据，不能仅因为一个文件很长就拆分。
2. **Candidate ranking**：按 correctness、安全性、变更成本、可删除重复代码、未来维护收益排序，选一个最高价值问题。
3. **Focused grilling**：盘问边界用例、权限/状态冲突、上下游调用者和故障路径，不轻易接受表面提取 helper。
4. **Interface freeze**：确定 public API、核心数据/异常、不变量、与相邻模块的清晰边界；冻结后除有证据不要中途漂移。
5. **Migration plan**：characterization → 独立 seam → 按 caller/feature 分组切换 → 覆盖迁移 → 删除旧路径 → deletion/depth closeout。
6. **阶段 Gate**：报告修改范围、实际变更、刻意不变的行为、测试精确结果、已知旧失败与新 regression 的区分。
7. **Deletion test**：如果新增 adapter 只是薄转发、旧 workflow 仍在，那不算完成；如果删除一个新模块迫使上层承担本不属于它的复杂性，则说明保留有价值。
8. **Re-audit / stop**：候选完成后重新评估；允许得出“没有值得继续做的候选”。

### 评价 seam 的问题

- 这个模块是否拥有一个完整且稳定的问题，而非把原逻辑切碎？
- 如果未来变化，是否只需要改一个地方？
- 这套设计在测试中是否真正覆盖不变量，还是只在 README 宣称？
- 是否保留现有产品行为而清楚标记**刻意**安全行为改变？
- 是否有 deletion payoff（去掉旧 endpoint、旧 helper、旧知识、第二套 fallback）？

## 顺序和结论

| 顺序 | 候选/阶段 | 主要问题 | 最终决定 |
| --- | --- | --- | --- |
| 1 | Frontend C1 | 多处重复回答“用户应去哪” | Navigation policy/route 分离，完成 |
| 2 | Frontend C2 | token/header/technical trip 与 session lifecycle 分散 | Session runtime 唯一 owner，完成 |
| 3 | Frontend C3 | FinalApp 的 Plan UI 交互和 AI drawer 纠缠 | 单一 PlanFeature + 两个 hook，完成 |
| 4 | Backend C4 | `/plans/generate` 与 `/generate-draft` 两套生成 workflow | 唯一 generator + day-level planner，完成 |
| 5 | Backend C5 | 公共 trip 数据、跨 trip 资源读写、ignored path | `TripScope` 统一 trust boundary，完成 |
| 6 | Backend re-audit | `main.py` DTO/commit/error mapping 集中 | 维护债存在，但 **Candidate 6 不值得现在做** |
| 7 | Test baseline P1 | cp1252 编码与 DEMO 常量 collection 阻断 | UTF-8 + constants，完成 |
| 8 | Test baseline P2 | stale `archived_at`、test DB 误删风险 | seed 修复 + test-only guard，完成 |

## 明确停止的范围

- 不因为 `api/main.py` 很长就拆成许多薄 router/application/presenter 层。
- 不把 generic trip access 与 organizer、voting、proposal 等 feature policy 混在一个万能 `AuthorizationService`。
- 不保留已过时的 whole-trip mock/catalog fallback 作为 canonical 路径的第二种 owner。
- 不为了让 Windows 测试绿，把中文 fixture 改成 ASCII。
- Frontend preview 偶发 `EEXIST`/`EBUSY` 是单独的工具债，不和 backend baseline 混改。

## 未来何时再评估架构

出现重复 DTO/privacy/status 漂移 bug；第二套 API surface 必须复用相同 read model；transaction commit 边界发生真实一致性错误；正式发起 typed DTO/controller contract initiative；新功能再次出现竞争 workflow owner 或 trip trust-boundary 绕过。否则优先推进产品体验与 AI 能力。
