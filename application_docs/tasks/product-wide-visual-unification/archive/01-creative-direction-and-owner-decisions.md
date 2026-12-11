# 01 — Creative direction, product constraints and owner decisions
日期：2026-12-09–10（Chicago）。历史学习材料，不是当前业务规范或发布授权。
## 1. 初始委任与任务背景
Owner 将顾问指定为 Visual Design Lead / UI Design Advisor / Creative Director，与 Backend Section、Frontend Section 分工。最初只负责学习、审美、概念设计及交接，不直接修改代码、不得抢占 A1 文件所有权。完整委任见 [原始角色定义](source-text/01-original-role-assignment.txt)。
Cadensy 是 Governed Collaborative Travel Planning System，不是普通 AI Travel Planner。One plan. Every voice. / AI proposes, rules protect, humans decide. / Edit freely. Approve easily. Sync instantly. Protect consensus. 项目处于个人/小团队 pre-launch 阶段，目标是高质量而非企业流程复杂度。
## 2. 调查与学习
阅读 AGENTS.md、产品规则、frontend architecture、V2 living task/design record、实际 trip 源码，避免以旧 handoff 推测当前功能。早期 A1 是直接编辑、时间和活动独立选择等；后续 v0.4.0 已经改变实际业务基线，设计规范只能作为视觉参考。
当时检查过 trip/src/final/FinalApp.jsx、final.css（约 5589 行）、tokens.css、PlanFeature.jsx、usePlanInteractionRuntime.js、useAssistantChangeRequestFlow.js、TripAppState.jsx、TripMap.jsx、FinalPlanApprovalPanel.jsx；trip 为 React18/Vite/Leaflet，宿主 frontend 为 React19/Vinext；宿主 GSAP 并不意味着 trip 要迁移 GSAP。实际修改须同步嵌入式预览，而不是手工编辑生成产物。
Impeccable（https://github.com/pbakaus/impeccable）：Operate 是高频工作空间，Persuade 更适合营销，Read 更适合阅读文档；使用 critique/layout/typeset/colorize/distill/polish/audit/harden 等指导层级、可达性、信息密度、克制色彩及响应式。Emil Skills（https://github.com/emilkowalski/skills）：gestures/interrupt-ui/break-ui/fix-layout-shift/mobile-native/animation-performance；1:1 pointer tracking，不为追踪添加缓动；可中断、避免布局跳动、尊重 reduced motion。两者是设计与交互参考，不是要求安装新框架或复制外部实现。
## 3. 设计方向选择经过
Owner 原意（历史上下文恢复，非逐字记录）：舍去 B. Contemporary Travel，选择 Modern Cartographic Workspace；融合 Polarsteps 的地理空间感、Wanderlog 的行程与地图组织、Airbnb 的真实摄影与亲和力。避免通用 AI-generated SaaS、过度米白/鼠尾草色、玻璃渐变、嵌套卡片、虚假度量和功能。
先讨论 C. Urban Cartography，后选 D. Glacier Blue，并明确导航主文字要白色，Harbor Blue 做导航太深。浅 Glacier #B4CCD3 与白字不足以满足对比度，因此收敛为较深 Glacier Navigation #39788D；Owner 接受。最终文档仍使用 Urban Cartography V1.1 名称。
| Token | HEX | 用途 |
|---|---|---|
| Glacier Navigation | #39788D | 白色导航文字与图标 |
| Harbor Blue | #254963 | 主操作、focus、selected |
| Glacier Accent | #8FAFB9 | 次级地理视觉 |
| Pale Glacier | #B4CCD3 | 浅底辅助色，不配白字小字号 |
| Terracotta | #C98870 | 餐饮、辅助色 |
| Canvas / Surface | #F1F4F5 / #FFFFFF | 工作区、组件 |
| Ink / Secondary | #222F3C / #526775 | 文字 |
| Border / Control | #D7E0E3 / #8296A1 | 分割与控件边界 |
| Selected | #DEEAF0 | Harbor outline |
| Meal | #F5E3DB / #934E39 | 餐饮 |
| Protected | #E8EDF0 / #415963 | 保护状态 |
| Pending | #FAEEDD / #875423 | 待处理 |
| Success | #E5F1E8 / #286344 | 真实成功 |
| Error | #FCECEC / #A03535 | 错误或危险 |
字体：Owner 明确 Instrument Serif 仅大型展示标题；DM Sans 600/700 用于功能标题，400/500 正文与 metadata；保留原始 logo。字体声明不等同实际加载，原型浏览器曾使用 fallback；最终需要真实 document.fonts 和 computed style 检查。历史文档对比度近似值有差异，应以最终 WCAG 计算复核，不把旧估算当作绝对值。
## 4. 页面设计确认
- Plan：64:36 为桌面起点，24–40px gutter，宽幅真实摄影 128–160px，保留 attribution；紧凑 Trip Identity / 日期 / 统计 / collaborators / Manage Members / Ask Cadensy。Map 可 sticky，但审批面板必须可达；Final Plan 优先置于地图下方或独立左栏。
- Day Accordion 独立内部滚动，连续左侧 Timeline Rail，Time 与 Activity 两个独立块，不把时间拉伸至卡片高度。可单独选择、marquee、多项组合拖拽、atomic swap、cross-day。编辑 date/duration、add/replace/remove、discussion/ask/book/history 等以实际能力为准。Approve 表达 meaningful commitment，而不是普通爱心点赞；Group approved 和 Booked 共享保护视觉但原因准确区分。不能因样式提前实现未授权 A2/SSE 或复活 v0.4.0 退休业务。
- Map：保留 Leaflet/provider；CARTO Voyager 仅视觉参考；All 使用 Day Identity，单日 numbered pin，selected halo，真实 map/activity sync。Day colors 候选 #254963/#467A86/#A36149/#6E668C/#557A60；最终实现色板以源码为准。示意虚线不能宣称真实驾车路线或 ETA。保留 attribution 和视角。
- My Trips：Owner 确认 Collection Trip Card、Cartographic Placeholder，不确认 Featured Card。16:10 摄影、12px radius、18–20px 卡片标题，3/2/1 grid，1200–1300px 内容宽度；真实封面及 attribution；无封面用等高线/指南针/虚线路线，不能用错城市照片。
- Global components：primary/secondary/ghost/destructive，8px controls、6px activity、12px card/dialog、4px spacing；适当 hit area、focus、tooltip、popover、drawer 和 consequential dialog；明确状态，避免重阴影。候选动效 hover 120ms、select 120–150、pointer tracking 0、settle 150–200、fail 180–220、day expand 180–220、map focus 150、drawer 200–250；以实际验证为准。
- Chat 1200–1300px：对话列表、隐私、恢复、真实决策入口；Updates 1000–1080px：动态流（旧 All/For you/Actions 是视觉概念，最终语义修正见后续）；Preferences 760–820px：Essential / interests / private constraints，既有校验与 Complete later；New Trip 820–960px：三章节而非 wizard；Members 1000–1080px：真实 roster/role/remind/privacy；Invite 1080–1200px：真实照片与 Option C 分享、关闭、复用、撤销；不擅自改变 HMAC/180天策略。
## 5. 原型与版本
设计探索原型全部放在 [prototypes](prototypes/)；V1 完整规范 [原文](source-text/02-visual-design-v1.txt)，V1 [交接](source-text/03-codex-handoff-v1.txt)；V1.1 [规范](source-text/04-visual-design-v1.1.txt) 和 [交接](source-text/05-codex-handoff-v1.1.txt)。这些 HTML 只是概念，外部字体/照片可能依赖网络，假地图、地名、审批数量、假交互不能当真实功能；早期原型导航与最终配色可能不同。原先交接 ZIP 含规范、原型和四张 owner-feedback 截图。
## 6. Owner 真实反馈与 V1.1
Owner 在本地自开发版本上提供四张截图，提出六项具体问题（以下是忠实重述，原始措辞未全部恢复）：
F1 城市 hero 太小，实际图条约 40px。恢复 panoramic cover，128–160px（144px 默认建议），加载失败/缩放不塌陷，真实裁剪/attribution。
F2 Final Plan 对齐不合理，建议地图下方或独立左栏，不和 Day Canvas 在同一滚动区；避免 CSS grid 行高耦合导致留白，较矮屏幕也能访问。成员审批详情默认紧凑可展开，不伪造计数。
F3 时间需要连贯竖线并左对齐。每个 Day 独立连续 1–2px rail，随变高内容和插入延伸；独立紧凑 Time Block；不阻挡指针，表示实际顺序非时间比例。
F4 工具太多。改为可见 icon-first toolbar，hover/focus tooltip，触屏可理解的替代方式，约 32–36px 桌面/44px touch，不能退回不可见 ellipsis；保留实际 Approve 文案。
F5 原生文字被选中。只在明确拖拽范围抑制意外选择，保持正常文本复制、Input/Select/Button 与 touch scroll；marquee 不等于选字；清理 cancel/Escape/lost capture/blur。
F6 没有拾取感。实际 Time/Activity/Combined lift，所有来源 placeholder，原位置尺寸稳定，overlay 1:1、无追踪缓动、轻阴影、真实有效/无效 drop，取消或后端拒绝恢复，不在 motion 写入服务器。
优先 F1/F2/F3/F5/F6，F4 次级建议；验收 1440/1280/390，真实浏览器手势、跨 Day、组合、取消、保护及真实 API；设计顾问当时没有修改 repo，也没有跑实际应用，根因尚待开发检查。
## 7. 角色转变
Owner 后续明确：“你现在全权负责前端的开发和设计以及组织者”。顾问升级为 Frontend Lead & Design Director，负责实现组织、视觉方向、架构、QA、跨模块协调及 Review；Owner 保留 Merge、Deploy、付费、核心业务/架构变更与破坏性操作授权。不是增加多个彼此冲突的 Agent。采用一个实施主线、针对性 Review、必要时协调 Backend。下一步以实际最新 main/Harness 为准，见 [开发复盘](02-development-and-review-chronology.md)。
