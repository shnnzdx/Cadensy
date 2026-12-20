# PA-05H.2-Live Stage B Product Validation

## Decision for Architect and Owner

**One-shot run consumed. Product acceptance remains open.** Chicago and Lisbon
were blocked. Paris published a provisional Workspace with substantial
unverified evidence. No city was regenerated.

The authorized execution used PR #186 HEAD
`87f5d6916b6360d192fe860e0db03c0336e9e072` and manifest SHA-256
`865877ee3735ef513f2170f66572fcf57419db90e8a4c7c714a51b6df1711cd3`.
[CI passed](https://github.com/shnnzdx/Cadensy/actions/runs/50656242193) before
execution. The local one-time marker is consumed.

## City results

| City | Browser outcome | Request to terminal | Evidence |
| --- | --- | --- | --- |
| Chicago | Blocked, `PLANNING_BLOCKED` | 36.10 s | [Journey](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Chicago/journey.json) · [Desktop](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Chicago/desktop-terminal.png) · [Recording](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Chicago/journey.webm) |
| Lisbon | Blocked, `PLANNING_BLOCKED` | 22.45 s | [Journey](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Lisbon/journey.json) · [Desktop](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Lisbon/desktop-terminal.png) · [Recording](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Lisbon/journey.webm) |
| Paris | Published, provisional | 37.16 s | [Journey](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/journey.json) · [Original Workspace](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/original-workspace.json) · [Desktop](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/desktop-workspace.png) · [Mobile](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/mobile-workspace.png) · [Recording](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/journey.webm) |

All three admissions returned HTTP 202. The journey records contain the
submitted public preference projections, observed progress and timestamps.
Private constraints and non-public budgets are excluded. Chicago and Lisbon
had no published Workspace to inspect or edit. The retained blocker code is
generic, so the underlying cause and satisfaction of requirements cannot be
established from this evidence.

## Paris original itinerary

The original authoritative snapshot was saved before edits. Five activities
were scheduled across two days. All five durations were model estimates.
The art and gallery selections broadly match the public interests. No
independent verification of the venues' future availability was performed.

| Evidence | Observed |
| --- | --- |
| Schedule | Three stops on July 10 and two on July 11. Between-stop idle gaps were 300, 30 and 60 minutes. The five-hour gap warrants review. |
| Routes | Three incoming legs marked verified, all walking. The first stop of each day has no incoming leg. |
| Opening hours | Two verified open, three unverified. |
| Price and budget | Zero of five prices verified. No complete estimated total was available. Budget compliance cannot be established. |
| Admission | Provisional, with opening-hours and price review categories. |

The saved projection contains the complete scheduled times, durations and
evidence states. Required-constraint satisfaction cannot be inferred from
publication alone. No private constraint values are reproduced here.

## Interaction and finalization

The Paris time edit and independent activity/time movements completed.
[Action record](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/manual-actions.json)
and [post-movement snapshot](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/after-independent-movement.json)
show the resulting revisions. The group note and member edit completed.
[Collaboration snapshot](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/after-collaboration.json)
records the resulting state.

Manual changes invalidated route evidence. The final approval control was
unavailable. A card approval was clicked, but the
[post-approval snapshot](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/Paris/after-approval.json)
does not show an increased approval count. Export was not exercised because
final approval was unavailable. No paid evidence was refreshed.

The mobile screenshot shows the stacked Workspace, validation blockers, and
disabled Approve and Download controls before edits. The export endpoint was
not called. Browser routing blocked external map tiles, so the blank map
background is an evaluation limitation. Magenta areas in screenshots and
recordings are privacy masks.

## Provider usage and cost

[Shared request ledger](../../../backend/evals/reports/pa05h2_stage_b/aef0ca4ed4f9/ledger.json)
records attempts before dispatch. It does not prove provider billing.

| City | Model | Geocoding | Places | Details | Routing | Search / Fetch |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chicago | 2 | 1 | 4 | 0 | 2 | 0 / 0 |
| Lisbon | 4 | 1 | 4 | 0 | 0 | 0 / 0 |
| Paris | 2 | 1 | 4 | 0 | 3 | 0 / 0 |
| Total | 8 | 3 | 12 | 0 | 5 | 0 / 0 |

The ledger reserved USD 0.0600306 against the USD 0.20 model ceiling. This is
a conservative reservation, not a charge. Paris reported 8,708 input and
784 output tokens. At the frozen peak rates, its estimated model cost is
USD 0.0035532 before any cache discount. Blocked-run token usage and actual
provider invoices were unavailable. Total billed cost is unknown. Geoapify
credit accounting was not required or queried. Earlier Unsplash uncertainty
remains disclosed in the frozen manifest.

## Findings and priorities

| Priority | Owner | Finding and recommendation |
| --- | --- | --- |
| P1 | Planner / Backend | Two of three runs returned a generic block. Investigate the persisted reason path and offline reproduction of admission and planning checks. The captured evidence does not isolate a root cause. |
| P1 | Planner / Provider | Paris has no verified prices and three unverified opening-hours states. Review evidence coverage and the long first-day gap before claiming product acceptance. Provider coverage and Planner selection are possible contributors. |
| P1 | Backend | Blocked runs lack detailed execution metrics in the retained record. Review safe failure telemetry and token-usage retention. The successful run's provider-call timing counter was zero despite wire attempts, so these measures need reconciliation. |
| P2 | Frontend | Final approval explained validation blockers on mobile. After edits, route invalidation prevented final approval. Review the recovery guidance and confirm card approval feedback. Export remains unverified. |
| P2 | Provider | Verify price and hours availability from existing retained evidence where possible. No provider defect is established by this run. |

These findings do not establish a production defect in every category.
No production code changed. Further live generation requires fresh Owner
authorization.
