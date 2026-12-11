# 02 — 开发与 Review 全过程（2026-12-11）
历史重建：综合当前会话、原始执行日志、PR 与实际仓库证据。不是逐字 chat export。数字与状态按当时记录，不把后来的成功倒填早期。详见 [PR快照](evidence/github-pr-snapshots.json)、[CI快照](evidence/github-ci-snapshots.json)、[完整原始日志](source-text/)。
## A. 接管
Owner：“现在我的任务基本已经开发完，接下来是交给你，请你给我prompt。请你先阅读我们的…我已经加入了harness”。
Lead 检查 GitHub main d3283440f3520754f3613e2f058b8643f9d2e4c3、PR #85–91、AGENTS、Harness CLI/Feature Map、v0.4.0 Lean Architecture、实际 Plan 源码。发现 v0.4.0 已退休 Round/Proposal/Vote/Objection/Settlement，不能再以 A1 为开发起点；保留 Direct Editing、Activity Approval、Protection、Change Request、SSE、Durable Conversation、Option C。Harness 当时三个 feature：plan.direct-editing、assistant.durable-conversation、delivery.v040-release-contract。没有独立 Canvas browser acceptance。源码已有 dragOverlay、Pointer Event/Capture/cancellation/revision handling，故复用而非重造。首份接管 Prompt 涵盖 baseline、冻结边界、设计规范、三阶段实施、测试与授权；详细重建见 [Prompt 归档](03-codex-instructions-reconstructed.md)。后续实际开发基线已推进至 b97cbc3（PR #94 Harness consolidation），无需重做接管。
## B. Increment 01 — PR #95
### B1. 首次实现
分支 codex/frontend-experience-upgrade，基线 origin/main b97cbc3。Commit 5152fc4 feat(plan): upgrade workspace canvas experience，amend fe37d2a948f086d5b8ae43ad1efd965d0346aa08。
Owner 报告：Final Approval 在地图下方、64:36 布局、全景 Cover；专用 handle-only drag，保留文本选择与表单；lift/placeholder/combined/drop feedback 改善；桌面 icon toolbar、focus/hover labels、mobile labels 与 Approval；嵌入 /trip 重新构建。主要 PlanFeature.jsx:875、ItineraryCanvas.jsx:203、canvasGestureContract.js:20、V2 README:666。Harness validate、77 定向契约、10 preview integration、Trip/Frontend build PASS。PostgreSQL localhost:5432；tripsync 保留本地人工联调，tripsync_test 可丢弃 pytest，Chromium 使用独立 cadensy_pr06b4_e2e_*_test 并清理。plan.direct-editing 前端29 + 后端46；J11/J01–J10/RUNTIME-OFF PASS。Draft PR #95，未合并/部署。
### B2. Lead 第一轮 Review
CI 48815931921 初查 Frontend/迁移镜像/Pydantic镜像 PASS、Docs relative link FAIL、Backend regression 运行中，随后 backend PASS。三个 retired 路径造成文档 CI failure：
- backend/app/domain/plans/manual_items.py
- backend/app/domain/transactions/change_proposal.py
- backend/app/domain/decisions/orchestrator.py
应把历史引用固定至真实历史 commit，不能恢复废弃代码或放宽 CI。
其他 review：.dayCanvasViewport::before 可能仅覆盖 viewport；.canvasRow align-items:stretch 使 Time 拉高，rail 被卡片挡。Overlay 主要 title/label、不能表达 Time vs Activity vs Combined；.isSource 只看主 itemId，其他实际 sources 未占位；sources.length 是 items 不是 blocks；Portal document.body 无法继承 .workspaceContent 局部 CSS variables；Time-only drop 不应无条件高亮整个 Activity；非 handle pointer release finishSelection 可能在划选文字后改变 Canvas Selection/Map Focus；tooltip overflow、低屏幕高度、移动端也需看。J11 map lifecycle 不等于真实 drag。
决定：继续同一 PR，不扩张至其他页面，先 hardening + Browser Acceptance。真实 Playwright input + API，取消/非法 no-write，使用 local-only disposable DB，不能替换生产数据或建第二套 Harness。
### B3. Hardening
Commit 9a06426b09e34c41a39e627d3a9e4397b10ad88f，CI 48822283646 六项全绿。修复 3 个链接、真实内容高度 rail/紧凑 Time、按 block mode 的 overlay/all source placeholders、原生选字不触发 canvas selection、390px header overflow。新增 plan.canvas-browser-acceptance，复用既有 runner。报告 time drag、atomic swap、combined+Escape、invalid/protected no-write、native selection、Day scroll、keyboard time editing、1440/390 PASS；77+10 测试，Harness schema negative4/4、build PASS。未覆盖 touch、marquee、committed cross-day、in-drag stale revision。
Lead 观察三张截图：灰白旧 navbar、Day Title serif、米白底仍在，Summary 留白，approval 全 roster 过长，390px 活动内部被固定 Time Column 挤压。虽然 rail、独立 approval/toolbar 达标，但不是最终 design。要求 authoritative GET plan_revision/实际数据而非只 HTTP200；native text 不改变 selection/map focus；滚动 fixture 必须确实可滚；组合来源全部 placeholder。决定不再纯重构 Canvas，将四项未覆盖测试并入视觉增量。
### B4. Global Visual Foundation + Plan completion
Commit 918caacae9220aa68a6bb236e48965f84bb9a1a9，CI 48828728300 六项全绿。原始 238 行运行日志：[source-text/06-codex-plan-visual-completion-log.txt](source-text/06-codex-plan-visual-completion-log.txt)。
实际技术与排错顺序：
1. 创建 shared/design-tokens.css、调整 tokens.css/final.css/App.jsx；清除历史米白和 serif 功能标题，Glacier nav、白 logo/文字、DM Sans 600/700、Instrument Serif display；compact hero+identity。Approval 默认 compact，真实进度+details；Drawer 下仍可达。移动端 Time 在上、Activity 在下，去 overflow-x:hidden 遮掩。
2. TripMap 几何/路线与选中 effect 分开，markersByIdRef 原地更新 halo/zIndexOffset；不因选中无关清 layer/fitBounds；All 模式不强跳视角，取消灰度滤镜，真实 Day Identity/编号。保留地图 provider。
3. 多次 runtime exit1：检查 PostgreSQL service、TEST_DATABASE_URL、Docker/initdb、独立 5433；发现 Chromium executable chromium-1234，自动发现；检查 4499/8000 ports/Vite readiness，frontend cold-start 40s；不削弱 safety。
4. computed style 抓到 .tripPage:has(.planSplit) 的 #faf8f2 override，修复实际 cascade。真实字体、nav rgb(57,120,141)、white text、canvas rgb(241,244,245)、day700/activity600/time700、tileFilter none、首屏 Stop。
5. 测试 helper 先用错误 current-plan 路径，修正 GET /api/trips/{trip_id}/plans/current；读取 plan_revision/plan_id；跨 Day 选择无冲突 stop，调整 hover 后 target header、scroll 让两个目标同 viewport、断言 overlay.is-cross-day；stale external write payload 使用 action:'update'。避免把测试定位问题误当产品缺陷。
6. 真浏览器验证 time drag、atomic swap、cross-day、keyboard edit 成功 HTTP200+authoritative revision/data；invalid/protected no-write；native text selection 无 selection/map focus 变化；marquee、combined + Escape 全来源 opacity .42、pointer 释放、no-write；stale revision 外部写入后释放不覆盖；独立 Day scroll；390x844 hasTouch/isMobile 用 CDP Input.dispatchTouchEvent，实际 start_hour/revision 变化。
7. 第一批截图发现 CSS import 顺序错误（final.css 在 FinalApp/itinerary-canvas 后），导致 header overlap、白 marker、Time input clipping。修正 import order，桌面 time column 148px 再 162px，Day pin 与 attribution 更可读；Drawer height 约束使 approval 可达，Delete chat auto width。旧 preview 断言 #fffdfa 改 var(--cadensy-nav)，保留 z-index:80，不弱化功能约束。
8. 11 张截图本地 gitignored 目录 4873f402344a：desktop-1440-top、desktop-1920-top、laptop-1280-top、day-canvas-expanded、selected-activity-map-sync、final-plan-collapsed/expanded、assistant-drawer-open、mobile-390-header/activity-block/touch-drag。77+10、Harness4 feature/4 tests、build PASS，其他七页面尚未全面改造。
Lead 第三轮截图观察：Glacier nav/白字、宽 cover、compact header、地图下审批、Time/Activity stack、rail 基本通过；第二张 Drawer Delete chat 裁切，移动端 Invite 部分可见、handle 太淡、Day3 白字配 #C98870 对比度不足。仅四项局部 polish，不再重构。
### B5. Final Polish
Commit 48ab5b35f187aec7b768ab59b7e4dd9101cc5159，CI 48831532169 6/6（Classify15s、Docs9s、Migration38s、Frontend1m23s、Backend2m31s、Pydantic37s）。Ready for Review。
- PlanFeature.jsx/.assistantDrawer > header 新 .drawerDeleteBtn，title Delete chat、aria-label Delete this Plan Assistant conversation；保留确认、禁用、durable。Composer 只 input+send，无裁切；approval 在 Drawer 下。
- Handle #334A59、stroke-width 2.4、柔和底/边框、hover/focus-visible/grab/grabbing，不动 runtime。
- Brand Terracotta 保留 #C98870，Day3 #A36149，统一 marker/node/filter/route。白字对比度报告约4.81，其他 Day/导航 AA；具体计算需以工具复核。
- Mobile .tripUnifiedTabsWrap 右缘提示、scrollIntoView active tab，390 Invite 完整可见；.planSummaryIntro flex-basis 修复首屏纵向留白。
- Canvas 12 scenarios、Durable J11+J01–10+runtime-off、77+10、Harness4/4、build。新增实际断言 Drawer Delete、Composer、Day3 marker rgb(163,97,73)、Invite 可见。截图 3328fc1eebaf 四代表图。
Lead 源码/CI/ReviewThreads 审查批准结束开发；未独立复跑浏览器或见最终四张图。其他页面 mobile CSS 尚局限 Plan，下一阶段统一。Owner 授权后 PR #95 merged 7d13064e6154aceb9f8e6db634b488873611a3fa。没有部署。
## C. Increment 02 — PR #96
### C1. 初次产品统一
新分支 codex/product-wide-visual-unification，基线 #95 merge 7d13064e，commit be0fce05b9c93d1d0b3e23e9fed7e4198d8efcff，CI 48835375938 全绿，Draft。单一 PR，不为7页面分别建任务。
新增 product-unification.css，App.jsx 在 final.css 后、FinalApp/itinerary-canvas 前加载；FinalApp.jsx：
1. Home/DashboardCard/CartographicPlaceholder：1260px max、3/2/1 collection、真实照片/attribution、inline SVG 等高线、路线、指南针。
2. ChatWorkspace/PersonalThread/ChatBubble：双栏/移动纵向、删除按钮 header、input+send、删除无效+，保留 durable/privacy/Loading/Error/Retry/Recover/runtime-off。
3. UpdatesPage：动态流、原先 All/For you/Actions（后来修正语义）、Change Requests 与 View activity。
4. PreferencesPage/ConstraintParams/AvailabilityPicker/CustomSelect：800px、Essential/Interests laterFields/Private needsPanel privacyBox，保留数据/校验。
5. MembersPage：3 stats、avatar/status/remind、Organizer limits。
6. InvitePage/InviteRouteChrome/TripCoverHero/JoinInvitePage：左图右操作/mobile stack、copy/微信/share、Option C 不变。
7. CreateTrip：去装饰 hero、800px、01 Where and why/02 Date window/03 Budget and assumptions；不新增 wizard。
共享 nav 扩展全部 tripPage/editorialNav 和独立 Invite；Account 等辅助页。pr06b4-local-browser-e2e.mjs 和 run_pr06b4_local_e2e.ps1 增 -ProductWideAcceptance；首次 exit1 由 locator.evaluate 参数签名错误引起，修正后重跑。15张截图 439b37b98676：1440七页、390七页、1280仅 My Trips。Plan 12 scenarios/11 screenshots、Durable J11/J01–10/runtime-off，77+10、4/4、build PASS。新 living task README + index。报告称三种尺寸全七页通过，Lead 纠正为 Smoke/Visual Tour；初始 fixture 仅1真实 cover trip。
### C2. Review：语义、CSS、覆盖缺口
Lead 独立查 PR Diff、Backend GET updates API、TripAppState normalizeUpdate。初始 filter actions: Boolean(item.itemId) || ['action','confirm','request'].includes(item.kind)；For you: ['notice','personal','mention','approval'].includes(item.kind)||Boolean(item.itemId)。itemId 不证明待处理/个人通知，后端过滤 recipient visibility，但响应没有 recipient/action-required；OrganizerChangeRequests 在 filter 之外。不能为设计稿发明业务语义。
CSS 新 1158行、599行含 !important（51.7%）；样式所有权不清、三处覆盖、Agent 无法发现；不要求全面重写，清理真实重复冲突。
测试审查：七页面 open、1440/390、fonts/nav、Chat send/reply、filter click 有，但 filter 结果、Preferences save、实际 New Trip create（只填两个字段）、Members multi-role、Invite Join/manage、多 trip/placeholder 未覆盖；1280只 My Trips。决定同 PR 进行最后产品旅程 QA，而不是新功能。
### C3. Final Product QA
Commit 65c43208855adbf83dfac54cf89d80452affaf65，CI 48841926824 6/6，Ready for Review。原始完整207行日志 [source-text/07-codex-product-qa-log.txt](source-text/07-codex-product-qa-log.txt)。
- API 实际返回 id/kind/title/body/plan_item_id，visibility server-side recipient_membership_id null 或 me.id。最终 All / Change requests / Activity (n)，两个真实数据源分别渲染；OrganizerChangeRequests 样式 Open/Handled/Mark handled/View activity；Participant 看自身 request 无 Mark handled。
- CSS audit tokens/shared/final/product/itinerary/App order；599→137 含 important 行，约77.1%（字符串次数138含注释）；仅保留历史 matching !important，mobile shell 统一所有权至 product-unification；data-scroll-end 在末项完全入视野隐藏 fade；独立 /join/:token Glacier/白标题。
- Fixture Chicago+Kyoto real Unsplash+attribution (upcoming)、Reykjavik 无 cover(planning)、Big Sur 长标题无 cover(completed)，两通知（plan item link/private reminder）、一 open change request；DashboardCard/TripCoverHero onError fallback 且隐藏错误 attribution。
- Runtime 排错：本地 UNSPLASH_ACCESS_KEY 让 no-cover fixture 自动取图，设置 cover_image_fetched_at 负缓存 deterministic placeholder（不输出 key）；DateRangePicker inline grid/Guest input/button locator 修正；Delete chat in-flight disabled 等待 settle；seeded availability 8/13–8/18 超出 8/14–8/17 导致422，明确选 Yes, all dates 后 save；Invite link async wait /join/；Profile link accessible name 含 subtitle；guest URL /trip-app/index.html#/join/<token> 非 iframe，改 guestPage locator；右端 padding 导致 scrollIntoView 不到 scrollWidth，改实际最后 Tab 完全可见判定。截图又发现 Open/Handled/Mark handled 无样式、Join header 白 logo 白底、.invitePhoto h1 terracotta 遗留 !important；按所有者修正后重建并重跑。
- Harness 第5 feature frontend.product-browser-acceptance，复用 -ProductWideAcceptance；validate5、negative/schema4/4、all frontend290/290、Trip/preview/Frontend builds。Product-wide 23 PNG f3a7383582ca，Plan11 PNG b38b72e6f426；三屏宽七页检查，真实 write 主要桌面。
- 实际旅程：My Trips multi-card 与正确 workspace/placeholder；New Trip validation/button/date picker、POST 200/201、Invite 跳转、My Trips persistence；Chat long message deterministic reply/Delete enabled；Updates 两通知 + open request + filters + view activity + participant boundary；Preferences ideal>max validation、availability、PUT200、重进 450/750、laterFields/private box；Members7 roster、Remind control、Organizer limits；Invite real /join/ link、guest isolated browser join、Account。Canvas12、Durable J11/J01–10/runtime-off。0 page errors 报告。
- 明确限制：提醒发送、邀请撤销/过期、图片失败、跨角色私密偏好实际读取尚未全独立执行；生产/paid AI NOT RUN；不把 desktop write 覆盖泛化为每个 viewport 的全业务执行。Lead 最终接受，停止无限扩张 QA。PR #96 merged 738bc9bb6775a7a2589bc6361a038c7721556671，2026-12-11T18:07:57Z，main CI48843917429 全绿。
## D. Closeout & production
PR #97 docs-only closeout，f991a547e7318e29f965f5a423e83af55a03a710，merged 0253a63ce2761aa66d1aa60c44e811f72d788d79 18:19:36Z。Task index Completed、frontend architecture canonical 增 tokens/CSS ownership/Harness，旧证据保留。main validate5/4 schema/10 preview PASS，bundle hash index-By40TmPi.js/index-ra3x6I80.css，rebuild identical。PR97 CI48844878179 success 一项 skipped，post-merge48846034954 success docs link/classification，其余应用 job skipped。没有 release 由 merge 自动触发。Lead 纠正“最新 SHA”≠“完整 CI 可发布 SHA”。Owner：“好的接下来就是上线”。Release 全过程见 [发布复盘](04-production-release-and-operations.md)，PR #98 delivery evidence 已 merged 3179bad4bc192bcd9a7fc3da9ab0a50ceb2b5544。
## E. Scope 与证据诚实性
Lead 的审查是在 GitHub源码/PR/CI 与用户上传截图上完成，非本地测试复跑或直接 AWS 操作；Codex 报告是执行证据来源，具体截图目录 gitignored。没有独立拿到每张本地 PNG。无新版本标签，v0.4.1 只建议。前端升级结束，保留历史高 specificity CSS、真实 production auth/paid AI 未验收、低频异常待按需补齐、Marketing Pages out of scope。归档不能重新打开 task。
