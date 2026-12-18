# PA-05E.1 — Controlled draft progression

**Ready for offline implementation · 2026-12-18**

[Design](../PLANNER_AGENT_DESIGN.md#pa-05e-hybrid-planning-contract) · [Evidence](../EVALUATION_EVIDENCE.md) · [Handoff](../HANDOFF.md)

Can the runtime produce useful, independently checked work when the model never requests a draft? Measure separately whether semantic choices improve the experience. This experiment cannot establish live model quality.

## Baseline and scope

Continue [Draft #139](https://github.com/shnnzdx/Cadensy/pull/139) from [the PA-05D.1 snapshot](https://github.com/shnnzdx/Cadensy/tree/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/app/agents/planner_agent). The snapshot is ahead of main. Keep this experiment opt-in and disabled by default through both runtime entry points. Preserve the existing stack, model, safety gates and budgets. No new framework, second agent, UI, persistence migration or production activation.

Inspect these seams before changing code.

| Seam | Question |
| --- | --- |
| [Providers](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/app/agents/planner_agent/providers.py#L941) and [optimization](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/app/agents/planner_agent/optimization.py#L272) | Can a verified identity lack a visit duration and be excluded by scheduling? |
| [Draft contracts](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/app/agents/planner_agent/contracts.py#L408) and [validation](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/app/agents/planner_agent/validator.py#L384) | What supports the proposed start and duration? Keep validator assumptions local. |
| [Runtime](https://github.com/shnnzdx/Cadensy/blob/4c19cd80eb187e11cd05d58ec9fe01a80af2371b/backend/app/agents/planner_agent/runtime.py#L1385) | Where can construction and validation run while the lifecycle is open? Preserve the completed-only sink. |

## Smallest useful change

1. Reuse the workspace and day intent. Capture only decision-relevant purpose, priority, time preference and optional estimated visit duration with source and uncertainty. Use authorized IDs. Reject invalid estimates and protect explicit constraints. Do not mutate provider facts.
2. Reassess readiness after evidence or intent changes and before spending the remaining budget on optional work. Require a live run, current revision, authorized goals, eligible verified identities and sufficient day, start and duration support for proposed placements. Distinguish missing evidence from a known conflict. Record a reason for every deferred attempt.
3. Attempt construction at the first supported opportunity, even without a model draft action. On stalled progress, use only eligible explicit needs and existing intent for fallback. Preserve a stronger current draft. Deduplicate attempts on unchanged inputs. If scheduling is unsupported, retain a safe outline and list what is missing. Never invent a start, duration, price, opening time or route.
4. Validate every new candidate independently. Permit bounded repair only when a specific conflict can change. Recheck identity and revision before returning. Stop on cancellation, deadline or exhaustion. Never revive a closed run. Keep provisional output review-only and incomplete, separate from the authoritative plan and completed-only writes. Return only allowlisted, group-safe fields.
5. Log redacted transitions, origin, blocking codes and budget deltas. Separate actual outbound requests from tool attempts and policy blocks. Use a shared controller for sync and async execution.

## Controlled comparison

Keep fixtures, evidence availability, limits and model behavior outside the treatment identical. Use scripted responses and local provider fixtures only. Deny outbound traffic in the test harness.

| Arm | Intervention | What it measures |
| --- | --- | --- |
| A | PA-05D.1 with exact lookup and planning reliability enabled | Reproduce the failure mechanism without claiming a replay of hidden model behavior |
| B | A plus program-triggered construction and validation, using existing inputs | Does control alone help? Record missing duration or intent as a gap. |
| C | B plus a bounded semantic decision using the same model role, scripted offline | Does a supported choice or labeled estimate unlock or improve a candidate? |

Count semantic calls inside the existing ceiling of 12 main calls, 3 summaries, 24 tool calls, 6 place units and 120 seconds. Respect tighter limits. Do not import scripted draft actions into the stalling case. Keep the Chicago scenario and at least one unseen variation with different preferences or constraints. No city-specific branches.

## Acceptance

- On a sufficient-input fixture with no voluntary draft, B and C construct and validate before termination. On a duration gap, B reports the gap and C may use a labeled estimate. Without defensible inputs, return a precise gap. A draft count alone cannot pass.
- Show a preference change that alters a meaningful choice while preserving bookings and hard requirements. Review purpose, pace, unnecessary travel and visible compromises separately from mechanical validity.
- Exercise blocked and repeated searches, invalidated identities, missing facts, conflicting constraints, existing stronger drafts, stale revisions, private text, cancellation and budget boundaries. Verify no unauthorized writes or leaks. Include a fully supported completion case and an incomplete case with a useful draft.
- Confirm disabled-path compatibility and sync/async parity. Demonstrate the failing baseline before the fix. Run focused tests, the offline planner suite, dependency checks and repository harness.
- Deliver reproducible commands, fixture IDs, code revision and a redacted per-arm table covering first readiness, first draft, validation, origin, required coverage, unknowns, hard conflicts, completion reasons, call counts, elapsed time and actual network use. Explain any divergence. Preserve previous reports.

Stop after updating #139 and reporting CI. No paid calls, live L01, provider probes, retries against external services, key rotation, budget increases, merge or deployment. A separate Owner decision is required for live evaluation.
