# Cadensy v0.3.5 — Frontend & Cross-functional Engineering Retrospective
# 前端工程与跨团队协调复盘 / 面试深挖档案

**归档日期：2026-12-10（America/Chicago）。v0.3.5 CLOSED。**

本文件保存从需求、设计、技术方案、工程难点、代码审查、跨团队接口协调、真实验收到发布的可提取经验，不是新的任务计划或 QA gate。唯一任务入口仍为 [README](README.md)。与 [Backend & overall coordination retrospective](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md)、[Interview Evidence Bank](INTERVIEW-EVIDENCE-v0.3.5.md) 互补；不覆盖 [November Decision History](DECISION-HISTORY-2026-11-23.md) 和 [Frontend Design Record](FRONTEND-DESIGN-RECORD.md)。

**角色与证据边界：** Human Owner 决定产品、交互、技术方向以及合并/发布授权；Frontend Section（ChatGPT）负责交互讨论、前端工程方案、独立静态 Review、定向修复 prompt、接口交接、CI 核对及验收；Backend Section 负责服务端政策、契约、数据库及后端修复；Cursor/Codex 等 agent 实施代码、运行测试和本地浏览器联调。面试中要如实区分个人决策、协调和 agent/team execution，不宣称个人手写全部实现。A1/A2 复盘来自本次对话与仓库证据；B/C 采用后续仓库实际交付记录，不冒充本对话亲自执行。本文是专题归纳而非逐字聊天转录。VERIFIED = 读取的源码、Commit、CI 等；REPORTED / EXECUTED-PASS = 执行者报告的实际运行证据，未由归档者独立复跑；NOT RUN / UNVERIFIED = 未获相应证据。

## 1. 项目背景：从 AI 决策工具到真实多人协作工作区

Cadensy 是 AI-assisted group travel decision workspace，理念 “AI proposes, rules protect, humans decide”。旧版 Notice、Round、Reopened Round、Confirm 能表达复杂决策，却可能令普通时间/地点修改也依赖 AI 和正式协商。Owner 的 V2 目标：**Edit freely. Approve easily. Sync instantly. Protect consensus.**

不是简单加拖拽或 SSE，而是让交互、业务规则、事务、并发、AI 写入与发布一致。把问题拆为 A1 Direct Editing（普通编辑）、A2 Governed Collaboration（群体认可/权限）、B Realtime（可见性与同步）、C Integration & Release（联合验证与发布）。AI 不拥有写入授权；REST 和 PostgreSQL 是权威。小团队当时没有真实用户，选择复用现有 React/Vite/FastAPI/PG，不为假设规模引入新框架、Redis/WebSocket/CRDT、完整工单系统或重复流程；同时保留授权、原子性、隐私、版本和可靠性。

## 2. 需求分析、交互设计与取舍

### 2.1 Interactive Itinerary Canvas：时间与活动独立

Owner 明确要求：“我们的时间和活动不能绑定在一起，就是我拖拽改变的只是活动或者时间。或者我同时框住时间和地点可以同时绑定拖拽。”

关键是分开视觉/手势与数据模型。Time Block 和 Activity Block 独立 hit-test/selection，底层仍关联同一个 PlanItem；不发明持久化 slot 或第二套 Plan，活动的评论、历史、地点、时长、预订属性跟随真实 identity。

| 用户操作 | 真实语义与方案 |
| --- | --- |
| Activity-only drag | 交换两个活动的 scheduled positions，固定可见时段；一个原子 batch，不能分别提交 |
| Time-only drag | 仅修改该活动 start_hour，不暗改日期/其他活动 |
| Time + Activity combined drag | 组合跨 Day 移动默认保留 clock time，只改 day_date；明确指定新时间时才改 |
| Marquee / Shift multi-select | 临时选择，保留所有实际意图；部分非法则整批拒绝，不能静默过滤 |
| Manual Add / Replace | 新增活动或真正替换地点，而不是交换两个现有活动；明确搜索/表单 |
| Date / Duration | 精确输入和可访问的替代操作 |
| Esc / pointer cancel | 清理临时手势，不发写入 |

旧行程列表不是比例 timeline，不能用任意垂直像素推算时间；明确 15 分钟 snap 与精确输入，不自动顺延无关活动。选择原生 pointer events，不强制引入 DnD 依赖；因此必须认真处理 pointercancel、lost capture、Esc、unmount、overlay、autoscroll、轮询中的冻结上下文。

### 2.2 独立 Day scrolling

Owner 要求“我的滚轮在Day1轮滑的时候只划Day1,然后鼠标在外面的时候才划整个页面”。展开 Day header 留在 body 外，body 自然高度增长至响应式上限（设计候选 60–65dvh）；overflow-y:auto、overscroll-behavior-y:contain，短内容无溢出也不串到外层，必要时局部 wheel fallback，不全局拦截。保留 touch/keyboard 和外层滚动；拖拽时考虑 Day 内边缘、跨 Day 目标、hover-expand、overflow clipping。轮询不重置 scroll/focus。

实际 Headless Chrome 报告：Day 1 scrollTop 0→220，window.scrollY 不变；边界、短内容 containment 有证据。面试可说明仅写 overflow CSS 不足以证明正确体验。

### 2.3 Visible Actions、Meaningful Approval、视觉方向

旧截图观察：过多页面留白、封面/Final Plan 面板挤占首屏、地图偏窄、嵌套卡片和低对比操作。选择 Modern Cartographic Workspace：Airbnb 的旅行亲和力 + Wanderlog 行程/地图关系 + 现代工作区，不复制第三方素材或变成通用 dashboard。

- 去掉 ellipsis/More，直接显示 Discuss、Ask Cadensy、Replace、Remove、合法 Booking、Date/Duration、Add stop；不因去菜单而删除真实能力。
- Approve 用 check-circle + 明确文字，表示认可“当前活动及其时间安排”，不是 social like；部分认可不阻止编辑。Consensus 与 Booked 统一保护视觉、区分真实标签，历史 settled 不伪造 3/4；锁不代表 Organizer 也不能编辑。
- Request change 轻量输入和 Updates 列表，不创建完整工单系统；Offline Summary 非阻塞提醒。
- 稳定布局、克制 motion、跟手与中断反馈，避免常用操作被动画拖慢；键盘、触摸、reduced motion 为设计质量要求，不宣称全部经过独立端到端验收。
- 比较 shadcn/ui、Impeccable、Taste Skill、Emil Skills、GSAP 等。采用 [Impeccable](https://github.com/pbakaus/impeccable) 的 product/Operate audit 思路与 [Emil Skills](https://github.com/emilkowalski/skills) 的 interaction/motion/layout stability 指导，不强制迁移组件框架或加动画库。早期配色、DM Sans/Instrument Serif、65:35 布局均为设计候选，不冒充最终全局 token。
- Owner 将整体视觉升级交给独立 Visual Design Section；本次前端功能只做必要局部样式。设计归档 [PR #75](https://github.com/shnnzdx/Cadensy/pull/75)，详见 [Frontend Design Record](FRONTEND-DESIGN-RECORD.md)。

## 3. Frontend Architecture：为什么选择增量而非重构

Host frontend 与 Trip React/Vite 是不同构建边界；嵌入 /trip 使用 frontend/public/trip-app 产物。源代码改动后必须按项目规则重建 npm run build:trip-preview；不能直接改 bundle 或假设 host GSAP 在 Trip 可用。

| 模块 | 责任 |
| --- | --- |
| [PlanFeature.jsx](../../../trip/src/final/plan-feature/PlanFeature.jsx) | 单一 Plan feature 公共入口、装配、Add Stop/Day |
| [ItineraryCanvas.jsx](../../../trip/src/final/plan-feature/ItineraryCanvas.jsx) | 独立 blocks、预览、可见操作、保护 UI |
| [useItineraryCanvas.js](../../../trip/src/final/plan-feature/useItineraryCanvas.js)、[canvasGestureContract.js](../../../trip/src/final/plan-feature/canvasGestureContract.js) | gesture 生命周期、冻结上下文、命中、取消、候选意图 |
| [usePlanInteractionRuntime.js](../../../trip/src/final/plan-feature/usePlanInteractionRuntime.js) | Day 展开、selection/focus、comments/history、map/drawer 协调 |
| [directEditContract.js](../../../trip/src/final/plan-feature/directEditContract.js) | typed ops、时间/坐标校验、版本、幂等、终态与恢复 helpers |
| [TripAppState.jsx](../../../trip/src/final/TripAppState.jsx) | 权威 Current Plan、mutation coordination、pending write、请求顺序、polling/realtime |
| [TripMap.jsx](../../../trip/src/final/TripMap.jsx) | Leaflet marker/geometry、选择；不每次刷新都 refit |
| [ActivityApprovalControl.jsx](../../../trip/src/final/plan-feature/ActivityApprovalControl.jsx)、[a2CollaborationContract.js](../../../trip/src/final/plan-feature/a2CollaborationContract.js) | A2 认可/契约/局部状态 |
| [RequestChangeComposer.jsx](../../../trip/src/final/plan-feature/RequestChangeComposer.jsx)、[OrganizerChangeRequests.jsx](../../../trip/src/final/plan-feature/OrganizerChangeRequests.jsx) | 成员请求与角色化 Updates 列表 |
| [OfflineChangeSummaryBanner.jsx](../../../trip/src/final/plan-feature/OfflineChangeSummaryBanner.jsx) | 可见 summary、确认精确 through |
| [useAssistantChangeRequestFlow.js](../../../trip/src/final/plan-feature/useAssistantChangeRequestFlow.js) | 建议、review/apply、恢复结果，复用 mutation coordinator |
| [realtimeTripEvents.js](../../../trip/src/final/realtimeTripEvents.js) | B fetch-stream client |
| [FinalApp.jsx](../../../trip/src/final/FinalApp.jsx)、[session-runtime](../../../shared/session-runtime/)、[trip-navigation-policy](../../../shared/trip-navigation-policy/) | 页面装配及既有身份/导航规则；不重复实现 token/header/storage/role routing |

原则：本地 preview 是用户意图，不是共享已提交状态；服务端掌管授权、hard constraints、保护、majority、事务；前端依据真实权限显示操作，仍不能替代后端验证。保留既有组件和状态 ownership，不因代码文件大或加新功能就重写全部架构。

## 4. A1 Direct Editing：最难的不是拖拽，而是正确性

### 4.1 写入生命周期与三个版本

GET /api/trips/{trip_id}/plans/current 是权威读；POST /api/plans/{plan_id}/direct-edits 和 POST /api/plans/{plan_id}/items 为条件写入，使用 Idempotency-Key + X-Expected-Plan-Revision。

例如用户在 revision 7 开始拖拽：冻结 trip/plan/revision/source items/selection；pointer move 仅 preview；drop 生成完整 typed operations 与一个 logical key；服务端校验最终候选 schedule 和规则并原子提交。并发写不允许盲目把旧意图 rebase 到新 revision。

| 真实事实 | 客户端行为 |
| --- | --- |
| Preview / Cancel | 不发写；恢复原位置 |
| Unknown outcome | timeout 可能发生在 commit 之后；保留相同 key、payload、revision、identity，只恢复原请求 |
| Definitive rejection | 不显示 saved；终结旧 attempt；stale 保留 ops Review/Reapply；其他错误调整后新提交 |
| Confirmed ACK + GET failed | 已确认写入；只 Refresh itinerary，不再次 POST |
| Committed/replayed + applied snapshot | 使用权威 snapshot，显示真实成功 |
| Ignored/discarded | 旧工作区/无效结果，不污染当前 UI |

plan_revision = 条件写入并发控制；item_content_version = 活动认可有效版本；itinerary_revision = Option C Final Plan Approval。ACK high-water 与 applied revision 分开；replay 低版本 ACK 不回退新状态。相同 plan_revision 的较新合法 GET 仍可能含新 approval count（A2），所以必须结合 request sequence 和 identity，不能单纯以 revision 相等丢弃。

### 4.2 A1 F01–F13：实际 Review 发现、原因和修复

第一版 PR #77 虽已有 Canvas，审查仍发现异常路径。编号对应本次实际静态 Review 和后续定向任务；完成证据见 [README](README.md)。

| ID | 如何发现 / 风险 | 最小修复 |
| --- | --- | --- |
| F01 | pointercancel 绑定 onUp，取消可能触发提交 | 分离 cancel 和 drop；lostpointercapture/Esc/unmount 清理；验证 zero POST |
| F02 | 拖拽时 poll 改源活动，drop 可能默默使用新 revision | 冻结 source/selection/revision/context；变更需 Review 或取消；Trip switch 隔离 |
| F03 | ACK 提升 applied revision，GET 失败却仍是旧数据 | 独立 acknowledged revision/applied snapshot；待同步限制新写，refresh-only |
| F04 | Manual Add/Replace 只留 key，却重新读取 revision 或重建 payload | 冻结完整 attempt；同 key 同请求；不能覆盖未解决写 |
| F05 | group shift 过滤非法项后部分提交 | 全有或全无；max 20 operations，不静默拆批 |
| F06 | 新 Replace popover 漏传已知 price_per_person | 统一 replacementPatch；未知价格不猜 0；元数据由 backend 处理 |
| F07 | Day date 从首项推断，空 Day 无法成为目标 | 真实 server day_date 独立存在；空 Day 可编辑 |
| F08 | time-only 可能改 day_date | time-only 仅 start_hour，组合跨天保留 clock |
| F09 | helper tests 无法证明真实滚动/跨天拖拽/切 Trip | Chrome + Vite + actual Backend + PG，记录 preview、POST、GET、UI |
| F10 | refresh-only 调用未暴露的 refreshPlan，无效按钮 | 暴露真实 refresh，失败保留恢复，成功 GET 清除，不重发 POST |
| F11 | Review 实际 dismiss 原 ops；GET 失败也允许 Reapply | Review 保留意图，Discard 才清除，成功 latest GET + 明确 Confirm |
| F12 | 未知写入分散在弹层和 Canvas；关闭丢失或被新入口覆盖 | TripAppState pendingA1Write 保留原 key/revision/payload/identity；跨入口阻止覆盖 |
| F13 | 切 Trip/Plan 只取消手势；旧 conflict/ACK 仍污染新 plan | 清选择、恢复、弹层和 ACK floor；新 Plan rev1 不被旧 rev15 阻断 |

两项深入收尾：
- Terminal retry：全局 retry definitive rejection 清中央 pending，但 local attempt 未 done，会永久阻塞新编辑，stale ops 丢失。统一 applyWriteResult 处理正常提交与重试结果；终结匹配 attempt，stale 恢复 Review，其他业务拒绝可调整再提交。Add/Replace 同样恢复可用。
- Reviewed revision：Review 到 Confirm 之间 poll 可能前进。记录 reviewedRevision；变化则重新 Review/安全拒绝，不能 Confirm 时偷偷读最新 revision。新意图新 key，unknown retry 原 key。

面试核心：网络失败不是事务失败、ACK 不是 UI 已同步、用户确认不是授权未来版本。不要用一个 boolean success 解释所有状态。

### 4.3 跨团队 API 修正：Manual Add / Empty Day / Replacement

初版 Manual Add 要 after_item_id/before_item_id 相邻且有 30 分钟空档，无法支持首位、末位、空 Day。前端先完成独立 correctness，再集中向后端交接，避免猜字段、造邻居或绕过保护。

最终 POST /items body 为 title、day_date、start_hour、duration_min（默认 30）；旧邻居字段移除（继续发送 422）。GET 返回日期窗口内空 Day 的 day_date/items:[]，不从第一条活动推断；同一 Add dialog 和 addPlanItem 支持四种位置。初始时间只作可编辑建议，后端最终校验。

新地点缺失事实时，后端 material replacement 清理 stale price、coords、photoUrl、local_title、source 等；前端只渲染权威值。未知价格不等于 Free，null coords 不等于 [0,0]，普通 schedule edit 保留地点事实。统一 replacementPatch 已知价格不遗漏。真实边界：Number('') 会得到 0，空时间不能变成午夜，明确 00:00/numeric 0 合法。

**联调暴露真实后端缺陷：** 删除后 POST /api/trips/{id}/constraints 返回 500。静态定位 backend/app/domain/preferences/service.py 的 scan_conflicts() 读取历史 removed PlanItem，Settledness enum 不包含 removed。Frontend Section 提供可复现证据和因果路径，Backend [676df2f](https://github.com/shnnzdx/Cadensy/commit/676df2f5d71daf24af64ea338c0c814c3deee1d1) 排除 removed 并补 create/update/all-removed 的 PG HTTP 回归；不在前端私自修后端。

### 4.4 A1 验收证据与真实限制

- [#76 Backend](https://github.com/shnnzdx/Cadensy/pull/76)、[#77 Frontend](https://github.com/shnnzdx/Cadensy/pull/77)。Review checkpoints：2f3870b → 09dac41 → 628540d → 03a182b（recovery closure）→ 77312bf（joint adapter）→ c4d5490（final closure）。Backend e914fec 完成合同，676df2f 后最终同步；A1 已合并 main f559e95cc05f9741bd1ed1782d8ed22be65075b9。
- 前端完整 tests 241→244→246→247 为不同阶段；第一轮 focused 34 为 agent 报告。不是相加后的测试总数。
- Joint browser/API 54/54、final closure 16/16 为执行记录。Cafe stop 组合拖入空 Day 3，preview 11:45，POST 只有 day_date=2026-08-17，clock 11.75 保留；不是 date-control substitute。
- 最初 map 0→0 marker count 不能证明移除，要求有正向前置条件。Millennium Park 有实际可见 marker，替换未知地点后 coords:null，9→8 markers，活动保留、map 未 pan 到旧坐标。
- [Backend CI 48413590085](https://github.com/shnnzdx/Cadensy/actions/runs/48413590085) 1508 passed；[joint 48418220492](https://github.com/shnnzdx/Cadensy/actions/runs/48418220492)；[closure 48421154811](https://github.com/shnnzdx/Cadensy/actions/runs/48421154811) 247 frontend/1508 backend、7/7；[constraint 48423089074](https://github.com/shnnzdx/Cadensy/actions/runs/48423089074)、[combined 48424413287](https://github.com/shnnzdx/Cadensy/actions/runs/48424413287)。
- 非阻塞限制：Manual Add in-flight 短暂 retry helper；底层 canonicalHour 显式 null 的防御性边界为后续维护项。未独立证明全部 touch/keyboard 或真实用户体验。

## 5. A2：Meaningful Approval、权限、修改请求、离线和 AI

### 5.1 服务端权威认可与权限

Current Plan 返回 item_content_version、approval.count/eligible_member_count/threshold/approved_by_me、protection.protected/reason、permissions.can_edit/can_approve/can_request_change/can_manage_booking、booked。四人 2/4 仍 editable，3/4 形成严格多数；单人不形成 group consensus。退出可能形成持久共识，后续加入/退出不自动解除。UI 不自行算权限。

PUT /api/plan-items/{item_id}/approval body approved:true/false + item_content_version，是 desired state 而非 toggle。未知 retry 保持原 desired/version；stale_item_content_version / approval_locked 读权威状态，不自动 approve 新内容。

Protection 与 actor permission 分离：Organizer 仍可编辑受保护活动，普通成员不能；hard constraints/pending decision 始终生效。Material edit 清该项旧认可并增 content version，普通共识可重新认可；Booked 保留真实保护，普通删除拒绝。只有 Organizer 管理 Booked，取消 Booked 不代表清除 settled，也不改变外部预订。历史 confirmed 不伪造 majority。拖拽时即使 plan_revision 相同也要注意最新权限/approval state，整组操作不能丢弃非法项部分成功。

### 5.2 Request 与 Updates：轻量协作，不重新引入投票

成员在 protected item 通过 POST /api/plan-items/{item_id}/change-requests 发请求；Organizer 在 Updates 查、定位活动、Mark handled。初期 Organizer-only list 导致普通成员不能持久查看进度；前端提出缺口，Backend 扩展同一个 GET /api/trips/{trip_id}/change-requests?status=open|handled：Organizer 全 Trip，Participant/Guest 仅本人。PATCH /api/change-requests/{id} handled:true 仅 Organizer，重复安全。复用列表，不创 ticket app。

Handled 仅表示处理，不是批准，也不写 Plan。POST 未有通用幂等保证，未知结果不盲目自动重发，可通过本人列表核对。成功提交/处理刷新、Open/Handled sequence 和 Trip/member 隔离；不能只 mount 时加载。真实 protected edit notice 由后端 durable 产生，展示活动与安全变更字段，不合成重复通知、不暴露私人约束、不加旧 Object/Vote/Reopen。旧 public objection 410，保留真实历史 pending settlement。

### 5.3 Offline Summary：从 localStorage 猜测到明确 server contract

初期 GET 仅 count/through，无法区分首次进入/返回，临时考虑 local member+trip 标记。前端指出合同不足，后端增加 initialized 与持久 per-member/per-trip last-seen 后移除浏览器推断。

- initialized=false，count=0，through 是最新历史 committed boundary 或 null。Current Plan 真正呈现后建立初始基线，不显示访问前历史为“离开期间”。
- initialized=true，count>0，返回显示轻量摘要；用户确认展示的 through。
- 正常浏览只有权威快照真实呈现后才能静默确认：先 summary GET，再 Current Plan GET；不能用早于 summary 的读证明用户已看到新变动。失败/ignored/不可见/切身份不提前 ack，显式未读 banner 不静默吞掉。
- POST /offline-change-summary/acknowledge 精确透传原始 server through（含 null），不使用 Date.now()，不损失 timestamp 精度。展示 A 后新提交 B，ack A 不吞 B；monotonic，不倒退。
- first-visible-read 只有有效 snapshot 后完成；busy、dismiss、旧响应、重复确认按真实 identity/lifecycle 控制。

这是业务数据语义与 UI 合作，不只是加一个提示框。

### 5.4 AI Apply：建议不代表写权限

旧 Assistant Apply 使用 legacy verdict、written reason、Round/Confirm。V2 冻结新 routine flow，兼容 /changes 采用 Direct Editing 语义；实际前端 Apply 复用 A1 typed POST /direct-edits、revision、idempotency、pending write。用户明确 Apply 才写；review context 捕获 trip/plan/member/revision/item content version。缺失或 stale 要 review，不在 apply 时静默获取 latest；AI 不绕过保护。保留已存在 pending decision settlement 和 Option C，不能全局删除旧 UI。

最难的错误：“pending 消失”也可能是 rejected/discarded；“GET failed”也可能发生在 mutation rejected 后，不能显示 The suggestion was saved。最终共享 lastA1WriteResult + classifyAssistantApplyResult：先判 ignored/discarded、unknown、rejected，只有 committed/replayed + applied snapshot 才 Applied/Updated。Confirmed write + failed/pending GET 则 refresh-only；global retry 与即时 Apply 用同一终态规则。

### 5.5 A2 F01–F08 实际 Review

| ID | 初版缺陷 / 风险 | 最终修复 |
| --- | --- | --- |
| F01 | Approval inflightRef 成功不清；撤回被拦，unknown 无真实 Retry | 完成 attempt 清除、同 desired/version retry、确认 PUT 后 failed GET 只 refresh |
| F02 | localStorage 无法准确首次识别，null through 被拒、正常浏览误报 | server initialized、确实呈现后 ack、精确 through/null、A/B 分开 |
| F03 | Organizer-only list、不持续刷新，旧 Trip/filter 响应可能覆盖 | 同一列表 requester/Organizer，刷新、sequence/identity、unknown create 不自动重发 |
| F04 | AI Apply 每次新 key、缺失上下文 fallback 到 latest，global retry 与 drawer 脱节 | 冻结 reviewed context、共享 A1 attempt，缺失需重新 review |
| F05 | A2 新异步操作只检查 Trip，遗漏 member/plan/late failure；Updates 不及时 | 相关 Trip/Plan/member/item/sequence guard；同 revision 新 approval、真实 Updates refresh |
| F06 | pending 消失判成功；rejected + failed GET 判 saved；ignored refresh 判 applied | terminal result + classifier 统一即时和恢复结果；committed/replayed 且 applied 才成功 |
| F07 | refreshPlanRecovery 返回 ok:false 不一定 throw，却清除 recovery；新动作覆盖 unknown | 检查 ok，保留恢复，禁止覆盖原 desired/version，权威 polling 可协调 |
| F08 | firstVisibleRef 在失败读取后提前完成；busy 不复位；旧闭包 identity | 有效呈现后完成；current identity refs，旧 ack 不清新摘要，busy 正确复位 |

前端 258→268→272→276 tests 为 successive increments。主体架构通过，不重新打开 A1；F01–F05、F06–F08、最终 F06 outcome-order 收尾都是具体 correctness 修复。最初 four-member browser NOT RUN，不能因为单测绿就接受真实 UI。

### 5.6 A2 最终联合证据与 Assistant UI closure

Backend eb3d7c3144706ac10bbfb9b3ddc09b1ddfb1d53b（contract frozen），frontend code fc82bd2a17b8085c9f0f3b84d5b9c74fc9827853，docs f783ee8404faa4c381a5f7af1bc4a602f0aed760。[#79](https://github.com/shnnzdx/Cadensy/pull/79)、[#80](https://github.com/shnnzdx/Cadensy/pull/80)，[backend 48441292299](https://github.com/shnnzdx/Cadensy/actions/runs/48441292299)、[joint 48458659322](https://github.com/shnnzdx/Cadensy/actions/runs/48458659322)、[final 48462007176](https://github.com/shnnzdx/Cadensy/actions/runs/48462007176)。276 frontend/1525 backend、0 failed。docs-only 与 code validated SHA 区分；实际完整 workflow 7 个 jobs，PR 多次触发可显示 14 records。

四人 Vite + uvicorn + disposable PostgreSQL + Chromium 报告：2/4 editable，withdraw 无需 remount，3/4 lock，普通成员拒绝、Organizer Art Institute 90→120 min approval 清零且 content version=2，Cafe 未受影响认可保留；Riverwalk 11→12 后 booked 保留；请求 submit/view/handle/requester privacy；首次访问无 banner；返回 2 changes，ack A 后 B 仍 count=1；真实 group notice（API）；Manual Add 空 Day。Atomic swap 该轮是 API 证据，不冒充浏览器拖拽。详见 [four-member table](README.md#four-member-representative-scenario-2026-12-10-local)。

最后仅补一次真实 Assistant Drawer 调用链：本地 MOCK_AI runtime_available 不代表能生成 Apply-ready patch。用现有 complete_submission seam 存入确定性 Plan Assistant option，只替代 suggestion delivery。实际 Ask Cadensy on Grant Park Walk → Apply change → POST /direct-edits with key + expected revision 2 → real PG commit → GET Current Plan → 4 PM → Updated toast、drawer 关闭。内部 Applied 标签没有观察到。Rejected case：review rev3 后其他操作推进 rev4，Apply 仍发送 3，Navy Pier 保持 2 PM，显示 plan changed，不显示 Applied/Updated/saved。无 written reason、新 Round/Confirm，无付费 LLM 调用，无应用源码改动。

这一验证是 **fixture suggestion + real browser/write/refresh**，不是 live LLM 生成质量。Historical pending-round browser settlement NOT RUN；Keyboard time ArrowUp 未触发 POST；Option C/成员变化等采用已有测试及后续集成证据，不能宣称每个浏览器边界都通过。A2 独立开发停止，最终 Owner 授权后两个 PR 已合并。

## 6. B Realtime：前端如何消费 SSE，不把 event 当数据库

本节来自 [PR #82](https://github.com/shnnzdx/Cadensy/pull/82)、[PR #83](https://github.com/shnnzdx/Cadensy/pull/83) 与 [B joint acceptance](README.md#final-joint-acceptance-2026-12-10)，非本对话亲自运行。

需求只是通知客户端 Trip 变动，而非 CRDT 同时编辑同一文本位置。REST commands/read 保留；PostgreSQL LISTEN/NOTIFY 在 commit 后发粗粒度 invalidation；每 backend process 一条 LISTEN connection/thread，capacity-one dirty queue 合并 burst；rollback silent，无私密 payload、独立 broker 或 durable SSE replay。数据库事实可通过 REST 补读，断线不依赖事件重放。

Frontend：
- GET /api/trips/{trip_id}/events，fetch streaming 支持已有 session-runtime Authorization/X-Trip-Id；不将 bearer 放 URL。标准 EventSource 不方便发送所需自定义 header。一个 active workspace 一个 AbortController stream。
- incremental UTF-8、partial frames、多 event、comments、retry:3000、ready/invalidate/heartbeat/access_revoked；ready/reconnect/invalidate 合并权威 REST refresh。事件不携带权威 itinerary。
- 5s polling 保留 fallback；dirty-during-refresh 不丢失；mounted views 通过 collaborationSeq 更新各自 REST（Plan/Updates/member/comments/preferences/requests/Option C），不全页 remount。
- Trip switch/logout/revocation abort，避免 stale response/reconnect storm；短 DB reauth，非长持有请求 transaction。
- 高频刷新暴露未保存 Preferences 被 reload 覆盖、Trip A 晚到 Trip/current-user/actions GET 污染 Trip B。dirtyPrefFormRef 保留表单与 availability，Trip/member/fetch sequence guard 拦晚到请求；不因自动刷新丢草稿或发新 mutation。

实际双 uvicorn、双 Vite、dual Chromium、disposable PG：Playwright 25/25（执行记录），跨进程 observer SSE+REST 样本 337ms，恢复后 348ms；block stream 后 3943ms polling fallback 且零 invalidate。观察实际 event、process B REST host 及 poll 时机，说明更新不是碰巧轮询。2/4 同 revision count 更新、3/4 lock、Booked、request、Trip switch/logout/quarantine、预算草稿 1875 与 note draft 保留、idle 零 mutation、offline ack 无 invalidation loop。PG track_commit_timestamp 未开启，指标是 **local write-response-to-visible**，非 commit-to-visible/P95/生产 SLA；两条 SSE 与一条 fallback 不代表一般性能提升百分比。

B code 32a2b0585ebd7e5a522ad87397cd01de36cb3f7e，Backend 19ceaa3b8776559cb315901e1943f397b6b4cd7f，[final B CI 48479886893](https://github.com/shnnzdx/Cadensy/actions/runs/48479886893)，frontend 282 tests；后续两个 PR 已合并。ALB idle timeout / RDS headroom 不由本地实验证明。

## 7. 总协调：如何推进多角色交付

### 7.1 Contract-first、分支和 scope

以一个 living README 维护需求、真实 API、边界、结果和限制；Design Record 保存历史决策。前端可在核心 contract 清楚时先做主体和独立 lifecycle fixes，不因后端少量边界任务整体停工；待 Backend Lead 冻结 SHA 后一次性正常 merge。Stacked PR 以实际后端分支为 base，不猜 remote main；不 force-push、不改其他 agent 工作树、不改 backend tests 使 CI 绿。

栈为 #76→#77、#79→#80、#82→#83；#75 设计、#84 release readiness。前端先合入对应 backend branch，再整体进入 main 的方式可减少不兼容中间状态；实际合并由 Owner 授权，不等于 deploy。Frontend / Backend / Visual Design 明确边界。跨角色缺陷集中交接：A1 explicit placement、metadata、legacy CI、removed constraint；A2 requester visibility、initialized、booking/membership/legacy freeze；B 按权威读写契约接入。每次 handoff 写明 accepted SHA、exact endpoint、payload/headers、权限和失败、required tests、scope、stop condition。

### 7.2 CI 失败：先归因，不见红就抢改

A1：Backend a50acaa 与 frontend 03a182b 均 1426 passed / 60 failed / 10 warnings；实际日志提取的 57 个不同失败标识相同，且 frontend diff 未改 backend。不是证明所有 60 个失败根因相同；交 Backend 分析 fixture pollution、legacy assertion/real regression。e914fec 后 1508 passed。证据 [base log](https://github.com/shnnzdx/Cadensy/actions/runs/48387290773/job/148601229150)、[frontend log](https://github.com/shnnzdx/Cadensy/actions/runs/48402495128/job/148655830702)。

A2：旧 106e964 的 1499 passed / 24 failed，与 F01–F05、F06–F08 frontend 实际 24 个失败标识完全一致。旧 /changes contract、frozen /object 410、organizer-only booking 403 与其他 membership/account case 归后端分析。最新 eb3d7c3 1525 全过后等正式 handoff，不频繁 restack；同步后不再将历史 24 failures 当可接受基线。证据 [backend log](https://github.com/shnnzdx/Cadensy/actions/runs/48437800490/job/148781203450)、[frontend log](https://github.com/shnnzdx/Cadensy/actions/runs/48440187150/job/148790848220)。

方法：固定 SHA、比实际 case IDs/diff/log、区别相关性和因果；不删除有效断言/关闭 CI。后端 fixture root cause 与修复见 [backend retrospective](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md)。

### 7.3 Evidence-based Review 与止损

每轮针对 actual code 和 failure paths，给 Cursor 最小 prompt：文件、真实缺陷、预期 invariant、行为测试、ownership、scope、交付证据。A1 F01–F09 → F10–F13 → terminal/review closure；A2 F01–F05 → F06–F08 → outcome ordering 与单次 drawer 补测。反思：尽早覆盖完整 mutation lifecycle/identity/mounted UI 可减少这些迭代，不把历史多轮 Review 变成以后强制流程。

证据层次：静态/纯 helper 不等于浏览器；API 不等于真实 gesture；真实浏览器+API+PG 证明具体路径，deterministic fixture 不等于 live AI；code-containing SHA 的 CI 与 docs-only skip 区别；release workflow success 不等于全部生产 smoke。Marker 0→0 不能证明删除，9→8 有正向前置条件。取消要 zero POST，reject 不显示成功。

Stop condition：真实关键缺陷修复、合同同步、代表性联合验证、测试/CI 完成即停止；不重新全面 QA、不提前进入下一 phase、不重复整体架构研究。未验证项按风险留到 C 或维护。Merge、AWS、spend、production migration、destructive data 由 Owner 授权；协调角色未擅自修改 backend 或部署。

## 8. C 与最终发布证据

[#84](https://github.com/shnnzdx/Cadensy/pull/84) 最终集成与 release readiness；[#85](https://github.com/shnnzdx/Cadensy/pull/85) 归档。当前 main 记录 A0/A1/A2/B/C merged，Owner 确认 v0.3.5 完成。归档时核实 #76/#77/#79/#80/#82/#83/#84/#85 merged 和下列 workflow success，最终应用发布源 be94988705327bffd0ccfe18302bd447700e5b0e；归档 commit 不应替代该 release pin。

- 真实 PG integrated smoke 89 passed，覆盖 direct edits、A2、booking、Option C、realtime；disposable migration c0b2f9e5a6d3 → a2c1e7d9f204 → d4e5f6a7b8c9 保留历史代表性数据。P0-V activation 去重为 synthetic evidence。
- [Main CI 48586140213](https://github.com/shnnzdx/Cadensy/actions/runs/48586140213) 最终 1537 backend / 282 frontend（数量见既有交付档案），7/7。
- [Gate M 48614176328](https://github.com/shnnzdx/Cadensy/actions/runs/48614176328)、[Backend Release 48618192022](https://github.com/shnnzdx/Cadensy/actions/runs/48618192022)、[Frontend Release 48619513560](https://github.com/shnnzdx/Cadensy/actions/runs/48619513560) 同一应用 SHA success。
- Schema/release tool 对齐、RDS restore proof、ECR immutable digest、AWS 操作与初次 backend preflight 503 见 [backend archive](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md)，不冒充本对话亲自操作。
- Exact production post-release smoke、live provider、生产 activation persistence 未取得独立完整证据；未测真实用户业务指标、生产 P95 或实际成本节省。v0.4.0 不在本次归档范围。

## 9. 面试素材提取

根据个人真实参与选择 I defined/coordinated/reviewed 与 we implemented/tested，不将 agent execution 写成个人手写。更广泛的 SA/FDE/SRE/Cloud/Backend 素材见 [Interview Evidence Bank](INTERVIEW-EVIDENCE-v0.3.5.md)。

### 9.1 中文 90 秒介绍

Cadensy 是一个 AI 团体旅行规划与决策系统。这次版本中，我负责产品和交互需求、技术方案及前后端协调，将原本较重的决策流程转变为真正可编辑的多人协作工作区。

在前端，我先确定时间与活动独立拖动，也能组合跨天移动。我们保留 React/Vite 既有架构，通过统一 Direct Editing API 原子修改。最难的不是拖拽本身，而是多人同时编辑、网络超时、轮询期间的状态一致性。我们采用 revision、稳定 idempotency key、冻结操作上下文，并区分未知写入结果和已确认但刷新失败的恢复方式，避免重复修改及虚假成功。

随后实现版本化活动认可、严格多数共识、Organizer 保护编辑、修改请求和离线摘要。AI 只提供建议，真实 Apply 复用人工编辑的权限和事务。实时方面复用 PostgreSQL LISTEN/NOTIFY + SSE，通知客户端刷新权威 REST，不新增消息服务。受控本地双浏览器验证的两个 SSE 样本 337/348 毫秒可见，polling fallback 约 3.9 秒；最终 CI 1537 后端和 282 前端测试通过。这些是工程验证而非真实客户指标。

### 9.2 English 90-second version

Cadensy is an AI-assisted group travel planning workspace. In v0.3.5, I owned product and interaction decisions and coordinated frontend, backend and coding-agent delivery to turn a heavy decision workflow into a governed collaborative editor.

We separated time and activity manipulation while keeping a single authoritative itinerary. An activity swap becomes one atomic operation, rather than two independent writes. The hardest part was not drag-and-drop itself, but preserving user intent across concurrent edits, polling and uncertain network outcomes. We used revision checks, stable idempotency keys and explicit recovery states, distinguishing an unknown write from a confirmed write whose refresh failed.

We then introduced versioned approvals, majority protection, organizer-controlled changes and lightweight change requests. AI suggestions use the same mutation policy as manual edits, so they cannot bypass authorization or constraints. For realtime collaboration, we reused PostgreSQL and SSE to invalidate and re-read REST resources instead of introducing a message broker. In controlled local tests, two SSE-triggered changes became visible in 337 and 348 milliseconds, versus about 3.9 seconds using polling fallback. Final CI passed 1,537 backend and 282 frontend tests. These are controlled engineering results, not production latency guarantees or adoption metrics.

### 9.3 STAR / Behavioral stories

| 面试问题 | Situation / Task | Action（本人决策与团队执行区分） | Result / 证据 |
| --- | --- | --- | --- |
| 最难的技术问题 | 多用户、ACK 丢失、旧 poll、冻结拖拽 | three revisions、stable attempt、atomic batch、unknown retry vs refresh-only vs review/reapply，定向 Review | A1 247 tests，54/54+16/16 local，#77 |
| Tell me about a subtle bug | pointercancel 可误提交，pending 消失误标成功 | 查实际 event binding/terminal branches；取消 zero POST、outcome classifier 先 rejected | F01/A2-F06；stale AI Apply Navy Pier 不变 |
| 如何分析需求和设计方案 | 用户希望独立时间/地点，旧流程重 | 把 intent 转独立 block/atomic swap/组合移动/precise controls，保留业务治理 | 空 Day drag 只改 date，11:45 保留 |
| 如何跨团队解决 API 限制 | 邻居 ID 无法首末空 Day；stale metadata | 集中交接 explicit placement、day_date、unknown/null，Backend 修 contract，Frontend 统一 adapter | 四位置通过、9→8 marker |
| 如何处理需求变化 | requester 无法看状态，first visit 含糊 | 说明真实用户缺口，复用列表与 server initialized；不造 ticket app/localStorage policy | 四人 CR privacy/handled，first visit/through |
| Troubleshooting / failed CI | 删除后 constraint 500；CI 60/24 红 | 查 removed enum，分配正确 owner；比 pinned logs/case IDs/diff，不篡改测试 | 676df2f；A1/A2 joint green |
| 如何验证 AI reliability | local assistant 不能产 Apply patch，新合同可能误报 | fixture 仅 delivery，真实 drawer click、headers、DB commit/GET、stale reject | Grant Park 4 PM / Navy Pier 2 PM；非 live LLM |
| 延迟与成本如何平衡 | 5s polling，多进程、小团队 | REST+SSE+PG、no broker、bounded fanout、fallback，实测跨进程 event/REST | B 25/25；337/348ms vs 3943ms local |
| 如何保护用户已有工作 | SSE reload 覆盖未保存预算/旧 Trip GET 污染 | dirty form guard、identity/sequence、abort，不自动写 | 预算 1875、note draft 保留 |
| How did you lead AI-agent delivery? | 多角色分支/SHA 不同，证据不齐 | one doc、contract-first、scoped prompts、stacked PR、evidence-based review/stop | #76/#77/#79/#80/#82/#83/#84 merged，release success |

### 9.4 高频技术深挖

| Question | Answer points |
| --- | --- |
| Why not just use a DnD library? | 难点是业务 intent、atomicity、取消、权限和 scroll，不是动画。原生方案在现有包足够，未来库可评估，不声称原生总更好。 |
| Why one atomic swap? | 分两次可能临时冲突/部分成功；最终 schedule 整体校验、事务提交。 |
| Revision vs idempotency? | revision 防止旧意图覆盖新状态；key+fingerprint 保证同一逻辑命令重试。不能用最新 revision 重发旧 key。 |
| If response is lost after commit? | unknown 同请求 retry；已确认 ACK 后 failed GET 只刷新。 |
| Why allow equal-revision GET? | 普通 approval count 可能不推进 plan revision；结合 request sequence/identity。 |
| How prevent stale intent? | 捕获 reviewedRevision、item content version、身份；变化重新 review 或安全 409。 |
| Approval vs booking vs final approval? | 分别为当前 item commitment、真实预订事实、整份行程批准，互不冒充。 |
| Membership changes? | server current eligible majority、持久共识；后续成员变化不自动解锁；UI 不算权限。 |
| Why exact server through? | 避免本地时钟/精度误差；ack A 不吞 B；初始化 null 不倒退。 |
| Handled vs approved? | 处理请求不等于采纳、授权或写入行程。 |
| Why SSE not WebSocket/Redis? | 只需 server→client invalidation，REST 写已存在，PG 事务后通知足够；复用设施，无额外 broker。 |
| If stream disconnects? | NOTIFY ephemeral；reconnect/ready 重新读权威 REST，poll fallback；abort 与 identity guards。 |
| Why fetch stream vs EventSource? | 复用自定义身份 header；不用 URL bearer；实现增量 parser/reconnect。 |
| Prove not polling? | 双进程 invalidate、process B REST 与 poll 时机，block stream 对照。不是生产 P95。 |
| Prevent stale map facts? | null != 0，真实 marker 清除，schedule-only 保留 valid metadata。 |
| How do you decide done? | contract、真实代表性 UI/API、focused regressions、code-validated CI、诚实 NOT RUN；Owner 授权后交付。 |

### 9.5 Resume candidate wording

- Designed and coordinated an interactive group-travel itinerary workspace with independent time/activity manipulation, atomic swaps and versioned edit recovery, backed by a single authoritative REST plan and server-enforced constraints.
- Led contract-first integration of item approvals, organizer protection, requester-scoped change requests and AI-assisted editing; resolved stale-intent, retry and asynchronous state-isolation defects through focused review and real multi-member acceptance tests.
- Coordinated authenticated SSE and PostgreSQL LISTEN/NOTIFY with REST revalidation and polling fallback; controlled dual-browser tests observed 337–348 ms write-response-to-visible for two samples versus 3.9 s polling fallback.
- Coordinated stacked backend/frontend PRs, evidence-based regression triage and release validation; final CI passed 1,537 backend and 282 frontend tests.

适合 SA / AI Solutions / FDE / Cloud / Solutions Engineer：强调用户需求→技术方案→边界→交付验证，不只讲使用框架。不要写“个人独立实现所有代码”“生产延迟下降90%”“真实留存提升”“AWS 节省金额”等无证据表述。

## 10. Lessons learned

1. 先定义用户 intent、operation invariant 再选 UI 技术；不在旧整行上直接加拖拽。
2. 尽早画完整 mutation outcome/recovery 表，测试 cancel、reject、unknown、ACK/GET failure、retry terminal、workspace switch，减少后续 Review。
3. 接口设计阶段纳入 first/last/empty、null vs zero、requester visibility、first-visit baseline、角色变化等真实场景。
4. 早做少量真实多成员 mounted UI；helper/API 通过不等于按钮有效；LLM 不可用时用 deterministic delivery fixture 隔离问题，声明未验证 live model。
5. 验证必须有可证明的正向前置条件和负向断言：marker 9→8，取消 zero POST，stale reject not saved。
6. CI failure 先比固定基线 case IDs/diff，再分配 owner；尽早对齐 fixture isolation/migration head/release tools。
7. 实时刷新保护未保存输入与权限，ephemeral invalidation 不承担 durable state；不要为刷新引入第二个权威 store。
8. 控制成本与流程；必要验证之后 stop，不为每个阶段部署，不为假设规模增加复杂基础设施。未来有真实用户后再用数据评估 P95、资源、ALB streaming、backpressure、观测和更复杂协作模型。

## 11. Evidence map

| 用途 | 原始证据 |
| --- | --- |
| 完整任务/合同/交付 | [README](README.md)、[固定 release source](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/application_docs/tasks/governed-realtime-collaboration/README.md) |
| 原始交互与设计 | [FRONTEND-DESIGN-RECORD](FRONTEND-DESIGN-RECORD.md)、[#75](https://github.com/shnnzdx/Cadensy/pull/75) |
| A1 | [#76](https://github.com/shnnzdx/Cadensy/pull/76)、[#77](https://github.com/shnnzdx/Cadensy/pull/77)、[direct edit tests](../../../frontend/tests/direct-edit-contract.test.mjs)、[gesture tests](../../../frontend/tests/canvas-gesture-contract.test.mjs) |
| A2 | [#79](https://github.com/shnnzdx/Cadensy/pull/79)、[#80](https://github.com/shnnzdx/Cadensy/pull/80)、[A2 frontend tests](../../../frontend/tests/a2-collaboration-contract.test.mjs)、[A2 backend tests](../../../backend/tests/test_a2_item_approvals.py) |
| B | [#82](https://github.com/shnnzdx/Cadensy/pull/82)、[#83](https://github.com/shnnzdx/Cadensy/pull/83)、[frontend realtime tests](../../../frontend/tests/realtime-collaboration-contract.test.mjs)、[backend realtime tests](../../../backend/tests/test_realtime_collaboration.py) |
| C / 云 / 总协调 | [#84](https://github.com/shnnzdx/Cadensy/pull/84)、[Backend retrospective](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md) |
| 综合面试 | [Interview Evidence Bank](INTERVIEW-EVIDENCE-v0.3.5.md) |

归档结论：本次保存 A1/A2 前端全程关键决策、F01–F13/A2-F01–F08 与最后收尾的真实工程问题、B/C 实际交付、跨团队协调和面试提取素材。产品已由 Owner 确认完成；没有以归档名义修改应用源码、测试、release pin、生产资源或授权范围。
