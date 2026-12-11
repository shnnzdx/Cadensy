# 02｜Frontend Candidate 1–3 详细过程

> 范围：`frontend/`, `trip/`, `shared/`。以下是本轮已知的设计和阶段报告的历史整理。以当前源码和 application_docs/architecture/frontend-architecture.md 判断后续实现。

## Candidate 1 — Navigation ownership

### 审计前问题

前端登录、邀请、restore、FinalApp/router、role/trip-state 共同决定“页面去向”，导致 policy 与 URL grammar、UI 文案和技术 trip context 搅在一起。分散判断会在深链接、旧 restored selection、重复 invite、participant direct route 时产生歧义。

### 冻结后的职责

| 模块 | 职责 |
| --- | --- |
| `shared/trip-navigation-policy/index.js` | `resolveDestination`, `describeNavigation`，产品 destination/reachability policy |
| `shared/trip-navigation-route/index.js` | `parseWorkspaceRoute`, `serializeWorkspaceRoute`，`WorkspaceRouteRef <-> path` grammar |
| `trip/src/final/navigation-normalizers.js` | 运行时事实归一化，不决定导航 |
| `trip/src/final/workspace-navigation-model.js` | normalize → policy → serialize 的窄适配 |
| `shared/tripsync-preview-contract.js` | host/embed URL 组合 |
| `FinalApp` | 路由执行、shell、copy/labels，而非重复 policy |

冻结的导航事实：organizer/participant，guest/account，planning/active/archived/unknown；route ref home/create/account/trip/join；invite、return target、restoration、current route intent。

决策优先级：**valid invite > valid return target > valid restored selection > default**，且都经过 reachability gates。Organizer 菜单 plan/chat/updates/preferences/members/invite；participant plan/chat/updates/preferences。Conflict 可达但不放菜单。Participant 直达 members/invite → 同 trip 的 plan；已有 membership 的重复 invite → plan，新加入 → preferences；invalid invite 本身不能强行重定向；fetch failure 不等于没有权限；有权威 facts 时拒绝 stale selection。技术 active trip ≠ UI destination。

### 过程与结果

先用 characterization 锁住当前行为，再抽 policy/route，逐步迁移 callers，最终删除浅重复 `shared/tripsync-domain.js`。最终 `Candidate 1: COMPLETE`。有关的 navigation regression 后续验收记录为 `64 passed`。未做的可选事项：Phase 13 login → 精确子 route structured return intent（UX enhancement）；Phase 14 legacy invite URL backend cleanup（低优先级）。

## Candidate 2 — Session/Auth ownership

### 审计前问题

多个 UI/入口直接知道 `tripsync:authToken`, `tripsync:membershipId`, `tripsync:tripId`, `tripsync:invite:<token>`，自行构造 `Authorization`, `X-Trip-Id`, `X-Membership-Id`；登录、restore、logout、失效后的清理时序不一致。

### 冻结接口

`shared/session-runtime/index.js` 为纯 ESM + JSDoc、SSR/import-safe、不依赖 React/TripAppState、顶层不使用 browser globals。`createSessionRuntime` 返回：

- `restoreTechnicalSession`
- `adoptAccountAuth`
- `adoptTechnicalTripContext`
- `requestIdentityFor`
- `readInviteAdoption`
- `invalidateTechnicalSession`
- `logoutTechnicalSession`

导出 `SESSION_RUNTIME_CODES`。`TechnicalSessionFacts`：`{kind:'none'}`、`{kind:'guest',activeTripId,membershipId}`、`{kind:'account',accountAuth:true,activeTripId:string|null,membershipId:string|null}`。raw bearer 私有，不对 UI 暴露。

Restore 返回 facts + 独立 `restorationHint:{tripId}|null` + persistence warnings。Scopes：`account`、`trip`、`membership-compat`；public request 不向 runtime 索要身份。`requestIdentityFor` 产出可直接应用的 headers 或 `missing-account-auth` / `missing-active-trip-context` / `missing-membership-identity`。

失效仅接收由 HTTP adapter 分类的权威 401，再转 `account-credentials-invalid` / `membership-credentials-invalid`；403/404 **不**触发全局失效。Logout L3 由 session runtime 组织远程 revoke 注入、local clear 顺序（revoke 失败仍本地清除），domain reset/navigation 在外，invite caches 保留。Persistence warning 区分 unavailable/read/write/clear/malformed；内存 adoption 即使落盘失败也可能成立，但当时 login 保持旧产品表现（generic failure）。

### 十阶段历史

1. Characterization；2. Runtime isolated seam；3. login adoption；4. TripAppState restoration；5. identity headers；6. invite/createTrip adoption；7. invalidation；8. logout；9. 删除 raw keys/token knowledge；10. deletion closeout。

关键曾经出现的边界回退：`technicalSessionBootstrap.js` 调 `requestIdentityFor('account')` 后剥离 `Bearer ` 重构 raw token。该写法即使能跑，也破坏 raw token 私有性，因此被修正。Phase 4 曾有过渡性 raw token read，Phase 5 删除。最终 `technicalSessionBootstrap.js` 是 facts→bootstrap adapter；`technicalSessionInvalidation.js` 是 HTTP error/scope→cause adapter；TripAppState 负责 hydration/API domain，C1 负责导航。

Closeout：Candidate 1+2 relevant tests `114/114`，frontend `7/7`，frontend/trip builds passed。`Candidate 2: COMPLETE`。

## Candidate 3 — PlanFeature ownership

### 为什么选 Plan 而不是直接拆 FinalApp

在 FinalApp 中真正相互纠缠的是 Plan canvas 与 map/list selection、`?focus=`、高亮、comments polling/composer、item menu、booking、AssistantDrawer、Cadensy chat、submit outcome/redirect。Workspace shell/route mount 本身仍合理；invite/join、preferences/account/create-trip 不因长度而拆。`PersonalThread` 不在此次 drawer scope。

### 冻结接口

| 单元 | Ownership |
| --- | --- |
| `FinalApp` | `/trip/:tripId/plan` route mount、TripShell/workspace、执行 `PlanFeatureCommand` |
| `PlanFeature` | 唯一 public Plan boundary、页面组合、汇总 interaction/assistant outcome、向上发导航命令 |
| `usePlanInteractionRuntime` | patched days/openDays、selected/highlight、URL focus/scroll、map/list selection、railDay、comments polling/composer、菜单/outside click、booking、drawer open/close |
| `useAssistantChangeRequestFlow` | drawer draft/messages/sending/reset、autofocus/autoscroll、`chatWithTrip` history/error、proposal apply、`submitChange`、outcome mapping、confirm redirect |

Outcome：`notice` → close/refocus item；`round`/`reopen_round` → close/refocus round；`confirm` → 交由 FinalApp 执行 navigation command。TripAppState 保持 API/domain ownership；C1/C2 不变。

### 六阶段

1. Characterization；2. 提取 PlanFeature shell；3. 提取 interaction hook；4. 提取 assistant hook；5. FinalApp route/public boundary cleanup；6. deletion/closeout。FinalApp 最终只需要 PlanFeature import、PlanRoute 和 `handlePlanFeatureCommand`，旧 PlanPage/AssistantDrawer/TripMap/comments/menu/booking/Cadensy orchestration 不再由它拥有。删掉了没有深度价值的 `threadEndRef`，保留深模块。

验收：targeted `126/126`、frontend `7/7`、builds passed。`Candidate 3: COMPLETE`。曾见 `frontend/dist/.openai/drizzle` 生成目录偶发 EEXIST，属独立 build debt。

## 后来视觉重设计应遵守

“长什么样”直接改 UI；“点哪里去哪里/可达性”由 C1；“session/user/token/header/技术 trip”由 C2；“Plan selection/comments/map/drawer AI change flow”由 C3。不要在新视觉组件中重新制造这三个模块的 owner。
