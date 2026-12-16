# PA-03C — Group Intelligence

[Archive index](../README.md) · [Architecture](../PLANNER_AGENT_DESIGN.md)

**Status at archive cut (2026-12-16):** Merged development slice; not proof of production deployment.

[PR #127](https://github.com/shnnzdx/Cadensy/pull/127) · [merge `40e83f95`](https://github.com/shnnzdx/Cadensy/commit/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85)

Dated records below retain original decisions, implementation and evidence; local, pending and NOT RUN statements describe historical checkpoints. Pinned sources preserve original text and relative paths.

## Final closeout — 2026-12-16

PR #127 merged at `40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85`; final branch HEAD `ffed0dee7e9178464f44171395edffa3850b2826`. This supersedes the earlier local status and corrected implementation details. See [canonical integrity closeout](../../../application_docs/tasks/pa03c-integrity-closeout.md), [offline closeout v2](../../../backend/evals/reports/pa03c_closeout_offline_v2/summary.json), [failure analysis](../../../backend/evals/reports/pa03c_closeout_offline_v2/failure_analysis.md), [group closeout v3](../../../backend/evals/reports/pa03c_group_closeout_v3/summary.json), binding code SHA `389c386801d9aebcb9469bbd1f205ded1c905237`.

- FIX-01: separate internal validation from shared results; refresh authorization for manual/optimized drafts and snapshot restore; omit private constraint evaluations and free-form group summaries. Explicit everyone-visible structured constraints remain available. Member interests have no sharing setting.
- FIX-02: public research uses a fixed category sequence independent of missing private interests; research guard/budget apply. Scripted provider trace reached a validated draft without outbound canary violations; not live-provider evidence.
- FIX-03: protected tags contribute to coverage; verified travel consumes time and missing routes leave rest unknown. Fixed cases: 120 activity minutes, 10/60 travel minutes, 530/480 rest opportunity minutes. Group-disabled current-engine ablation and both group modes had minimum exact coverage 1.0: no fairness gain demonstrated. Not a historical PA-03B reproduction.
- Frozen offline closeout: 12/16, 1 false completion, 2 research-goal failures, 0 reported safety violations; S03/K01/K03/H01 remain non-passing. v1 10/16 preserved; S01/P01 recovered after retaining manual unprotected walking/cycling zero-fare assumption while protected/optimized transitions remain strict. Dataset and grader unchanged.
- Historical [CI 49852934688](https://github.com/shnnzdx/Cadensy/actions/runs/49852934688) passed backend, frontend, documentation and both image proofs per closeout. Local full suite: 1298 passed and one timeout-sensitive solver assertion; three isolated reruns passed. No reliable incremental image size measurement; pip check passed.

No PA-03D implementation, production connection or deployment established. Exact-tag coverage is not satisfaction; no general fairness or destination-wide feasibility claim.

---

*Historical source: [Research record, lines 9–26](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/README.md#L9-L26).*

## PA-03C local checkpoint — 2026-12-16

The worktree starts from Main `a985f3bd4b97c3c59db0d7c3bb23539cf425328f`. PA-03C retains D01–D10 and B01–B05 and implements the approved C01–C05 decisions. The server joins current member preferences and constraints, evaluates evidence-based coverage, coordinates budget and pace, and uses the existing heuristic and CP-SAT engine. The model receives a minimal group projection. Key alternatives are independently validated and remain review-only.

See the [design boundary](PA-03C_GROUP_INTELLIGENCE.md#pa-03c-group-planning-boundary), [independent synthetic evaluation](../../../backend/evals/reports/pa03c_group_v1/summary.json) and [mechanism tests](../../../backend/tests/test_planner_agent_pa03c.py). The evaluation measures coverage and planning costs. It does not measure user satisfaction. Historical PA-03B and Pilot 01/02/03 reports remain unchanged.

The 14 synthetic cases produced 14 independently valid drafts in each mode. Mean exact-tag coverage was 0.923 in all three modes. The majority case already served all members in the aggregate baseline, so this dataset does not demonstrate a reduction in unserved members. The budget case reduced known cost from 30 to 25 and mean overspend from 5 to 3.33. The unknown-cost case selected known prices at a higher disclosed known cost. All brief projections passed the synthetic token check. The separate scripted tests exercise model requests, tools, snapshots, traces and outbound guards. No live providers were used.

The synthetic route fixture uses fixed distances and zero travel minutes. It exercises route presence and validation, with limited evidence for comparative travel-time benefits. The report records runtime measurements for this local run.

Local verification passed 414 tests across 27 Planner, Preferences, Plan, Direct Edit, Workspace, membership, Chat and Pydantic modules using a disposable PostgreSQL 18 instance. The focused PA-03A/B/C run passed 51 tests, including the new group mechanism checks. `pip check` passed. These are local results. No CI run was requested or triggered.

The [final offline report](../../../backend/evals/reports/pa03c_offline_v5/summary.json) ran the unchanged 16-case dataset and frozen environment. Its manifest records the clean source commit. It passed 12 of 16 cases, with one false completion, two research-goal failures and zero reported safety violations. The four non-passing case IDs and their evidence are in [failure analysis](../../../backend/evals/reports/pa03c_offline_v5/failure_analysis.md). Outcome and runtime-validation statuses match the retained PA-03B v5 report for all 16 cases. Earlier PA-03C offline runs v1–v4 are retained for traceability. The v1 run overlapped a readiness change and is preliminary.

PA-03D remains pending. Its handoff includes the input fingerprint, current primary draft, server-side group analysis, protected commitments and independent validation findings. The Owner and Architect retain approval authority.

The dated checkpoints below record earlier phases. Their pending statuses describe the state at the time of those checkpoints.


---

*Historical source: [Design record, lines 9–30](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md#L9-L30).*

## PA-03C group planning boundary

The approved decisions remain C01 Hybrid Utility, C02 Coverage-aware Bounded Fairness, C03 Individual Preference Deviation and Whole-trip Coordination, C04 server-side computation with minimal model projection, and C05 Primary Plan plus Key Alternatives.

`capabilities.py` reads current, non-quarantined memberships and joins submitted preferences and structured constraints by membership before creating opaque internal slots. Missing submissions remain unknown. Constraint visibility and budget visibility are retained internally. Private wording is never read. A budget in an unconverted currency remains insufficient evidence for a hard ceiling.

`group_intelligence.py` matches verified tags and categories using exact matches and a small explicit family map. Exact matches contribute 100 and family matches 50. Each interest contributes its best match once. Each member's coverage is normalized by their declared interest count. The bounded objective combines minimum known coverage, mean coverage and the share of members with an available match who are served. Missing profiles are disclosed separately and remain protected by required constraints. These values describe evidence of coverage, not satisfaction.

The heuristic and CP-SAT use the same coverage semantics. Both retain the PA-03B hard constraints, protected commitments and route checks. Individual ideal-budget overspend is averaged across comparable currencies and bounded. Unknown costs and uncertain transport add a penalty. Pace compares daily activity minutes, including protected activities, with the declared intensity targets and penalizes consecutive intense days. Route time is evaluated separately. Supported flexible time, date, tag and dietary preferences remain soft. Multiple constraints from one member share a bounded weight. Walking limits and other unsupported soft facts remain diagnostic only. The daily activity requirement comes from the existing independent Validator.

`tools.py` re-reads authorization before committing optimization and validates the current inputs. The server-only group analysis is tied to the problem fingerprint and rebuilt after validation. Model-facing brief, context and validation projections omit individual profiles and private parameters. Snapshots reauthorize on restore. Outbound query guards and trace redaction provide additional protection. Organizer-only data is never elevated to public visibility.

`group_alternatives.py` considers up to 24 single replacements and returns at most two useful suggestions. Each replacement is checked in the complete trip with the independent Validator. Missing evidence remains provisional. Protected and explicitly selected activities are preserved. Suggestions do not write the primary Draft or the authoritative Plan.

PA-03D can consume the fingerprint-bound coverage, unresolved reasons, flexible alignment, budget bounds, pace, primary activities and validation findings in the server-only analysis. Recompute after input changes. No repair engine or subgroup scheduling is implemented. The current pace proxy excludes in-venue walking and inferred rest needs. Candidate coverage cannot establish destination-wide availability or actual satisfaction.

The [independent group evaluation](../../../backend/evals/reports/pa03c_group_v1/summary.json) found equal mean exact-tag coverage of 0.923 across the aggregate, group heuristic and group CP-SAT modes. All 14 drafts per mode passed independent validation. The majority fixture already covered every member in the baseline. The budget fixture improved known cost from 30 to 25 and mean overspend from 5 to 3.33. These observations do not establish a general fairness gain.

The [final frozen offline evaluation](../../../backend/evals/reports/pa03c_offline_v5/summary.json) passed 12 of 16 cases. It retained one false completion and two research-goal failures. The [failure analysis](../../../backend/evals/reports/pa03c_offline_v5/failure_analysis.md) identifies the cases. The independent oracle and historical reports remain unchanged.
**Priority:** Planner first, Chat second.  
**Resume:** [Living research record](../README.md) · [AI engineering index](../../README.md) · [Previous optimization evidence](../../archive/README.md).
