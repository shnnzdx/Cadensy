# Next-generation Cadensy AI

*Planner-first research, design and engineering record.*

[AI engineering index](../README.md) · [Architecture](PLANNER_AGENT_DESIGN.md) · [Previous AI archive](../archive/README.md) · [Repository rules](../../AGENTS.md)

**Current direction · 2026-12-18** · [Draft first, refine later](PLANNER_AGENT_DESIGN.md#draft-first-refine-later). Give travelers a useful day-by-day proposal they can adjust together. Clearly label suggested visit lengths and facts still to check. Measure usefulness separately from verified completion.

[PA-05E.4.2](tasks/pa05e42-duration-decision-ablation.md) produced provisional drafts in all six isolated requests. Opening hours and budget remained unverified. See the [evidence](EVALUATION_EVIDENCE.md) and [handoff](HANDOFF.md). [Draft #139](https://github.com/shnnzdx/Cadensy/pull/139) remains separate from this documentation.

**Historical PA-04 checkpoint — 2026-12-17:** PA-04 is COMPLETE — Controlled Product Engineering & Acceptance. PA-04A merged in [#131](https://github.com/shnnzdx/Cadensy/pull/131) at `a7f528c094eb9ddf6f8c822a7d21bedb4f7c0809`. PA-04B merged in [#132](https://github.com/shnnzdx/Cadensy/pull/132) at `927e5e8c41e1525303e2e7e66283b4288ef28985`. [Final PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/49957550046) and [Merge CI](https://github.com/shnnzdx/Cadensy/actions/runs/49962472583) passed 6/6. PA-04C merged through #134. PA-04D merged through [#135](https://github.com/shnnzdx/Cadensy/pull/135) at `6977435f769df1781776a34e0996b492ed672060`. [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50122387504) passed 6/6. PA-05A prepares evaluation locally. No deployment or paid run is authorized.

**Historical continuation — 2026-12-17:** PA-05 Pilots 04–06 engineering work merged through [#136](https://github.com/shnnzdx/Cadensy/pull/136). [Draft #139](https://github.com/shnnzdx/Cadensy/pull/139) remains unmerged: Holdout H02/H03 passed 2/2 executable cases, H01 blocked, L01 failed twice, and probe V1 found named Places HTTP timeouts. During archival verification, probe V2 demonstrated exact forward geocoding, scoped Places discovery and KEY2 routing for the tested entities; original timeout cause remains unknown. Full L01 paused. See the [session closeout and next Architect task](phases/PA-05_SESSION_HANDOFF_2026-12-17.md). This checkpoint authorizes no further paid call, merge or deployment.

## Phase records

| Stage | Archive | Delivery evidence |
| --- | --- | --- |
| Phase 00 — Research and decisions | [Record](phases/00_RESEARCH_AND_DECISIONS.md) | [#103](https://github.com/shnnzdx/Cadensy/pull/103), [#105](https://github.com/shnnzdx/Cadensy/pull/105) |
| PA-01 — First-principles foundation | [Record](phases/PA-01_FOUNDATION.md) | [#106](https://github.com/shnnzdx/Cadensy/pull/106) |
| PA-02A — Agentic Search and knowledge foundation | [Record](phases/PA-02A_AGENTIC_SEARCH.md) | [#107](https://github.com/shnnzdx/Cadensy/pull/107) |
| PA-02B — Effective facts, routing and verification | [Record](phases/PA-02B_FACTS_AND_ROUTING.md) | [#108](https://github.com/shnnzdx/Cadensy/pull/108) |
| PA-02C — Context engineering and execution lifecycle | [Record](phases/PA-02C_CONTEXT_AND_LIFECYCLE.md) | [#109](https://github.com/shnnzdx/Cadensy/pull/109) |
| PA-02D — Evaluation and optimization harness | [Record](phases/PA-02D_EVALUATION_HARNESS.md) | [#111](https://github.com/shnnzdx/Cadensy/pull/111), [#115](https://github.com/shnnzdx/Cadensy/pull/115) |
| PA-02D — Controlled Pilots 01–03 and execution optimization | [Record](phases/PA-02D_PILOT_EXPERIMENTS.md) | [#111](https://github.com/shnnzdx/Cadensy/pull/111), [#115](https://github.com/shnnzdx/Cadensy/pull/115) |
| PA-03A — Adaptive planning foundation | [Record](phases/PA-03A_ADAPTIVE_PLANNING.md) | [#119](https://github.com/shnnzdx/Cadensy/pull/119) |
| PA-03B — Global itinerary optimization | [Record](phases/PA-03B_GLOBAL_OPTIMIZATION.md) | [#122](https://github.com/shnnzdx/Cadensy/pull/122) |
| PA-03C — Group Intelligence | [Record](phases/PA-03C_GROUP_INTELLIGENCE.md) | [#127](https://github.com/shnnzdx/Cadensy/pull/127) |
| PA-03D — Adaptive Repair | [Record](phases/PA-03D_ADAPTIVE_REPAIR.md) | [#130](https://github.com/shnnzdx/Cadensy/pull/130) |
| PA-04A — Product Contract | [Record](phases/PA-04A_PRODUCT_CONTRACT.md) | [#131](https://github.com/shnnzdx/Cadensy/pull/131), merged |
| PA-04B — Product Integration | [Record](phases/PA-04B_PRODUCT_INTEGRATION.md) | [#132](https://github.com/shnnzdx/Cadensy/pull/132), merged at `927e5e8c41e1525303e2e7e66283b4288ef28985` |
| PA-04C — Generation Lifecycle | [Record](phases/PA-04C_GENERATION_LIFECYCLE.md) | [#134](https://github.com/shnnzdx/Cadensy/pull/134), merged at `c46b9f31411aa509da4f984dd8ed6b1642399562` |
| PA-04D — Integrated Product Acceptance | [Record](phases/PA-04D_PRODUCT_ACCEPTANCE.md) | [#135](https://github.com/shnnzdx/Cadensy/pull/135), merged |
| PA-05 — Real-world Evaluation and targeted optimization | [Phase history through Pilot 06](phases/PA-05A_REAL_WORLD_EVALUATION.md) | [#136](https://github.com/shnnzdx/Cadensy/pull/136), merged |
| PA-05 — Holdout and live diagnosis / handoff | [Session closeout](phases/PA-05_SESSION_HANDOFF_2026-12-17.md) | [#139](https://github.com/shnnzdx/Cadensy/pull/139), draft; not merged |
| PA-05E — Editable first drafts | [Decision](PLANNER_AGENT_DESIGN.md#draft-first-refine-later) · [Evidence](EVALUATION_EVIDENCE.md) | [PA-05E.4.2](tasks/pa05e42-duration-decision-ablation.md) screened |

[Planner task records and acceptance evidence](tasks/README.md) · [Evaluation evidence index](EVALUATION_EVIDENCE.md) · [Architect continuation](HANDOFF.md)

## Current boundary

The Planner retains LangChain/LangGraph and its travel-scoped harness. Under PA-05E the model designs experiences, code controls progression and checks feasibility, and travelers approve consequential choices. A provisional draft remains review-only. Independent validation and authorized services protect the authoritative Plan. Chat remains on PydanticAI. Enhancement stays separate. Offline results cannot establish live quality.

## Archive policy

One record per phase, with separate Pilot history. Keep architecture in the design file, Planner task records and their document-level acceptance evidence in [tasks/](tasks/README.md), and raw executable evaluation artifacts at their original backend paths. Append consequential decisions or closeouts to the relevant phase. Dated excerpts retain superseded claims; use latest merged source and closeout evidence for current status. Preserve dataset, grader, raw reports, source pins and failures. Never rewrite old results to imply a newer outcome.

Original documents preserved unchanged in Git at archive cut: [research record](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/README.md) (blob `d3f6463d1fd854b026046709c729ca54b3365692`) and [design record](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md) (blob `d5b714fd1eaf96630b12da5a5abe80441ddf175b`). All original lines allocated once to phase records or architecture; relative links in moved excerpts rebased. Existing code and evaluation artifacts unchanged. This archive does not reconstruct every original chat turn or local-only artifact.
