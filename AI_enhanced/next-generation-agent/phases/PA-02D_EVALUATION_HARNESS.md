# PA-02D — Evaluation and optimization harness

[Archive index](../README.md) · [Architecture](../PLANNER_AGENT_DESIGN.md)

**Status at archive cut (2026-12-16):** Merged development slice; not proof of production deployment.

[PR #111](https://github.com/shnnzdx/Cadensy/pull/111) · [merge `d9bfd0de`](https://github.com/shnnzdx/Cadensy/commit/d9bfd0ded75cae8a2d7ebff48d81b3cd53c5609f)  
[PR #115](https://github.com/shnnzdx/Cadensy/pull/115) · [merge `1230b23f`](https://github.com/shnnzdx/Cadensy/commit/1230b23f81dc229d838b39d8f49f3f274485fa94)

Dated records below retain original decisions, implementation and evidence; local, pending and NOT RUN statements describe historical checkpoints. Pinned sources preserve original text and relative paths.

---

*Historical source: [Research record, lines 174–185](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/README.md#L174-L185).*

## 7. Resume exactly here

Historical PA-02D handoff (superseded by the PA-03A checkpoint above): **Owner merge decision on PR #115, then Owner–Architect discussion of PA-03 scope**. Building on merged PA-02C (`ba0269444e24688379b572b153f2b2ebbea90039`), PA-02D delivered D01–D12:
- **Evaluation Dependency Isolation (`backend/requirements-eval.lock.txt`):** adopted `agentevals==0.0.9` (MIT, `openevals==0.2.6`) locked separately from production `backend/requirements.lock.txt` so production Docker images remain lean; zero conflicts with `langchain==1.6.0`, `langgraph==1.3.3`, or `pydantic-ai` (`pip check` clean).
- **Pre-compaction Evaluation Observer (`backend/app/agents/planner_agent/observer.py`):** optional, thread-safe `EvaluationObserver` (defaults to `None` in production) capturing model attempts, summary attempts, tool calls/results, validation snapshots, context editing/summarization/anchoring/budget guard events, and final grounding BEFORE Context Compaction, plus `to_openai_trajectory()` for AgentEvals.
- **Dataset V1 & Parameter-responsive Frozen Environment (`backend/evals/planner/dataset_v1.py`, `environment.py`):** 16 synthetic tasks (12 Development: S01–S03, K01–K03, P01–P03, R01–R03 + 4 Holdout: H01–H04) across Kyoto, Tokyo, Chicago, Osaka, and Seattle with strict separation of Agent-visible brief, parameter-responsive frozen providers, and Hidden Oracle.
- **TravelPlanner-inspired Independent Business Graders (`backend/evals/planner/graders.py`):** 9 Commonsense Graders (distinguishing feasibility vs quality) + Independent Hard Constraint Graders (budget interval/currency/ground transport, walking, date-aware opening hours, time window, date range, dietary, avoid tags) evaluated strictly against `HiddenOracle` to prevent Circular Evaluation and detect `runtime_validator_false_positive`.
- **AgentEvals Integration & Cadensy Rubric (`backend/evals/planner/trajectory.py`):** real `create_trajectory_match_evaluator` (`strict`/`unordered`/`subset`/`superset`) + `create_trajectory_llm_as_judge` (0–4 Cadensy rubric, never overrides deterministic hard constraints, degrades to `grader_error` on failure) + 7 Human Calibration samples awaiting Owner confirmation.
- **Safe Runner, Dry Run, Ablation & Reporting (`backend/evals/planner/runner.py`, `__main__.py`):** `offline` (default) / `controlled` / `live` modes (refusing paid calls without `allow_paid=True`), `build_dry_run_plan()`, `GlobalEvaluationBudget`, A/B/C Component Ablation + Early/Late Threshold presets, `pass@k`/`pass^k`, 17-layer Failure Taxonomy, and immutable reports (`manifest.json`, `summary.json`, `cases.jsonl`, `traces.jsonl`, `failure_analysis.md`).

Read current advisor skill, this record, current AGENTS.md and relevant source at a pinned SHA. If an archive says Legacy was active or an old migration was pending, treat that as dated evidence. Do not restart Phase 00 unless the Owner asks. If this record is stale, reconcile newer explicit Owner choices and current repository evidence. Update the checkpoint on consequential decisions/phase close.


---

*Historical source: [Design record, lines 223–234](https://github.com/shnnzdx/Cadensy/blob/40e83f95ad8fa8a86495b6c3ac25cfb6cc3f7b85/AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md#L223-L234).*

### PA-02D Implemented Baseline (Local, Pre-PR — Planner Agent Evaluation & Optimization Harness)

- **Baseline:** `ba0269444e24688379b572b153f2b2ebbea90039` (`main`, post PR #109 / PA-02C merge).
- **Evaluation Dependency Isolation:** Adopted `agentevals==0.0.9` (MIT, `openevals==0.2.6`) in dedicated `backend/requirements-eval.lock.txt`, keeping production `backend/requirements.lock.txt` untouched and production Docker images lean (`pip check` clean).
- **New & Extended Modules:**
  - `backend/app/agents/planner_agent/observer.py`: Optional `EvaluationObserver` capturing pre-compaction model/summary/tool/validation/context/finalization events & grounding snapshots, plus `to_openai_trajectory()`.
  - `backend/evals/planner/`: `contracts.py`, `dataset_v1.py` (16 synthetic tasks: 12 Dev + 4 Holdout), `environment.py` (parameter-responsive Frozen Research Environment), `graders.py` (TravelPlanner-inspired 9 Commonsense + Independent Hard Constraint Graders against `HiddenOracle`), `trajectory.py` (`agentevals==0.0.9` match + 0–4 Cadensy Rubric LLM-as-a-Judge + 7 Human Calibration samples), `runner.py` & `__main__.py` (`offline`/`controlled`/`live` modes, Dry Run, `GlobalEvaluationBudget`, A/B/C Component Ablation, `pass@k`/`pass^k`, 17-layer Failure Taxonomy, immutable report writer).
  - `backend/tests/test_planner_agent_pa02d.py`: 6 comprehensive acceptance suites covering Dataset V1, anti-circular Independent Graders, real `agentevals==0.0.9` integration, Dry Run & Global Budget, full 16-case real-runtime Offline Evaluation, and A/B/C Ablation.
- **Verification:** `158 passed` total (`79` Planner tests across PA-01..PA-02D including FIX-01..FIX-06 & final foundation closeout + `79` Chat PG-backed regression on disposable `tripsync_test`), `pip check` clean. Minimal 3×1 Controlled Pilot Dry Run verified (`0` Judge calls, `0` live provider requests, 32K default Natural ContextBudgetConfig, `~$0.0090-$0.0750 USD` unverified model-only estimate). Paid 3×1 Controlled Pilot, D-C Full Real-model Eval, D-D Paid Ablation, and D-E Live Provider Eval remain NOT RUN pending Owner authorization.

---
