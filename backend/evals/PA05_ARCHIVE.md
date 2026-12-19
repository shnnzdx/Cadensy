# PA-05 experiment archive

[Full report tree](https://github.com/shnnzdx/Cadensy/tree/48b35bde6e970ee5a45b52609a95069f84c8c455/backend/evals/reports) · [Implementation snapshot](https://github.com/shnnzdx/Cadensy/commit/48b35bde6e970ee5a45b52609a95069f84c8c455) · [Draft-first decision](https://github.com/shnnzdx/Cadensy/pull/166)

Use the snapshot for historical replay, including checkpoints referenced by old run states, case exports, traces and offline comparisons. Read archived paths relative to that revision. The working branch retains run guards, frozen manifests, replay inputs and the E.4.2 experiment. A missing export never authorizes another live run. Preserve local one-time markers.

## What changed

Chicago L01 ran out of model calls without a draft. E.3 exposed missing placement and duration inputs. In the isolated E.4.1 V2 baseline, the model supplied dates but declined all six duration estimates. E.4.2 changed either the guidance (B) or the unknown-facts list (C). Each produced three provisional drafts in three attempts. Neither established verified feasibility. Opening hours and budget remain unresolved.

Treat suggested visit lengths as editable planning estimates. Keep verified facts, user constraints and completion checks separate. The sample cannot distinguish the two interventions or establish end-to-end reliability.

## Historical engineering notes

- [PA-05B_EXACT_ENTITY_RESOLUTION](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/AI_enhanced/next-generation-agent/phases/PA-05B_EXACT_ENTITY_RESOLUTION.md)
- [PA-05_PROVIDER_REVIEW_2026-12-17](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/AI_enhanced/next-generation-agent/phases/PA-05_PROVIDER_REVIEW_2026-12-17.md)
- [pa05e1-controlled-draft-progression](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e1-controlled-draft-progression/README.md)
- [pa05e2-evidence-driven-planning](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e2-evidence-driven-planning/README.md)
- [pa05e21-live-readiness](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e21-live-readiness/README.md)
- [pa05e21a-final-preflight](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e21a-final-preflight/README.md)
- [pa05e4-isolated-semantic-planning](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e4-isolated-semantic-planning/README.md)
- [pa05e4-isolated-semantic-planning/live-evidence](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e4-isolated-semantic-planning/live-evidence.md)
- [pa05e41-isolated-semantic-probe](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e41-isolated-semantic-probe/README.md)
- [pa05e42-duration-decision-ablation](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e42-duration-decision-ablation/README.md)
- [planner-pa05c1-pa05d](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/planner-pa05c1-pa05d/README.md)
- [planner-pa05d1](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/planner-pa05d1/README.md)
